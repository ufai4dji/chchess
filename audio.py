"""Звуковое сопровождение ch∞ss.

Модуль знает, какой файл за что отвечает, и умеет аккуратно переключать
музыку между меню, партией, паузой и финальными экранами.  Основные темы
идут через потоковый ``pygame.mixer.music``; тема паузы играет на
зарезервированном канале поверх остановленной (но не потерянной) партии,
поэтому после снятия паузы музыка возвращается с того же места.  Короткие
эффекты заранее загружаются как ``Sound`` и могут звучать одновременно.

Если звуковое устройство или файлы недоступны, менеджер не роняет игру:
он просто перестаёт воспроизводить звук.  Логика партии от аудио не зависит.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pygame

from app_paths import bundle_dir
from settings import DEFAULT_MUSIC_VOLUME, DEFAULT_SFX_VOLUME

AUDIO_DIR = bundle_dir() / "assets" / "audio"


@dataclass(frozen=True)
class MusicTrack:
    """Одна музыкальная тема."""

    key: str
    filename: str
    title: str
    loop: bool = True
    fade_ms: int = 180


# Файлы лежат в assets/audio; соответствие исходным именам из Downloads —
# в assets/audio/README.md.
MUSIC_TRACKS: dict[str, MusicTrack] = {
    "menu": MusicTrack(
        key="menu",
        filename="music/galactic_rap.mp3",
        title="Galactic Rap",
    ),
    "game": MusicTrack(
        key="game",
        filename="music/mbadamba_404_name_not_found.mp3",
        title="Mbadamba — 404 Name Not Found / Unminus",
    ),
    "pause": MusicTrack(
        key="pause",
        filename="music/devonshire_waltz_allegretto.mp3",
        title="Devonshire Waltz Allegretto",
    ),
    "victory": MusicTrack(
        key="victory",
        filename="music/the_sound_of_victory_winning.mp3",
        title="The Sound of Victory",
        loop=False,
        fade_ms=0,
    ),
    "defeat": MusicTrack(
        key="defeat",
        filename="music/gotham_chess_mate.mp3",
        title="Gotham Chess Mate",
        loop=False,
    ),
}

# Логические имена эффектов → файлы в assets/audio/sfx.
SOUND_EFFECTS: dict[str, str] = {
    "move": "sfx/chess_com_piece_move.mp3",
    "exit": "sfx/enemy_encounter_undertale.mp3",
    "capture": "sfx/undertale_death.mp3",
}


def _clamp_volume(value: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, number))


class AudioManager:
    """Единая точка входа для музыки и эффектов.

    ``active_key`` — то, что сейчас должно звучать с точки зрения игры
    (``menu``, ``game``, ``pause``, ``victory``, ``defeat``).  Во время
    паузы основной поток остаётся загруженным и приостановленным, а поверх
    него на канале 0 играет отдельная тема.
    """

    PAUSE_KEY = "pause"
    RESERVED_CHANNELS = 1

    def __init__(
        self,
        audio_dir: str | Path | None = None,
        *,
        music_volume: float = DEFAULT_MUSIC_VOLUME,
        sfx_volume: float = DEFAULT_SFX_VOLUME,
    ) -> None:
        self.audio_dir = Path(audio_dir) if audio_dir is not None else AUDIO_DIR
        self.music_volume = _clamp_volume(music_volume)
        self.sfx_volume = _clamp_volume(sfx_volume)
        self.available = False
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._active_key: str | None = None
        self._stream_key: str | None = None
        self._stream_paused = False
        self._pause_channel: pygame.mixer.Channel | None = None
        self._pause_sound: pygame.mixer.Sound | None = None
        self._pause_sound_loaded = False
        self._init_mixer()

    # ── Инициализация ───────────────────────────────────────────────────────
    def _init_mixer(self) -> None:
        try:
            if pygame.mixer.get_init() is None:
                # Небольшой буфер нужен, чтобы короткие ходы не отставали от
                # нажатия; 44100 Гц / стерео / 16 бит — родной формат MP3.
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
            pygame.mixer.set_num_channels(max(8, pygame.mixer.get_num_channels()))
            # Канал 0 принадлежит паузе и не должен доставаться эффектам.
            pygame.mixer.set_reserved(self.RESERVED_CHANNELS)
            self._pause_channel = pygame.mixer.Channel(0)
            pygame.mixer.music.set_volume(self.music_volume)
            self._pause_channel.set_volume(self.music_volume)
            self._load_sounds()
        except pygame.error:
            self.available = False
            self._pause_channel = None
            self._sounds.clear()
            return
        self.available = True

    def _path(self, relative: str) -> Path:
        return self.audio_dir / relative

    def _load_sounds(self) -> None:
        for key, filename in SOUND_EFFECTS.items():
            path = self._path(filename)
            if not path.is_file():
                continue
            try:
                sound = pygame.mixer.Sound(str(path))
            except (pygame.error, OSError):
                continue
            sound.set_volume(self.sfx_volume)
            self._sounds[key] = sound

    def _ensure_pause_sound(self) -> None:
        if self._pause_sound_loaded:
            return
        self._pause_sound_loaded = True
        track = MUSIC_TRACKS[self.PAUSE_KEY]
        path = self._path(track.filename)
        if not path.is_file():
            return
        try:
            # Единственная длинная тема, которую держим в памяти: это даёт
            # возможность поставить её вторым слоем и не потерять позицию
            # основной музыки партии.
            self._pause_sound = pygame.mixer.Sound(str(path))
        except (pygame.error, OSError):
            self._pause_sound = None

    # ── Громкость и эффекты ─────────────────────────────────────────────────
    def set_volumes(
        self,
        *,
        music_volume: float | None = None,
        sfx_volume: float | None = None,
    ) -> None:
        """Применить новые громкости; значения вне 0..1 обрезаются."""
        music_changed = False
        sfx_changed = False
        if music_volume is not None:
            value = _clamp_volume(music_volume)
            music_changed = value != self.music_volume
            self.music_volume = value
        if sfx_volume is not None:
            value = _clamp_volume(sfx_volume)
            sfx_changed = value != self.sfx_volume
            self.sfx_volume = value
        if not self.available:
            return
        try:
            if music_changed:
                pygame.mixer.music.set_volume(self.music_volume)
                if self._pause_channel is not None:
                    self._pause_channel.set_volume(self.music_volume)
            if sfx_changed:
                for sound in self._sounds.values():
                    sound.set_volume(self.sfx_volume)
        except pygame.error:
            pass

    def play_sfx(self, name: str) -> bool:
        """Проиграть короткий эффект, не прерывая уже звучащие эффекты."""
        if not self.available or self.sfx_volume <= 0.0:
            return False
        sound = self._sounds.get(name)
        if sound is None:
            return False
        try:
            return sound.play() is not None
        except pygame.error:
            return False

    # ── Музыка ──────────────────────────────────────────────────────────────
    @property
    def active_key(self) -> str | None:
        """Ключ звучащей темы (включая ``pause``) или ``None``."""
        return self._active_key

    @property
    def pause_music_position(self) -> float | None:
        """Позиция темы партии, сохранённая на время паузы (для тестов)."""
        if not self._stream_paused or not self.available:
            return None
        try:
            position = pygame.mixer.music.get_pos()
        except pygame.error:
            return None
        return position / 1000.0 if position >= 0 else None

    def play_music(self, key: str) -> bool:
        """Переключиться на тему ``key``; повторный вызов идемпотентен.

        Возвращает ``True``, если тема уже звучит или успешно запущена.
        Одноразовая победная фраза не перезапускается каждый кадр: пока
        ``active_key`` остаётся ``victory``, повторные вызовы ничего не делают.
        """
        if key not in MUSIC_TRACKS:
            raise KeyError(key)
        if not self.available:
            return False
        if key == self._active_key:
            return True

        if key == self.PAUSE_KEY:
            return self._enter_pause()

        if (
            self._active_key == self.PAUSE_KEY
            and self._stream_paused
            and key == self._stream_key
        ):
            return self._leave_pause(key)

        # Уходим с паузы в другую тему или просто меняем основную тему.
        self._stop_pause_theme()
        return self._start_stream(key)

    def _enter_pause(self) -> bool:
        if self._stream_key is not None and not self._stream_paused:
            try:
                pygame.mixer.music.pause()
            except pygame.error:
                pass
            else:
                self._stream_paused = True
        self._active_key = self.PAUSE_KEY
        self._start_pause_theme()
        return True

    def _leave_pause(self, key: str) -> bool:
        self._stop_pause_theme()
        try:
            pygame.mixer.music.unpause()
        except pygame.error:
            # Поток неожиданно закрылся — честно запускаем тему заново.
            self._stop_stream()
            return self._start_stream(key)
        self._stream_paused = False
        self._active_key = key
        return True

    def _start_pause_theme(self) -> None:
        self._ensure_pause_sound()
        if self._pause_channel is None or self._pause_sound is None:
            return
        try:
            self._pause_channel.stop()
            self._pause_channel.set_volume(self.music_volume)
            self._pause_channel.play(self._pause_sound, loops=-1, fade_ms=180)
        except pygame.error:
            pass

    def _stop_pause_theme(self) -> None:
        if self._pause_channel is None:
            return
        try:
            self._pause_channel.stop()
        except pygame.error:
            pass

    def _stop_stream(self) -> None:
        try:
            pygame.mixer.music.stop()
        except pygame.error:
            pass
        self._stream_key = None
        self._stream_paused = False

    def _start_stream(self, key: str) -> bool:
        track = MUSIC_TRACKS[key]
        path = self._path(track.filename)
        self._stop_stream()
        self._active_key = key
        if not path.is_file():
            return False
        try:
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.set_volume(self.music_volume)
            pygame.mixer.music.play(
                loops=-1 if track.loop else 0,
                fade_ms=track.fade_ms,
            )
        except pygame.error:
            self._stream_key = None
            return False
        self._stream_key = key
        return True

    def stop(self) -> None:
        """Остановить всю музыку и эффекты (например, при выходе из игры)."""
        if not self.available:
            return
        self._stop_pause_theme()
        self._stop_stream()
        try:
            pygame.mixer.stop()
        except pygame.error:
            pass
        self._active_key = None

    def shutdown(self) -> None:
        self.stop()
        self._sounds.clear()
        self._pause_sound = None
