"""Тесты звукового сопровождения ch∞ss (SDL dummy).

Проверяются состав аудиоархитектуры, переключение тем по состояниям игры,
звуки ходов/выхода/взятия, громкость и устойчивость к отсутствию устройства.
"""
from __future__ import annotations

import os
import shutil
import sys
import time
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import call, patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import main as game_main  # noqa: E402
from audio import AUDIO_DIR, MUSIC_TRACKS, SOUND_EFFECTS, AudioManager  # noqa: E402
from board import Piece  # noqa: E402
from settings import DEFAULT_MUSIC_VOLUME, DEFAULT_SFX_VOLUME  # noqa: E402


@contextmanager
def workspace_temp_dir():
    """Временная папка внутри проекта (без смены ACL через TemporaryDirectory)."""
    path = ROOT / "tests" / f".tmp-audio-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class FixedRandom:
    def __init__(self, values):
        self.values = list(values)

    def random(self):
        return self.values.pop(0)


def key_event(key, unicode=""):
    return pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode, mod=0)


def click_cell(game, cell):
    x, y = game._cell_center(cell)
    game.handle_event(
        pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, button=1, pos=(int(round(x)), int(round(y)))
        )
    )


class AudioMappingTests(unittest.TestCase):
    """Восемь исходных записей лежат в проекте и разложены по ролям."""

    def test_all_eight_tracks_are_packaged(self):
        self.assertEqual(set(MUSIC_TRACKS), {"menu", "game", "pause", "victory", "defeat"})
        self.assertEqual(set(SOUND_EFFECTS), {"move", "exit", "capture"})
        self.assertEqual(len(MUSIC_TRACKS) + len(SOUND_EFFECTS), 8)

        expected_music = {
            "menu": "galactic_rap.mp3",
            "game": "mbadamba_404_name_not_found.mp3",
            "pause": "devonshire_waltz_allegretto.mp3",
            "victory": "the_sound_of_victory_winning.mp3",
            "defeat": "gotham_chess_mate.mp3",
        }
        for key, filename in expected_music.items():
            path = AUDIO_DIR / MUSIC_TRACKS[key].filename
            self.assertEqual(path.name, filename)
            self.assertTrue(path.is_file(), path)
            self.assertGreater(path.stat().st_size, 10_000)

        expected_effects = {
            "move": "chess_com_piece_move.mp3",
            "exit": "enemy_encounter_undertale.mp3",
            "capture": "undertale_death.mp3",
        }
        for key, filename in expected_effects.items():
            path = AUDIO_DIR / SOUND_EFFECTS[key]
            self.assertEqual(path.name, filename)
            self.assertTrue(path.is_file(), path)
            self.assertGreater(path.stat().st_size, 10_000)

    def test_background_themes_loop_and_outcome_themes_play_once(self):
        for key in ("menu", "game", "pause"):
            self.assertTrue(MUSIC_TRACKS[key].loop, key)
        for key in ("victory", "defeat"):
            self.assertFalse(MUSIC_TRACKS[key].loop, key)


class AudioManagerTests(unittest.TestCase):
    def setUp(self):
        pygame.mixer.quit()
        self.manager = AudioManager()

    def tearDown(self):
        self.manager.shutdown()
        pygame.mixer.quit()

    def test_mixer_loads_all_effects_but_no_music_before_first_request(self):
        self.assertTrue(self.manager.available)
        self.assertIsNotNone(pygame.mixer.get_init())
        self.assertIsNone(self.manager.active_key)
        self.assertEqual(set(self.manager._sounds), set(SOUND_EFFECTS))
        for sound in self.manager._sounds.values():
            self.assertGreater(sound.get_length(), 0.2)

    def test_effect_playback_and_volume_clamping(self):
        self.assertTrue(self.manager.play_sfx("move"))
        self.assertFalse(self.manager.play_sfx("no_such_effect"))

        self.manager.set_volumes(music_volume=2.0, sfx_volume=-1.0)
        self.assertEqual(self.manager.music_volume, 1.0)
        self.assertEqual(self.manager.sfx_volume, 0.0)
        self.assertFalse(self.manager.play_sfx("move"))
        self.assertEqual(self.manager._sounds["move"].get_volume(), 0.0)

        self.manager.set_volumes(music_volume=0.33, sfx_volume=0.64)
        self.assertAlmostEqual(self.manager.music_volume, 0.33)
        self.assertAlmostEqual(self.manager.sfx_volume, 0.64)
        self.assertAlmostEqual(pygame.mixer.music.get_volume(), 0.33, delta=0.02)
        self.assertAlmostEqual(self.manager._sounds["move"].get_volume(), 0.64, delta=0.02)
        self.assertTrue(self.manager.play_sfx("capture"))

    def test_pause_overlay_keeps_main_tune_position_and_resumes_it(self):
        self.assertTrue(self.manager.play_music("game"))
        self.assertEqual(self.manager.active_key, "game")
        time.sleep(0.14)
        before = pygame.mixer.music.get_pos()
        self.assertGreater(before, 0)

        self.assertTrue(self.manager.play_music("pause"))
        self.assertEqual(self.manager.active_key, "pause")
        self.assertEqual(self.manager._stream_key, "game")
        self.assertTrue(self.manager._stream_paused)
        self.assertTrue(self.manager._pause_channel.get_busy())
        self.assertFalse(pygame.mixer.music.get_busy())
        self.assertIsNotNone(self.manager.pause_music_position)

        time.sleep(0.12)
        # Повторный вызов для той же паузы ничего не перезапускает.
        self.assertTrue(self.manager.play_music("pause"))
        self.assertTrue(self.manager.play_music("game"))
        self.assertEqual(self.manager.active_key, "game")
        self.assertFalse(self.manager._stream_paused)
        self.assertFalse(self.manager._pause_channel.get_busy())
        self.assertTrue(pygame.mixer.music.get_busy())
        after = pygame.mixer.music.get_pos()
        self.assertGreaterEqual(after, before - 30)
        self.assertLess(after, before + 100)

        # Уход с паузы не в игру запускает выбранную тему, а не старую.
        self.manager.play_music("pause")
        self.assertTrue(self.manager.play_music("menu"))
        self.assertEqual(self.manager.active_key, "menu")
        self.assertFalse(self.manager._pause_channel.get_busy())
        self.assertTrue(pygame.mixer.music.get_busy())

    def test_unknown_track_is_rejected(self):
        with self.assertRaises(KeyError):
            self.manager.play_music("no_such_track")

    def test_outcome_themes_are_started_once_without_looping(self):
        for key in ("victory", "defeat"):
            with self.subTest(key=key):
                with patch.object(
                    pygame.mixer.music, "play", wraps=pygame.mixer.music.play
                ) as play:
                    self.assertTrue(self.manager.play_music(key))
                    # Повторная синхронизация экрана не перезапускает тему.
                    self.manager.play_music(key)
                    self.manager.play_music(key)
                self.assertEqual(play.call_count, 1)
                self.assertEqual(play.call_args.kwargs.get("loops"), 0)

    def test_missing_files_degrade_to_silence(self):
        self.manager.shutdown()
        pygame.mixer.quit()
        with workspace_temp_dir() as tmp:
            empty = AudioManager(audio_dir=tmp)
            self.manager = empty
            self.assertTrue(empty.available)
            self.assertEqual(empty._sounds, {})
            self.assertFalse(empty.play_sfx("move"))
            self.assertFalse(empty.play_music("game"))
            self.assertEqual(empty.active_key, "game")
            # Даже без музыки партии пауза и последующий переход не падают.
            self.assertTrue(empty.play_music("pause"))
            self.assertFalse(empty.play_music("menu"))
            self.assertEqual(empty.active_key, "menu")

    def test_mixer_failure_disables_audio_without_raising(self):
        self.manager.shutdown()
        pygame.mixer.quit()
        with patch.object(pygame.mixer, "init", side_effect=pygame.error("no audio device")):
            broken = AudioManager()
        self.manager = broken
        self.assertFalse(broken.available)
        self.assertFalse(broken.play_music("menu"))
        self.assertFalse(broken.play_sfx("move"))
        broken.set_volumes(music_volume=0.2, sfx_volume=0.3)
        self.assertEqual(broken.music_volume, 0.2)
        broken.shutdown()   # не должен бросать исключение


class GameAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_manager = workspace_temp_dir()
        cls.tmp_path = cls.tmp_manager.__enter__()
        cls.save_path = cls.tmp_path / "savegame.json"
        cls.game = game_main.Game(
            seed=2,
            preferences_path=cls.tmp_path / "preferences.json",
            save_path=cls.save_path,
        )

    @classmethod
    def tearDownClass(cls):
        cls.game.audio.shutdown()
        pygame.quit()
        cls.tmp_manager.__exit__(None, None, None)

    def setUp(self):
        g = self.game
        g.running = True
        g.seed = 2
        g.preferences.show_hints = True
        g.preferences.animations = True
        g.preferences.show_fps = False
        g.preferences.music_volume = DEFAULT_MUSIC_VOLUME
        g.preferences.sfx_volume = DEFAULT_SFX_VOLUME
        g.new_game()
        g.show_menu()
        g.save_store.delete()
        pygame.event.clear()

    def test_startup_plays_menu_theme_and_volume_matches_preferences(self):
        g = self.game
        self.assertEqual(g.scene, "menu")
        self.assertEqual(g.audio.active_key, "menu")
        self.assertEqual(g.audio._stream_key, "menu")
        self.assertTrue(pygame.mixer.music.get_busy())
        self.assertAlmostEqual(pygame.mixer.music.get_volume(), DEFAULT_MUSIC_VOLUME, delta=0.02)

    def test_menu_game_pause_victory_defeat_and_back_follow_scene(self):
        g = self.game
        a = g.audio
        self.assertEqual(a.active_key, "menu")

        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "side_select")
        self.assertEqual(a.active_key, "menu")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.opponent, "stockfish")
        self.assertEqual(a.active_key, "game")
        self.assertEqual(a._stream_key, "game")
        self.assertTrue(pygame.mixer.music.get_busy())

        g.handle_event(key_event(pygame.K_p))
        self.assertTrue(g.paused)
        self.assertEqual(a.active_key, "pause")
        self.assertEqual(a._stream_key, "game")
        self.assertTrue(a._pause_channel.get_busy())
        self.assertFalse(pygame.mixer.music.get_busy())

        g.handle_event(key_event(pygame.K_p))
        self.assertFalse(g.paused)
        self.assertEqual(a.active_key, "game")
        self.assertFalse(a._pause_channel.get_busy())
        self.assertTrue(pygame.mixer.music.get_busy())
        self.assertGreater(pygame.mixer.music.get_pos(), -1)

        g.session._win()
        g.render()
        self.assertEqual(a.active_key, "victory")
        self.assertEqual(a._stream_key, "victory")
        self.assertTrue(pygame.mixer.music.get_busy())
        # Повторная синхронизация не перезапускает короткую победную фразу.
        g._sync_audio()
        g._sync_audio()
        self.assertEqual(a.active_key, "victory")

        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "side_select")
        self.assertEqual(a.active_key, "menu")
        self.assertEqual(g.side_select.focus_key, "w")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertIsNone(g.session.game_over)
        self.assertEqual(a.active_key, "game")

        g.session._lose("Командующий погиб: тест.", "Тестовая причина.")
        g.render()
        self.assertEqual(g.session.game_over, "defeat")
        self.assertEqual(a.active_key, "defeat")
        self.assertEqual(a._stream_key, "defeat")
        self.assertTrue(pygame.mixer.music.get_busy())

        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "side_select")
        self.assertEqual(a.active_key, "menu")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertEqual(a.active_key, "game")
        g.handle_event(key_event(pygame.K_p))
        self.assertEqual(a.active_key, "pause")
        g.handle_event(key_event(pygame.K_m))
        self.assertEqual(g.scene, "menu")
        self.assertEqual(a.active_key, "menu")
        self.assertFalse(a._pause_channel.get_busy())
        self.assertTrue(pygame.mixer.music.get_busy())

    def test_each_scene_loads_the_intended_file_from_disk(self):
        g = self.game
        loaded: list[str] = []
        original_load = pygame.mixer.music.load

        def spy(path):
            loaded.append(Path(path).name)
            return original_load(path)

        with patch.object(pygame.mixer.music, "load", side_effect=spy):
            g.new_game()                         # меню → партия
            g.handle_event(key_event(pygame.K_p))  # пауза: отдельный канал, без load
            g.handle_event(key_event(pygame.K_p))  # продолжение: unpause, без load
            g.session._win()
            g.render()                           # победа
            g.new_game()                         # победа → новая партия
            g.session._lose("Тест.", "Тест.")
            g.render()                           # поражение
            g.show_menu()                        # поражение → меню

        self.assertEqual(
            loaded,
            [
                "mbadamba_404_name_not_found.mp3",
                "the_sound_of_victory_winning.mp3",
                "mbadamba_404_name_not_found.mp3",
                "gotham_chess_mate.mp3",
                "galactic_rap.mp3",
            ],
        )

    # ── Звуки событий партии ────────────────────────────────────────────────
    def test_white_and_black_moves_play_move_sound(self):
        g = self.game
        g.new_game()
        g.session.wanderers.clear()
        with patch.object(g.audio, "play_sfx") as sfx:
            click_cell(g, (4, 1))
            click_cell(g, (4, 3))       # e2-e4, белая пешка
            self.assertEqual(g.session.plies, 1)
            self.assertEqual(sfx.call_args_list, [call("move")])

            sfx.reset_mock()
            click_cell(g, (4, 6))
            click_cell(g, (4, 4))       # e7-e5, чёрная пешка — ею тоже управляет игрок
            self.assertEqual(g.session.plies, 2)
            self.assertEqual(sfx.call_args_list, [call("move")])

    def test_exit_from_box_plays_move_and_encounter(self):
        g = self.game
        g.new_game()
        g.session.wanderers.clear()
        g.session.board.reveal = 1   # клетка (4, -1) уже видна после первого хода
        g.session.rng = FixedRandom([0.0] * 8)
        with patch.object(g.audio, "play_sfx") as sfx:
            self.assertTrue(g._perform_move((4, 0), (4, -1), far=False))
            self.assertTrue(g.session.king_outside)
            self.assertEqual(sfx.call_args_list, [call("move"), call("exit")])

    def test_capture_plays_move_and_death(self):
        g = self.game
        g.new_game()
        g.session.wanderers.clear()
        g.session.board.place(4, 4, Piece("P", "w"))
        g.session.board.place(5, 5, Piece("P", "b"))
        with patch.object(g.audio, "play_sfx") as sfx:
            click_cell(g, (4, 4))
            click_cell(g, (5, 5))
            self.assertEqual(g.session.plies, 1)
            captured_cell = g.session.board.get((5, 5))
            self.assertIsNotNone(captured_cell)
            self.assertEqual((captured_cell.color, captured_cell.kind), ("w", "P"))
            self.assertEqual(g.session.board.get((4, 4)), None)
            self.assertEqual(sfx.call_args_list, [call("move"), call("capture")])

    def test_exit_with_capture_layers_all_three_effects(self):
        g = self.game
        g.new_game()
        g.session.wanderers.clear()
        g.session.board.reveal = 1
        g.session.board.place(7, 4, Piece("P", "w"))
        g.session.board.place(8, 5, Piece("P", "b"))
        g.session.rng = FixedRandom([0.0])   # 0 < 25 % — пешка переживает выход
        with patch.object(g.audio, "play_sfx") as sfx:
            self.assertTrue(g._perform_move((7, 4), (8, 5), far=False))
            self.assertEqual(sfx.call_args_list, [call("move"), call("exit"), call("capture")])

    def test_moving_within_wilderness_does_not_replay_exit(self):
        g = self.game
        g.new_game()
        g.session.wanderers.clear()
        g.session.board.reveal = 2
        g.session.board.place(8, 4, Piece("R", "w"))
        with patch.object(g.audio, "play_sfx") as sfx:
            self.assertTrue(g._perform_move((8, 4), (8, 5), far=False))
            self.assertEqual(sfx.call_args_list, [call("move")])

    def test_illegal_move_is_silent(self):
        g = self.game
        g.new_game()
        g.session.wanderers.clear()
        with patch.object(g.audio, "play_sfx") as sfx:
            self.assertFalse(g._perform_move((4, 1), (4, 4), far=False))
            self.assertFalse(g._perform_move((4, 1), (4, 1), far=False))
            self.assertEqual(sfx.call_args_list, [])
            self.assertEqual(g.session.plies, 0)

    def test_audio_follows_preferences_changed_in_menu(self):
        g = self.game
        g.menu.open_settings()
        for _ in range(3):
            g.handle_event(key_event(pygame.K_DOWN))
        g.handle_event(key_event(pygame.K_RIGHT))
        expected = round(DEFAULT_MUSIC_VOLUME + 0.05, 4)
        self.assertEqual(g.preferences.music_volume, expected)
        self.assertEqual(g.audio.music_volume, expected)
        self.assertAlmostEqual(pygame.mixer.music.get_volume(), expected, delta=0.02)


class GameWithoutAudioTests(unittest.TestCase):
    """Если звуковое устройство недоступно, партия всё равно запускается."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_manager = workspace_temp_dir()
        cls.tmp_path = cls.tmp_manager.__enter__()
        pygame.mixer.quit()
        cls.mixer_patch = patch.object(
            pygame.mixer, "init", side_effect=pygame.error("no audio device")
        )
        cls.mixer_patch.start()
        try:
            cls.game = game_main.Game(
                seed=2,
                preferences_path=cls.tmp_path / "preferences.json",
                save_path=cls.tmp_path / "savegame.json",
            )
        except Exception:
            cls.mixer_patch.stop()
            cls.tmp_manager.__exit__(None, None, None)
            raise

    @classmethod
    def tearDownClass(cls):
        cls.game.audio.shutdown()
        pygame.quit()
        cls.mixer_patch.stop()
        cls.tmp_manager.__exit__(None, None, None)

    def test_game_play_and_all_screens_work_silently(self):
        g = self.game
        self.assertFalse(g.audio.available)
        self.assertIsNone(g.audio.active_key)
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "side_select")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        g.render()
        click_cell(g, (4, 1))
        click_cell(g, (4, 3))
        self.assertEqual(g.session.plies, 1)
        g.handle_event(key_event(pygame.K_p))
        g.render()
        g.handle_event(key_event(pygame.K_p))
        g.session._win()
        g.render()
        g.show_menu()
        g.render()


if __name__ == "__main__":
    unittest.main(verbosity=2)
