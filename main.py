"""ch∞ss.

Запуск:  python main.py [--seed N]
Старт — из главного меню (START), затем выбор стороны. Противоположной
стороной управляет Fairy Stockfish. Партия автоматически сохраняется до
поражения. В игре: WASD/стрелки — камера, колесо — зум, ЛКМ — выбор и ход,
Enter — дальний ход слона/ладьи/ферзя, K — передать власть Ферзю (не под
шахом), P/H — пауза и правила, R — заново, M — в меню.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import threading
import time
from collections import OrderedDict
from pathlib import Path

import pygame

from app_paths import bundle_dir
from audio import AudioManager
from board import Coord, Piece, in_box, in_world
from chaos import (
    CHECK_INTERVAL,
    KING_TRIAL_TARGET,
    SPAWN_COUNTS,
    Session,
    WANDERER_VISION,
    Wanderer,
)
from engine import EngineUnavailable, FairyStockfish, fallback_ai_move
from menu import MenuScreen, Preferences
from pieces import (
    PIECE_NOUNS,
    is_slider,
    parse_coordinates,
    piece_name,
)
from savegame import DEFAULT_SAVE_PATH, SaveStore
from settings import *  # noqa: F401,F403  (цвета и размеры — единый источник правды)
from side_select import SideSelectScreen

# ── Шрифты и спрайты фигур ──────────────────────────────────────────────────
PIECE_ART_DIR = bundle_dir() / "assets" / "pieces" / "wikipedia"


TONE_COLORS = {
    "info": TEXT_MUTED,
    "system": ACCENT,
    "move": TEXT_PRIMARY,
    "good": SUCCESS,
    "bad": DANGER,
    "warn": WARN,
    "gold": COMMANDER_GOLD,
}

ALLOWED_INPUT_CHARS = "0123456789-+−–—,; "


class PieceArtBank:
    """PNG-фигуры из chessboard.js и их перекрашенные «бродяги».

    Обычные фигуры сохраняют оригинальные белые и чёрные варианты. Для
    бродяг белый силуэт умножается на ``WANDERER_TINT``: белая заливка
    становится серой, чёрный контур и сглаживание остаются на месте.
    """

    _CACHE_LIMIT = 384

    def __init__(self) -> None:
        self._sources: dict[tuple[str, str], pygame.Surface] = {}
        for color in "wb":
            for kind in "KQRBNP":
                path = PIECE_ART_DIR / f"{color}{kind}.png"
                self._sources[(color, kind)] = pygame.image.load(str(path)).convert_alpha()

        self._wanderer_sources: dict[str, pygame.Surface] = {}
        for kind in "KQRBNP":
            tinted = self._sources[("w", kind)].copy()
            tinted.fill((*WANDERER_TINT, 255), special_flags=pygame.BLEND_RGBA_MULT)
            self._wanderer_sources[kind] = tinted

        self._cache: OrderedDict[tuple[str, str, int], pygame.Surface] = OrderedDict()

    def surface(
        self,
        kind: str,
        color: str,
        size: int,
        *,
        wanderer: bool = False,
    ) -> pygame.Surface:
        """Вернуть масштабированный спрайт; размеры кешируются для зума."""
        size = max(8, int(round(size)))
        if wanderer:
            key = ("wanderer", kind, size)
            source = self._wanderer_sources[kind]
        else:
            key = (color, kind, size)
            source = self._sources[(color, kind)]

        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached

        scaled = pygame.transform.smoothscale(source, (size, size))
        self._cache[key] = scaled
        if len(self._cache) > self._CACHE_LIMIT:
            self._cache.popitem(last=False)
        return scaled


class FontBank:
    """Подбор системных шрифтов с запасными вариантами и кэшем рендера."""

    _FILES = {
        "light": ("segoeuil.ttf", "segoeui.ttf", "arial.ttf"),
        "regular": ("segoeui.ttf", "arial.ttf", "calibri.ttf"),
        "semibold": ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"),
        "bold": ("segoeuib.ttf", "arialbd.ttf"),
        "display": ("bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf"),
        "mono": ("consola.ttf", "cour.ttf"),
        "monobold": ("consolab.ttf", "consola.ttf", "cour.ttf"),
    }
    _FALLBACKS = {
        "light": ("segoeuilight", "segoeui", "dejavusans", "liberationsans", "freesans", "arial"),
        "regular": ("segoeui", "dejavusans", "liberationsans", "freesans", "arial"),
        "semibold": ("segoeuisemibold", "segoeuibold", "dejavusansbold", "liberationsansbold", "arialbold"),
        "bold": ("segoeuibold", "dejavusansbold", "liberationsansbold", "arialbold"),
        "display": ("bahnschrift", "segoeuibold", "dejavusansbold", "arialbold"),
        "mono": ("consolas", "dejavusansmono", "liberationmono", "couriernew"),
        "monobold": ("consolasbold", "dejavusansmonobold", "liberationmonobold", "couriernewbold"),
    }

    def __init__(self) -> None:
        self.paths: dict[str, str | None] = {}
        windir = os.environ.get("WINDIR", r"C:\Windows")
        for role, files in self._FILES.items():
            found: str | None = None
            for filename in files:
                candidate = os.path.join(windir, "Fonts", filename)
                if os.path.isfile(candidate):
                    found = candidate
                    break
            if found is None:
                for name in self._FALLBACKS[role]:
                    matched = pygame.font.match_font(name)
                    if matched:
                        found = matched
                        break
            self.paths[role] = found
        self._fonts: dict[tuple[str, int], pygame.font.Font] = {}
        self._surfaces: dict[tuple, pygame.Surface] = {}

    def font(self, role: str, size: int) -> pygame.font.Font:
        size = max(6, int(round(size)))
        key = (role, size)
        font = self._fonts.get(key)
        if font is None:
            path = self.paths.get(role) or self.paths.get("regular")
            try:
                font = pygame.font.Font(path, size) if path else pygame.font.Font(None, size)
            except Exception:
                font = pygame.font.Font(None, size)
            self._fonts[key] = font
        return font

    def render(self, role: str, size: int, text: str, color: tuple[int, ...]) -> pygame.Surface:
        color = tuple(color[:3])
        key = (role, int(round(size)), color, text)
        surface = self._surfaces.get(key)
        if surface is None:
            if len(self._surfaces) > 2500:
                self._surfaces.clear()
            surface = self.font(role, size).render(text, True, color)
            self._surfaces[key] = surface
        return surface

    def width(self, role: str, size: int, text: str) -> int:
        return self.font(role, size).size(text)[0]

    def line_height(self, role: str, size: int) -> int:
        return self.font(role, size).get_linesize()

    def wrap(self, text: str, role: str, size: int, max_width: int | float) -> list[str]:
        lines: list[str] = []
        for paragraph in str(text).split("\n"):
            words = paragraph.split()
            if not words:
                lines.append("")
                continue
            current = ""
            for word in words:
                candidate = word if not current else current + " " + word
                if not current or self.width(role, size, candidate) <= max_width:
                    current = candidate
                else:
                    lines.append(current)
                    current = word
            if current:
                lines.append(current)
        return lines or [""]


# ── Мелкие помощники отрисовки ──────────────────────────────────────────────
def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def tone_color(tone: str) -> tuple[int, int, int]:
    return TONE_COLORS.get(tone, TEXT_MUTED)


def draw_text(
    target: pygame.Surface,
    fonts: FontBank,
    text: str,
    role: str,
    size: int,
    color: tuple[int, ...],
    pos: tuple[float, float],
    anchor: str = "topleft",
) -> pygame.Rect:
    surface = fonts.render(role, size, text, color)
    rect = surface.get_rect(**{anchor: (int(round(pos[0])), int(round(pos[1])))})
    target.blit(surface, rect)
    return rect


def tracked_width(fonts: FontBank, text: str, role: str, size: int, spacing: float) -> float:
    if not text:
        return 0.0
    return sum(fonts.width(role, size, ch) for ch in text) + spacing * (len(text) - 1)


def draw_tracked(
    target: pygame.Surface,
    fonts: FontBank,
    text: str,
    role: str,
    size: int,
    color: tuple[int, ...],
    x: float,
    y: float,
    spacing: float = 1.3,
    align: str = "left",
) -> float:
    """Нарисовать текст с разрядкой; ``y`` — верхняя граница."""
    total = tracked_width(fonts, text, role, size, spacing)
    if align == "center":
        x -= total / 2
    elif align == "right":
        x -= total
    cursor = x
    for ch in text:
        surface = fonts.render(role, size, ch, color)
        target.blit(surface, (int(round(cursor)), int(round(y))))
        cursor += fonts.width(role, size, ch) + spacing
    return total


def draw_round_alpha(
    target: pygame.Surface,
    rect: pygame.Rect | tuple[int, int, int, int],
    rgba: tuple[int, ...],
    radius: int = 0,
    width: int = 0,
) -> None:
    rect = pygame.Rect(rect)
    if rect.w <= 0 or rect.h <= 0:
        return
    layer = pygame.Surface((rect.w, rect.h), pygame.SRCALPHA)
    pygame.draw.rect(
        layer, rgba, layer.get_rect(), width=width,
        border_radius=min(max(0, int(radius)), min(rect.w, rect.h) // 2),
    )
    target.blit(layer, rect.topleft)


def draw_dashed_line(
    target: pygame.Surface,
    color: tuple[int, ...],
    start: tuple[float, float],
    end: tuple[float, float],
    dash: float = 8.0,
    gap: float = 6.0,
    width: int = 2,
) -> None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    distance = 0.0
    while distance < length:
        a = (start[0] + ux * distance, start[1] + uy * distance)
        b_dist = min(distance + dash, length)
        b = (start[0] + ux * b_dist, start[1] + uy * b_dist)
        pygame.draw.line(target, color, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), width)
        distance += dash + gap


def fmt_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def kind_radius_label(kind: str) -> str:
    return f"{PIECE_NOUNS[kind][0]}{WANDERER_VISION[kind]}"


def board_square_color(x: int, y: int) -> tuple[int, int, int]:
    """Цвет клетки в классической раскраске: a1 (0, 0) — тёмная.

    Поворот доски на 180° меняет и x, и y на ``7 - x`` / ``7 - y``, поэтому
    чётность суммы сохраняется: тёмнопольный слон остаётся на тёмных клетках
    при любом выборе стороны.
    """
    dark = (x + y) % 2 == 0
    if in_box(x, y):
        return DARK_SQUARE if dark else LIGHT_SQUARE
    return WILD_DARK if dark else WILD_LIGHT


# ── Игра ────────────────────────────────────────────────────────────────────
class Game:
    def __init__(
        self,
        seed: int | None = None,
        preferences_path: str | os.PathLike | None = None,
        save_path: str | os.PathLike | None = None,
        engine=None,
        ai_think_delay: float | None = None,
    ) -> None:
        pygame.display.init()
        pygame.font.init()
        self.screen = pygame.display.set_mode(WINDOW_SIZE)
        pygame.display.set_caption(TITLE)
        self.fonts = FontBank()
        self.piece_art = PieceArtBank()
        self.preferences = Preferences.load(preferences_path)
        self.audio = AudioManager(
            music_volume=self.preferences.music_volume,
            sfx_volume=self.preferences.sfx_volume,
        )
        self.menu = MenuScreen(self.fonts, self.preferences)
        self.side_select = SideSelectScreen(self.fonts, self.piece_art, self.menu.background)
        self.save_store = SaveStore(save_path if save_path is not None else DEFAULT_SAVE_PATH)
        self.engine = engine if engine is not None else FairyStockfish()
        self._engine_warning_shown = False
        self._persist_current = False
        self._save_elapsed = 0.0
        self.ai_think_delay = (
            AI_THINK_SECONDS
            if ai_think_delay is None
            else max(0.0, float(ai_think_delay))
        )
        self._ai_job_token = 0
        self._ai_active_token: int | None = None
        self._ai_think_elapsed = 0.0
        self._ai_result: tuple[int, tuple[Coord, Coord] | None, BaseException | None] | None = None
        self._ai_worker: threading.Thread | None = None
        self._set_icon()
        self.clock = pygame.time.Clock()

        self.seed = seed
        self.running = True
        self.anim_time = 0.0
        self.viewport_rect = pygame.Rect(0, 0, VIEW_WIDTH, WINDOW_HEIGHT)
        self._fx = pygame.Surface((VIEW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        self._full_fx = pygame.Surface(WINDOW_SIZE, pygame.SRCALPHA)

        self._build_backgrounds()
        self._build_confetti()

        self.session: Session
        self.cam_x = 4.0
        self.cam_y = 4.0
        self.zoom = DEFAULT_ZOOM
        self.selected: Coord | None = None
        self.input_active = False
        self.input_text = ""
        self.input_error: str | None = None
        self.paused = False
        self.toast: dict | None = None
        self.restart_rect = pygame.Rect(0, 0, 0, 0)
        self.quit_rect = pygame.Rect(0, 0, 0, 0)
        self._audio_live = False
        self.new_game()
        self.show_menu()
        self._audio_live = True
        self._sync_audio()

    # ── Инициализация и новая партия ────────────────────────────────────────
    def _set_icon(self) -> None:
        icon = pygame.Surface((32, 32), pygame.SRCALPHA)
        pygame.draw.rect(icon, (12, 20, 35, 255), (2, 2, 28, 28), border_radius=9)
        pygame.draw.rect(icon, ACCENT, (2, 2, 28, 28), width=2, border_radius=9)
        glyph = self.fonts.render("bold", 24, "∞", ACCENT)
        icon.blit(glyph, glyph.get_rect(center=(16, 15)))
        pygame.display.set_icon(icon)

    def _build_backgrounds(self) -> None:
        # Звёздное небо тумана: тайл, который сдвигается с камерой.
        stars = pygame.Surface((VIEW_WIDTH, WINDOW_HEIGHT))
        stars.fill(FOG_COLOR)
        rng = random.Random(7319)
        for _ in range(150):
            x = rng.randrange(VIEW_WIDTH)
            y = rng.randrange(WINDOW_HEIGHT)
            value = rng.randrange(19, 56)
            radius = 1 if rng.random() < 0.86 else 2
            pygame.draw.circle(stars, (value, value + 5, value + 14), (x, y), radius)
        glow = pygame.Surface((VIEW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        for cx, cy, rad in ((120, 630, 150), (660, 130, 180), (690, 690, 110)):
            for step in range(12, 0, -1):
                radius = max(8, rad * step // 12)
                pygame.draw.circle(glow, (27, 59, 91, 3), (cx, cy), radius)
        stars.blit(glow, (0, 0))
        self.stars = stars

        sidebar = pygame.Surface((SIDEBAR_WIDTH, WINDOW_HEIGHT))
        top = PANEL_BG_TOP
        bottom = PANEL_BG
        for y in range(WINDOW_HEIGHT):
            t = y / max(1, WINDOW_HEIGHT - 1)
            color = tuple(int(round(top[i] * (1 - t) + bottom[i] * t)) for i in range(3))
            pygame.draw.line(sidebar, color, (0, y), (SIDEBAR_WIDTH, y))
        glow2 = pygame.Surface((SIDEBAR_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)
        for step in range(10, 0, -1):
            radius = 175 * step // 10
            pygame.draw.circle(glow2, (42, 100, 108, 3), (265, 36), radius)
        for step in range(7, 0, -1):
            radius = 95 * step // 7
            pygame.draw.circle(glow2, (120, 91, 40, 2), (25, 250), radius)
        sidebar.blit(glow2, (0, 0))
        self.sidebar_bg = sidebar

    def _build_confetti(self) -> None:
        rng = random.Random(2026)
        palette = [COMMANDER_GOLD, ACCENT, SUCCESS, TEXT_PRIMARY, WARN, (177, 143, 255)]
        self.confetti = []
        for i in range(78):
            self.confetti.append(
                {
                    "x": rng.random() * WINDOW_WIDTH,
                    "y": rng.random() * WINDOW_HEIGHT,
                    "speed": rng.uniform(20, 70),
                    "sway": rng.uniform(0.5, 1.8),
                    "phase": rng.uniform(0, math.tau),
                    "size": rng.uniform(2.5, 6.0),
                    "color": rng.choice(palette),
                    "shape": i % 3,
                    "alpha": rng.randrange(120, 225),
                }
            )

    def new_game(
        self,
        player_color: str = "w",
        opponent: str = "human",
        *,
        persist: bool = False,
    ) -> None:
        """Начать партию.

        По умолчанию сохраняется прежний свободный режим (все фигуры под
        управлением игрока). Экраны START → выбор стороны и «Продолжить»
        используют дуэль ``opponent="stockfish"`` с автосохранением.
        """
        self.scene = "game"
        self.session = Session(
            seed=self.seed, player_color=player_color, opponent=opponent
        )
        self.cam_x = 4.0   # центр коробки 0..7 по краям клеток
        self.cam_y = 4.0
        self.zoom = DEFAULT_ZOOM
        self.selected = None
        self.input_active = False
        self.input_text = ""
        self.input_error = None
        self.paused = False
        self.toast = None
        self.restart_rect = pygame.Rect(0, 0, 0, 0)
        self.quit_rect = pygame.Rect(0, 0, 0, 0)
        self._persist_current = bool(persist)
        self._save_elapsed = 0.0
        self._engine_warning_shown = False
        if getattr(self, "menu", None) is not None and self.menu.settings_open:
            self.menu.close_settings()
        if getattr(self, "_audio_live", False):
            self._sync_audio()
        if self._persist_current:
            self._autosave(force=True)
        self._cancel_ai_turn()

    def show_side_select(self, *, prefer_resume: bool = True) -> None:
        """Открыть экран выбора стороны.

        При входе из меню сохранённая партия предлагается первой. После
        финального экрана или команды «заново» фокус сразу на новой стороне.
        """
        if getattr(self, "_persist_current", False) and getattr(self, "scene", "") == "game":
            self._autosave(force=True)
        self.scene = "side_select"
        self.paused = False
        self.selected = None
        self._cancel_input()
        self.toast = None
        self.restart_rect = pygame.Rect(0, 0, 0, 0)
        self.quit_rect = pygame.Rect(0, 0, 0, 0)
        self._persist_current = False
        self._cancel_ai_turn()
        self.side_select.open(self.save_store.summary(), prefer_resume=prefer_resume)
        if getattr(self, "_audio_live", False):
            self._sync_audio()

    def continue_saved_game(self) -> bool:
        """Загрузить сохранение в текущую партию и включить автосохранение."""
        self._cancel_ai_turn()
        session = self.save_store.load()
        if session is None:
            self.notify("Сохранение не найдено или повреждено.", "warn")
            return False
        self.scene = "game"
        self.session = session
        self.cam_x = 4.0
        self.cam_y = 4.0
        self.zoom = DEFAULT_ZOOM
        self.selected = None
        self.input_active = False
        self.input_text = ""
        self.input_error = None
        self.paused = False
        self.toast = None
        self.restart_rect = pygame.Rect(0, 0, 0, 0)
        self.quit_rect = pygame.Rect(0, 0, 0, 0)
        self._persist_current = True
        self._save_elapsed = 0.0
        self._engine_warning_shown = False
        if self.session.game_over == "defeat":
            self._lose_cleanup()
        if getattr(self, "_audio_live", False):
            self._sync_audio()
        return True

    def show_menu(self) -> None:
        """Вернуться в главное меню; партия остаётся на паузе до нажатия START."""
        if getattr(self, "_persist_current", False) and getattr(self, "scene", "") == "game":
            self._autosave(force=True)
        self.scene = "menu"
        self.paused = False
        self.selected = None
        self._cancel_input()
        self.toast = None
        self.restart_rect = pygame.Rect(0, 0, 0, 0)
        self.quit_rect = pygame.Rect(0, 0, 0, 0)
        self._persist_current = False
        self._cancel_ai_turn()
        self.menu.open_menu()
        if getattr(self, "_audio_live", False):
            self._sync_audio()

    # ── Аудио ──────────────────────────────────────────────────────────────
    def _desired_music_key(self) -> str:
        """Тема, соответствующая текущему экрану и состоянию партии."""
        if self.scene in ("menu", "side_select"):
            return "menu"
        if self.session.game_over == "victory":
            return "victory"
        if self.session.game_over == "defeat":
            return "defeat"
        if self.session.game_over == "draw":
            return "menu"
        if self.paused:
            return "pause"
        return "game"

    def _sync_audio(self) -> None:
        """Привести громкость и музыку к текущему состоянию игры."""
        self.audio.set_volumes(
            music_volume=self.preferences.music_volume,
            sfx_volume=self.preferences.sfx_volume,
        )
        self.audio.play_music(self._desired_music_key())

    # ── Ориентация доски ────────────────────────────────────────────────────
    @property
    def flipped(self) -> bool:
        """Повёрнута ли доска на 180°: за чёрных играют снизу.

        Ориентация зависит только от выбранной стороны, поэтому она
        автоматически восстанавливается при загрузке сохранения.
        """
        session = getattr(self, "session", None)
        return session is not None and session.player_color == "b"

    @property
    def _flip_sign(self) -> int:
        """+1 для вида белых, −1 для повёрнутого вида чёрных."""
        return -1 if self.flipped else 1

    # ── Автосохранение и Fairy Stockfish ────────────────────────────────────
    def _lose_cleanup(self) -> None:
        """Проигранная партия не остаётся на диске."""
        self.save_store.delete()
        self._persist_current = False
        self._save_elapsed = 0.0

    def _autosave(self, *, force: bool = False) -> None:
        """Сохранить партию, если она не проиграна, и удалить сохранение при поражении."""
        if not getattr(self, "_persist_current", False):
            return
        session = getattr(self, "session", None)
        if session is None:
            return
        if session.game_over == "defeat":
            self._lose_cleanup()
            return
        if not force and self._save_elapsed < 1.0:
            return
        self.save_store.save(session)
        self._save_elapsed = 0.0
        if session.game_over is not None:
            # Победный/ничейный экран уже записан на диск: дальше он неизменен.
            self._persist_current = False

    def _notify_engine_problem(self, detail: str) -> None:
        if self._engine_warning_shown:
            return
        self._engine_warning_shown = True
        self.notify(
            "Fairy Stockfish недоступна — этот ход сделает запасной ИИ. "
            "Проверь assets/engine или переменную FAIRY_STOCKFISH_PATH.",
            "warn",
        )

    def _cancel_ai_turn(self, *, wait: bool = False) -> None:
        """Забыть незавершённый ход движка (старый результат придёт с чужим токеном)."""
        self._ai_job_token = getattr(self, "_ai_job_token", 0) + 1
        self._ai_active_token = None
        self._ai_think_elapsed = 0.0
        self._ai_result = None
        worker = getattr(self, "_ai_worker", None)
        if wait and worker is not None and worker.is_alive():
            worker.join(timeout=0.5)
        self._ai_worker = None

    def _start_ai_turn_job(self) -> None:
        """Запустить расчёт хода Fairy Stockfish в фоне по снимку позиции."""
        if self._ai_active_token is not None:
            return
        session = self.session
        if not session.is_ai_turn:
            return
        if not session.legal_ai_moves():
            session._refresh_outcome()
            self._autosave(force=True)
            return

        self._ai_job_token += 1
        token = self._ai_job_token
        self._ai_active_token = token
        self._ai_think_elapsed = 0.0
        self._ai_result = None
        # Рабочий поток не должен читать доску, которую основной цикл меняет
        # таймером/хаосом: передаём полный независимый снимок партии.
        snapshot = Session.from_dict(session.to_dict())
        engine = self.engine

        def work() -> None:
            move: tuple[Coord, Coord] | None = None
            error: BaseException | None = None
            try:
                if engine is not None:
                    move = engine.choose_move(snapshot)
            except Exception as exc:  # движок не должен ронять игру
                error = exc
            if self._ai_active_token == token:
                self._ai_result = (token, move, error)

        worker = threading.Thread(
            target=work,
            name=f"fairy-stockfish-turn-{token}",
            daemon=True,
        )
        self._ai_worker = worker
        worker.start()

    def _update_ai_turn(self, dt: float) -> bool:
        """Продвинуть «раздумье» Fairy Stockfish и применить готовый ход.

        Расчёт идёт в фоне, а минимальная пауза ``ai_think_delay`` тикает в
        основном цикле. Поэтому ход не появляется в тот же кадр, интерфейс
        остаётся отзывчивым, а таймер и анимации продолжают работать.
        """
        session = self.session
        if (
            self.scene != "game"
            or self.paused
            or session.game_over is not None
            or not session.is_ai_turn
            or self.input_active
        ):
            return False
        if self._ai_active_token is None:
            self._start_ai_turn_job()
            if self._ai_active_token is None:
                return False

        self._ai_think_elapsed += max(0.0, dt)
        if self._ai_think_elapsed < self.ai_think_delay:
            return False
        result = self._ai_result
        token = self._ai_active_token
        if result is None or result[0] != token:
            return False

        # Результат готов и минимальная пауза выдержана — забираем его.
        self._ai_active_token = None
        self._ai_result = None
        self._ai_worker = None
        self._ai_think_elapsed = 0.0
        _, move, error = result
        if error is not None:
            detail = (
                str(error)
                if isinstance(error, EngineUnavailable)
                else f"{type(error).__name__}: {error}"
            )
            self._notify_engine_problem(detail)
        if move is None or not session.is_ai_move_legal(*move):
            move = fallback_ai_move(session)
        if move is None:
            session._refresh_outcome()
            self._autosave(force=True)
            return False
        played = self._perform_move(move[0], move[1], far=False)
        if played:
            self.selected = None
        return played

    # ── Главный цикл ────────────────────────────────────────────────────────
    def run(self) -> None:
        try:
            while self.running:
                dt = self.clock.tick(FPS) / 1000.0
                for event in pygame.event.get():
                    self.handle_event(event)
                if not self.running:
                    break
                self._advance(dt)
                self.render()
                pygame.display.flip()
        finally:
            if getattr(self, "_persist_current", False):
                self._autosave(force=True)
            self._cancel_ai_turn(wait=True)
            if self.engine is not None and hasattr(self.engine, "close"):
                try:
                    self.engine.close()
                except Exception:
                    pass
            self.audio.shutdown()
            pygame.quit()

    def _advance(self, dt: float) -> None:
        """Один шаг времени: меню, анимации и (когда не на паузе) партия."""
        if self.scene == "menu":
            self.menu.update(dt)
            self._sync_audio()
            return
        if self.scene == "side_select":
            self.side_select.update(dt, self.preferences.animations)
            self._sync_audio()
            return
        if self.preferences.animations:
            self.anim_time += dt
        if self.session.game_over is None and not self.paused:
            self.session.advance(dt)
        if (
            self.session.game_over is None
            and not self.paused
            and self.session.is_ai_turn
        ):
            self._update_ai_turn(dt)
        if self._persist_current and self.session.game_over is None and not self.paused:
            self._save_elapsed += max(0.0, dt)
        self._autosave(force=self.session.game_over is not None)
        self._sync_selection()
        self._update_camera(min(dt, 0.05))
        self._sync_audio()

    def handle_event(self, event: pygame.event.Event) -> None:
        self._handle_event(event)
        if getattr(self, "_audio_live", False):
            self._sync_audio()

    def _handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
            return

        if self.scene == "side_select":
            action = self.side_select.handle_event(event)
            if action == "back":
                self.show_menu()
            elif action == "resume":
                if not self.continue_saved_game():
                    self.show_side_select()
            elif action in ("new:w", "new:b"):
                self.new_game(
                    player_color=action[-1], opponent="stockfish", persist=True
                )
            return

        if self.scene == "menu":
            action = self.menu.handle_event(event)
            if action == "start":
                self.show_side_select()
            elif action == "exit":
                self.running = False
            return

        if event.type == pygame.MOUSEWHEEL:
            if self.session.game_over is None and not self.paused and not self.input_active:
                mx, my = pygame.mouse.get_pos()
                if 0 <= mx < VIEW_WIDTH and 0 <= my < WINDOW_HEIGHT:
                    self._zoom_at(mx, my, 1.12 ** event.y)
            return

        if event.type == pygame.MOUSEBUTTONDOWN:
            if self.session.game_over is not None:
                if event.button == 1:
                    self._on_gameover_click(event.pos)
                return
            if self.paused or self.input_active:
                return
            if event.button == 1:
                if self.session.is_ai_turn:
                    self.notify("Сейчас ход Fairy Stockfish — подожди её ответ.", "info")
                    return
                self._on_board_click(event.pos)
            elif event.button == 3:
                self.selected = None
            return

        if event.type == pygame.KEYDOWN:
            self._on_key(event)

    def _on_key(self, event: pygame.event.Event) -> None:
        key = event.key

        if self.session.game_over is not None:
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_r):
                self.show_side_select(prefer_resume=False)
            elif key == pygame.K_m:
                self.show_menu()
            elif key == pygame.K_ESCAPE:
                self.running = False
            return

        if key in (pygame.K_p, pygame.K_h):
            self._cancel_input()
            self.paused = not self.paused
            return

        if self.paused:
            if key == pygame.K_ESCAPE:
                self.paused = False
            elif key == pygame.K_r:
                self.show_side_select(prefer_resume=False)
            elif key == pygame.K_m:
                self.show_menu()
            elif key == pygame.K_q:
                self.running = False
            return

        if self.input_active:
            self._on_input_key(event)
            return

        if self.session.is_ai_turn and key in (
            pygame.K_k, pygame.K_RETURN, pygame.K_KP_ENTER,
        ):
            self.notify("Сейчас ход Fairy Stockfish — подожди её ответ.", "info")
            return

        if key == pygame.K_ESCAPE:
            self.selected = None
        elif key == pygame.K_k:
            self._try_transfer()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._open_far_input()
        elif key == pygame.K_c:
            self._center_on_commander()

    def _on_gameover_click(self, pos: tuple[int, int]) -> None:
        if self.restart_rect.collidepoint(pos):
            self.show_side_select(prefer_resume=False)
        elif self.quit_rect.collidepoint(pos):
            self.running = False

    # ── Логика интерфейса ───────────────────────────────────────────────────
    def notify(self, text: str, tone: str = "info") -> None:
        self.toast = {"text": text, "tone": tone, "until": time.perf_counter() + TOAST_SECONDS}

    def _center_on_commander(self) -> None:
        pos = self.session.commander_pos()
        if pos is None:
            self.notify("Командующего сейчас нет на доске.", "warn")
            return
        self.cam_x = pos[0] + 0.5
        self.cam_y = pos[1] + 0.5
        self._clamp_camera()

    def _zoom_at(self, px: float, py: float, factor: float) -> None:
        if not (0 <= px < VIEW_WIDTH and 0 <= py < WINDOW_HEIGHT):
            return
        old = self.zoom
        new = clamp(old * factor, ZOOM_MIN, ZOOM_MAX)
        if abs(new - old) < 1e-9:
            return
        old_scale = CELL_SIZE * old
        new_scale = CELL_SIZE * new
        sign = self._flip_sign
        world_x = self.cam_x + sign * (px - VIEW_CENTER_X) / old_scale
        world_y = self.cam_y - sign * (py - VIEW_CENTER_Y) / old_scale
        self.zoom = new
        self.cam_x = world_x - sign * (px - VIEW_CENTER_X) / new_scale
        self.cam_y = world_y + sign * (py - VIEW_CENTER_Y) / new_scale
        self._clamp_camera()

    def _clamp_camera(self) -> None:
        low = WORLD_MIN - CAMERA_MARGIN
        high = WORLD_MAX + 1 + CAMERA_MARGIN
        self.cam_x = clamp(self.cam_x, low, high)
        self.cam_y = clamp(self.cam_y, low, high)

    def _update_camera(self, dt: float) -> None:
        if self.paused or self.session.game_over is not None or self.input_active:
            return
        keys = pygame.key.get_pressed()
        dx = int(bool(keys[pygame.K_d] or keys[pygame.K_RIGHT])) - int(bool(keys[pygame.K_a] or keys[pygame.K_LEFT]))
        dy = int(bool(keys[pygame.K_s] or keys[pygame.K_DOWN])) - int(bool(keys[pygame.K_w] or keys[pygame.K_UP]))
        if dx == 0 and dy == 0:
            return
        length = math.hypot(dx, dy)
        speed = CAMERA_SPEED * dt / (CELL_SIZE * self.zoom)
        sign = self._flip_sign
        self.cam_x += sign * dx / length * speed
        self.cam_y -= sign * dy / length * speed
        self._clamp_camera()

    def _sync_selection(self) -> None:
        if self.session.game_over is not None:
            self.selected = None
            if self.input_active:
                self._cancel_input()
            return
        if self.session.is_duel and self.session.turn != self.session.player_color:
            self.selected = None
            if self.input_active:
                self._cancel_input()
            return
        selected_piece = (
            self.session.board.get(self.selected)
            if self.selected is not None
            else None
        )
        if self.selected is not None and (
            selected_piece is None
            or (
                self.session.is_duel
                and selected_piece.color != self.session.player_color
            )
        ):
            self.selected = None
            if self.input_active:
                self._cancel_input()
            if not self.paused:
                self.notify("Выбранная фигура погибла, пока ты медлил.", "warn")

    def _cancel_input(self) -> None:
        self.input_active = False
        self.input_text = ""
        self.input_error = None

    def _open_far_input(self) -> None:
        if self.session.is_duel and self.session.turn != self.session.player_color:
            self.notify("Сейчас ход Fairy Stockfish — подожди её ответ.", "info")
            return
        if self.selected is None:
            self.notify("Сначала выбери фигуру, затем нажми Enter.", "info")
            return
        piece = self.session.board.get(self.selected)
        if piece is None:
            self._sync_selection()
            return
        if not is_slider(piece):
            self.notify("Дальний ход доступен только Слону, Ладье и Ферзю.", "warn")
            return
        self.input_active = True
        self.input_text = ""
        self.input_error = None
        self.toast = None

    def _on_input_key(self, event: pygame.event.Event) -> None:
        key = event.key
        if key == pygame.K_ESCAPE:
            self._cancel_input()
            return
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._submit_input()
            return
        if key == pygame.K_BACKSPACE:
            self.input_text = self.input_text[:-1]
            self.input_error = None
            return
        if key == pygame.K_DELETE:
            self.input_text = ""
            self.input_error = None
            return
        unicode = getattr(event, "unicode", "")
        if unicode and len(self.input_text) < 16 and all(ch in ALLOWED_INPUT_CHARS for ch in unicode):
            for bad, good in (("−", "-"), ("–", "-"), ("—", "-")):
                unicode = unicode.replace(bad, good)
            self.input_text += unicode
            self.input_error = None

    def _submit_input(self) -> None:
        if not self.input_active:
            return
        origin = self.selected
        piece = self.session.board.get(origin) if origin is not None else None
        if piece is None or not is_slider(piece):
            self._cancel_input()
            self.notify("Фигура больше не может совершить дальний ход.", "warn")
            return
        destination = parse_coordinates(self.input_text)
        if destination is None:
            self.input_error = "Нужны два целых числа: X, Y. Например, 12, -4."
            return
        if not in_world(*destination):
            self.input_error = f"Мир ограничен: X и Y от {WORLD_MIN} до {WORLD_MAX}."
            return
        if destination not in self.session.targets_for(origin, far=True):
            self.input_error = (
                f"{piece_name(piece)} не может попасть в ({destination[0]}, {destination[1]}): "
                "путь закрыт или клетка занята."
            )
            return
        if self._perform_move(origin, destination, far=True):
            self._cancel_input()
            self.selected = None
            self._sync_selection()
        else:
            self.input_error = "Ход не состоялся — проверь координаты."

    def _on_board_click(self, pos: tuple[int, int]) -> None:
        cell = self.screen_to_cell(pos)
        if cell is None or not in_world(*cell):
            return
        if self.session.is_duel and self.session.turn != self.session.player_color:
            self.notify("Сейчас ход Fairy Stockfish — подожди её ответ.", "info")
            return

        board = self.session.board
        if self.selected is not None:
            origin = self.selected
            origin_piece = board.get(origin)
            if origin_piece is None:
                self._sync_selection()
                return
            if cell == origin:
                self.selected = None
                return

            if cell in self.session.targets_for(origin, far=False):
                if self._perform_move(origin, cell, far=False):
                    self.selected = None
                    self._sync_selection()
                return
            piece_at_cell = board.get(cell)
            if piece_at_cell is not None:
                if (
                    not self.session.is_duel
                    or piece_at_cell.color == self.session.player_color
                ):
                    self.selected = cell
                return
            if cell in self.session.wanderers and board.is_visible(*cell):
                self.notify("Бродяга — не фигура: его нельзя взять ходом. Обойди зону.", "info")
                return
            if not board.is_visible(*cell):
                if is_slider(origin_piece):
                    self.notify("Клетка в тумане. Нажми Enter и введи координаты дальнего хода.", "info")
                else:
                    self.notify("Туда пока не видно. Каждый ход открывает ещё одну клетку вокруг коробки.", "info")
                return
            self.selected = None
            return

        piece_at_cell = board.get(cell)
        if piece_at_cell is not None:
            if (
                self.session.is_duel
                and piece_at_cell.color != self.session.player_color
            ):
                self.notify(
                    f"{piece_name(piece_at_cell)} — фигура Fairy Stockfish, ею управляет движок.",
                    "info",
                )
                return
            self.selected = cell

    def _perform_move(self, origin: Coord, destination: Coord, *, far: bool) -> bool:
        """Сделать ход и озвучить события, которые он вызвал.

        Звук хода слышен и для белых, и для чёрных фигур. Выход — это переход
        из коробки 0..7 наружу; взятие — ход на клетку с фигурой соперника.
        Эти события могут совпасть, тогда эффекты звучат вместе.
        """
        captured = self.session.board.get(destination) is not None
        turn_before = self.session.turn
        if not self.session.move(origin, destination, far=far):
            return False
        self.audio.play_sfx("move")
        if in_box(*origin) and not in_box(*destination):
            self.audio.play_sfx("exit")
        if captured:
            self.audio.play_sfx("capture")
        if self.session.is_duel and (
            self.session.turn != turn_before or self.session.game_over is not None
        ):
            self.selected = None
            self._cancel_input()
        self._autosave(force=True)
        return True

    def _try_transfer(self) -> None:
        if self.session.game_over is not None:
            return
        if self.session.is_ai_turn:
            self.notify("Сейчас ход Fairy Stockfish — подожди её ответ.", "info")
            return
        if self.session.transfer_power():
            self._cancel_input()
            self.selected = (
                self.session.commander_pos()
                if not self.session.is_duel
                or self.session.turn == self.session.player_color
                else None
            )
            adj = "Белого" if self.session.player_color == "w" else "Чёрного"
            self.notify(
                f"Корона у {adj} Ферзя. Король исчез навсегда — автопобеда больше недоступна.",
                "gold",
            )
            self._autosave(force=True)
        else:
            message = self.session.events[-1].text if self.session.events else "Передать власть сейчас нельзя."
            self.notify(message, "warn")

    # ── Координаты экрана и мира ────────────────────────────────────────────
    def _scale(self) -> float:
        return CELL_SIZE * self.zoom

    def screen_to_cell(self, pos: tuple[float, float]) -> Coord | None:
        px, py = pos
        if not (0 <= px < VIEW_WIDTH and 0 <= py < WINDOW_HEIGHT):
            return None
        scale = self._scale()
        sign = self._flip_sign
        world_x = self.cam_x + sign * (px - VIEW_CENTER_X) / scale
        world_y = self.cam_y - sign * (py - VIEW_CENTER_Y) / scale
        return int(math.floor(world_x)), int(math.floor(world_y))

    def _cell_center(self, cell: Coord) -> tuple[float, float]:
        scale = self._scale()
        sign = self._flip_sign
        return (
            VIEW_CENTER_X + sign * (cell[0] + 0.5 - self.cam_x) * scale,
            VIEW_CENTER_Y - sign * (cell[1] + 0.5 - self.cam_y) * scale,
        )

    def _cells_rect(self, x0: int, y0: int, x1: int, y1: int) -> pygame.Rect:
        """Экранный прямоугольник для клеток [x0, x1) × [y0, y1)."""
        scale = self._scale()
        sign = self._flip_sign
        edge_a = int(round(VIEW_CENTER_X + sign * (x0 - self.cam_x) * scale))
        edge_b = int(round(VIEW_CENTER_X + sign * (x1 - self.cam_x) * scale))
        left, right = min(edge_a, edge_b), max(edge_a, edge_b)
        edge_a = int(round(VIEW_CENTER_Y - sign * (y0 - self.cam_y) * scale))
        edge_b = int(round(VIEW_CENTER_Y - sign * (y1 - self.cam_y) * scale))
        top, bottom = min(edge_a, edge_b), max(edge_a, edge_b)
        return pygame.Rect(left, top, max(1, right - left), max(1, bottom - top))

    def _cell_rect(self, cell: Coord) -> pygame.Rect:
        return self._cells_rect(cell[0], cell[1], cell[0] + 1, cell[1] + 1)

    def _box_screen_rect(self) -> pygame.Rect:
        return self._cells_rect(BOX_MIN, BOX_MIN, BOX_MAX + 1, BOX_MAX + 1)

    def _visible_screen_rect(self) -> pygame.Rect:
        x_min, y_min, x_max, y_max = self.session.board.visible_bounds
        return self._cells_rect(x_min, y_min, x_max + 1, y_max + 1)

    def _zone_rect(self, wanderer: Wanderer) -> pygame.Rect:
        x, y = wanderer.pos
        r = wanderer.radius
        return self._cells_rect(x - r, y - r, x + r + 1, y + r + 1)

    def _hover_cell(self) -> Coord | None:
        try:
            if not pygame.mouse.get_focused():
                return None
            pos = pygame.mouse.get_pos()
        except pygame.error:
            return None
        return self.screen_to_cell(pos)

    # ── Отрисовка: мир ──────────────────────────────────────────────────────
    def render(self) -> None:
        if getattr(self, "_audio_live", False):
            self._sync_audio()
        if self.scene == "side_select":
            self.side_select.render(self.screen)
            return
        if self.scene == "menu":
            self.menu.render(self.screen)
            return
        self._draw_world()
        self._draw_sidebar()
        if self.session.game_over is not None:
            self._draw_gameover()
        elif self.paused:
            self._draw_pause()

    def _draw_world(self) -> None:
        surf = self.screen
        board = self.session.board
        surf.fill(FOG_COLOR)

        # Звёздный туман под клетками; немного параллакса при движении камеры.
        ox = int((-self.cam_x * 12.0 * self.zoom) % VIEW_WIDTH)
        oy = int((self.cam_y * 12.0 * self.zoom) % WINDOW_HEIGHT)
        for dx in (-VIEW_WIDTH, 0):
            for dy in (-WINDOW_HEIGHT, 0):
                surf.blit(self.stars, (ox + dx, oy + dy))

        x_min, y_min, x_max, y_max = board.visible_bounds
        vis_rect = self._visible_screen_rect()
        clip = self.viewport_rect.clip(vis_rect)
        scale = self._scale()

        if clip.w > 0 and clip.h > 0:
            # Какие клетки вообще попадают в окно?
            vx0 = self.cam_x - VIEW_CENTER_X / scale
            vx1 = self.cam_x + (VIEW_WIDTH - VIEW_CENTER_X) / scale
            vy0 = self.cam_y - VIEW_CENTER_Y / scale
            vy1 = self.cam_y + (WINDOW_HEIGHT - VIEW_CENTER_Y) / scale
            x_from = max(x_min, math.floor(vx0))
            x_to = min(x_max, math.ceil(vx1) - 1)
            y_from = max(y_min, math.floor(vy0))
            y_to = min(y_max, math.ceil(vy1) - 1)

            surf.set_clip(clip)
            for y in range(y_from, y_to + 1):
                for x in range(x_from, x_to + 1):
                    rect = self._cell_rect((x, y))
                    pygame.draw.rect(surf, board_square_color(x, y), rect)

            # Тонкая сетка поверх клеток — только внутри открытой области.
            self._fx.fill((0, 0, 0, 0))
            self._fx.set_clip(clip)
            sign = self._flip_sign
            for gx in range(x_from, x_to + 2):
                px = int(round(VIEW_CENTER_X + sign * (gx - self.cam_x) * scale))
                if clip.left <= px <= clip.right:
                    pygame.draw.line(self._fx, GRID_LINE, (px, clip.top), (px, clip.bottom), 1)
            for gy in range(y_from, y_to + 2):
                py = int(round(VIEW_CENTER_Y - sign * (gy - self.cam_y) * scale))
                if clip.top <= py <= clip.bottom:
                    pygame.draw.line(self._fx, GRID_LINE, (clip.left, py), (clip.right, py), 1)
            self._fx.set_clip(None)
            surf.blit(self._fx, (0, 0))

            if board.reveal > 0:
                pygame.draw.rect(
                    surf, VISIBLE_BORDER, vis_rect, width=1,
                    border_radius=max(2, int(round(4 * min(1.2, self.zoom)))),
                )
            box_rect = self._box_screen_rect()
            if box_rect.colliderect(clip.inflate(4, 4)):
                border_w = max(2, int(round(2.0 * min(1.3, self.zoom))))
                border_r = max(2, int(round(5 * min(1.2, self.zoom))))
                pygame.draw.rect(surf, BOX_BORDER, box_rect, width=border_w, border_radius=border_r)
            surf.set_clip(None)

        # Квадраты зрения видимых бродяг. Они обрезаны туманом войны.
        self._fx.fill((0, 0, 0, 0))
        if clip.w > 0 and clip.h > 0:
            self._fx.set_clip(clip)
            zone_radius = max(2, int(round(5 * min(1.2, self.zoom))))
            for w in self.session.wanderers.values():
                if not board.is_visible(*w.pos):
                    continue
                zone = self._zone_rect(w)
                if not zone.colliderect(clip):
                    continue
                pygame.draw.rect(self._fx, (*WANDERER_GRAY, 18), zone, border_radius=zone_radius)
                pygame.draw.rect(self._fx, (175, 185, 202, 54), zone, width=1, border_radius=zone_radius)
            self._fx.set_clip(None)
            surf.blit(self._fx, (0, 0))

        self._draw_markers_and_tokens()
        self._draw_axis_labels()
        self._draw_path_preview()
        self._draw_world_dom()

    def _draw_markers_and_tokens(self) -> None:
        surf = self.screen
        session = self.session
        board = session.board
        scale = self._scale()
        fx = self._fx

        fx.fill((0, 0, 0, 0))
        fx.set_clip(self.viewport_rect)

        # След последнего хода.
        if session.last_move is not None:
            radius = max(3, int(round(7 * self.zoom)))
            for cell in session.last_move:
                r = self._cell_rect(cell).inflate(-2, -2)
                pygame.draw.rect(fx, (*ACCENT, 24), r, border_radius=radius)
                pygame.draw.rect(fx, (*ACCENT, 62), r, width=1, border_radius=radius)

        hover = self._hover_cell()
        if hover is not None and in_world(*hover):
            r = self._cell_rect(hover).inflate(-1, -1)
            pygame.draw.rect(fx, (255, 255, 255, 34), r, width=1, border_radius=max(2, int(6 * self.zoom)))

        # Тёплое свечение вокруг Командующего (сама рамка — поверх фигуры).
        commander_pos = session.commander_pos()
        if commander_pos is not None:
            r = self._cell_rect(commander_pos).inflate(-2, -2)
            glow = max(1, int(round(2.2 * self.zoom)))
            pygame.draw.rect(
                fx, (*COMMANDER_GOLD, 24), r.inflate(glow * 4, glow * 4),
                width=glow * 2 + 2, border_radius=max(4, int(round(12 * self.zoom))),
            )

        selected_piece = board.get(self.selected) if self.selected is not None else None
        if self.selected is not None and selected_piece is not None:
            sr = self._cell_rect(self.selected).inflate(-2, -2)
            sel_radius = max(3, int(round(7 * self.zoom)))
            pygame.draw.rect(fx, (*ACCENT, 36), sr, border_radius=sel_radius)
            pygame.draw.rect(
                fx, (*ACCENT, 232), sr,
                width=max(1, int(round(2.0 * min(1.2, self.zoom)))), border_radius=sel_radius,
            )

            line_w = max(2, int(round(scale * 0.05)))
            targets = session.targets_for(self.selected, far=False) if self.preferences.show_hints else ()
            for dest in targets:
                cx, cy = self._cell_center(dest)
                target_piece = board.get(dest)
                dot_r = max(3.0, scale * 0.095)
                if target_piece is not None:
                    # Взятие: красное кольцо.
                    ring = max(5, int(round(scale * 0.31)))
                    pygame.draw.circle(fx, (*DANGER, 226), (int(round(cx)), int(round(cy))), ring, width=line_w)
                    pygame.draw.circle(
                        fx, (*DANGER, 226), (int(round(cx)), int(round(cy))),
                        max(2, int(round(dot_r * 0.55))),
                    )
                elif not in_box(*dest) and session.known_attacker(dest) is not None:
                    # Видимая опасность: красный крестик.
                    rr = max(4, int(round(scale * 0.18)))
                    pygame.draw.line(
                        fx, (*DANGER, 232),
                        (int(cx - rr), int(cy - rr)), (int(cx + rr), int(cy + rr)), line_w,
                    )
                    pygame.draw.line(
                        fx, (*DANGER, 232),
                        (int(cx - rr), int(cy + rr)), (int(cx + rr), int(cy - rr)), line_w,
                    )
                else:
                    color = (*WARN, 232) if not in_box(*dest) else (*ACCENT, 228)
                    pygame.draw.circle(
                        fx, color, (int(round(cx)), int(round(cy))), max(2, int(round(dot_r))),
                    )
                    pygame.draw.circle(
                        fx, (255, 255, 255, 38), (int(round(cx)), int(round(cy))),
                        max(4, int(round(dot_r * 1.9))), width=1,
                    )
        fx.set_clip(None)
        surf.blit(fx, (0, 0))

        # Фигуры игрока (видны даже в тумане, если туда кто-то добрался).
        margin = scale + 10
        for pos, piece in board.pieces.items():
            cx, cy = self._cell_center(pos)
            if not (-margin <= cx <= VIEW_WIDTH + margin and -margin <= cy <= WINDOW_HEIGHT + margin):
                continue
            self._paint_player_piece(surf, cx, cy, scale * PIECE_SIZE_RATIO, piece)

        # Серые бродяги — те же фигуры, перекрашенные в серый; видны в открытых клетках.
        for w in session.wanderers.values():
            if not board.is_visible(*w.pos):
                continue
            cx, cy = self._cell_center(w.pos)
            if not (-margin <= cx <= VIEW_WIDTH + margin and -margin <= cy <= WINDOW_HEIGHT + margin):
                continue
            self._paint_wanderer_piece(surf, cx, cy, scale * PIECE_SIZE_RATIO, w)

        # Золотая рамка Командующего — поверх фигуры, чтобы никогда не терялась.
        commander_pos = session.commander_pos()
        if commander_pos is not None:
            inset = max(1, int(round(scale * 0.075)))
            frame = self._cell_rect(commander_pos).inflate(-2 * inset, -2 * inset)
            if frame.colliderect(self.viewport_rect.inflate(8, 8)):
                frame_w = max(2, int(round(scale * 0.055)))
                frame_r = max(3, int(round(scale * 0.16)))
                pygame.draw.rect(surf, COMMANDER_GOLD, frame, width=frame_w, border_radius=frame_r)
                # Маленькая корона над рамкой: сразу читается как титул.
                crown_x = frame.centerx
                crown_y = frame.top - frame_w * 0.2
                if self.zoom >= 0.65:
                    cw = max(5.0, scale * 0.17)
                    ch = max(4.0, scale * 0.115)
                    points = [
                        (crown_x - cw, crown_y - ch),
                        (crown_x - cw * 0.45, crown_y - ch * 0.35),
                        (crown_x, crown_y - ch * 1.15),
                        (crown_x + cw * 0.45, crown_y - ch * 0.35),
                        (crown_x + cw, crown_y - ch),
                        (crown_x + cw * 0.76, crown_y + ch * 0.25),
                        (crown_x - cw * 0.76, crown_y + ch * 0.25),
                    ]
                    pygame.draw.polygon(surf, (20, 18, 14), points, width=0)
                    inner = [(crown_x + (px - crown_x) * 0.78, crown_y + (py - crown_y) * 0.78) for px, py in points]
                    pygame.draw.polygon(surf, COMMANDER_GOLD, inner)

    def _paint_player_piece(
        self,
        target: pygame.Surface,
        cx: float,
        cy: float,
        size: float,
        piece: Piece,
    ) -> None:
        xi, yi = int(round(cx)), int(round(cy))
        icon_size = max(10, int(round(size)))
        icon = self.piece_art.surface(piece.kind, piece.color, icon_size)
        target.blit(icon, icon.get_rect(center=(xi, yi)))

    def _paint_wanderer_piece(
        self,
        target: pygame.Surface,
        cx: float,
        cy: float,
        size: float,
        wanderer: Wanderer,
    ) -> None:
        xi, yi = int(round(cx)), int(round(cy))
        icon_size = max(10, int(round(size)))
        icon = self.piece_art.surface(wanderer.kind, "w", icon_size, wanderer=True)
        target.blit(icon, icon.get_rect(center=(xi, yi)))

    def _draw_axis_labels(self) -> None:
        """Числа 0..7 по нижнему и левому краю стартовой коробки."""
        if self.zoom < 0.62:
            return
        box_rect = self._box_screen_rect()
        if not box_rect.colliderect(self.viewport_rect.inflate(60, 60)):
            return
        size = max(9, min(13, int(round(11 * min(1.15, self.zoom)))))
        gap = max(11, int(round(15 * self.zoom)))
        color = (133, 151, 174)
        # При повороте на 180° подписи должны оставаться у нижнего и левого
        # краёв экрана, поэтому берём противоположные мировые ряды/столбцы.
        bottom_world_y = BOX_MAX if self.flipped else BOX_MIN
        left_world_x = BOX_MAX if self.flipped else BOX_MIN
        for i in range(8):
            cx, _ = self._cell_center((i, bottom_world_y))
            label_y = box_rect.bottom + gap
            if 0 <= cx < VIEW_WIDTH and 0 <= label_y < WINDOW_HEIGHT - 12:
                draw_text(self.screen, self.fonts, str(i), "semibold", size, color, (cx, label_y), "midtop")
            _, cy = self._cell_center((left_world_x, i))
            label_x = box_rect.left - gap
            if 8 <= label_x < VIEW_WIDTH and 0 <= cy < WINDOW_HEIGHT:
                draw_text(self.screen, self.fonts, str(i), "semibold", size, color, (label_x, cy), "midright")

    def _draw_path_preview(self) -> None:
        if not self.input_active or self.selected is None:
            return
        piece = self.session.board.get(self.selected)
        if piece is None or not is_slider(piece):
            return
        destination = parse_coordinates(self.input_text)
        if destination is None or not in_world(*destination):
            return
        valid = destination in self.session.targets_for(self.selected, far=True)
        color = (*ACCENT, 190) if valid else (*DANGER, 200)
        start = self._cell_center(self.selected)
        target = self._cell_center(destination)
        scale = self._scale()
        self._fx.fill((0, 0, 0, 0))
        self._fx.set_clip(self.viewport_rect)
        draw_dashed_line(
            self._fx, color, start, target,
            dash=max(5.0, scale * 0.16), gap=max(4.0, scale * 0.12), width=2,
        )
        if -scale <= target[0] <= VIEW_WIDTH + scale and -scale <= target[1] <= WINDOW_HEIGHT + scale:
            tx, ty = int(round(target[0])), int(round(target[1]))
            rr = max(7, int(round(scale * 0.28)))
            pygame.draw.circle(self._fx, color, (tx, ty), rr, width=2)
            pygame.draw.line(self._fx, color, (tx - rr - 5, ty), (tx - rr + 2, ty), 2)
            pygame.draw.line(self._fx, color, (tx + rr - 2, ty), (tx + rr + 5, ty), 2)
            pygame.draw.line(self._fx, color, (tx, ty - rr - 5), (tx, ty - rr + 2), 2)
            pygame.draw.line(self._fx, color, (tx, ty + rr - 2), (tx, ty + rr + 5), 2)
        self._fx.set_clip(None)
        self.screen.blit(self._fx, (0, 0))

    # ── Отрисовка: подсказки поверх мира ────────────────────────────────────
    def _draw_pill(
        self,
        rect: pygame.Rect,
        fill: tuple[int, ...] = (9, 15, 26, 205),
        border: tuple[int, ...] = (44, 64, 92, 232),
        radius: int | None = None,
    ) -> None:
        radius = rect.h // 2 if radius is None else radius
        draw_round_alpha(self.screen, rect, fill, radius=radius)
        draw_round_alpha(self.screen, rect, border, radius=radius, width=1)

    def _draw_top_pills(self) -> None:
        if self.session.game_over is not None:
            return
        surf, fonts, session = self.screen, self.fonts, self.session
        x_min, _, x_max, _ = session.board.visible_bounds
        move_text = f"ХОД {session.completed_moves:02d}"
        vis_text = f"ВИДИМОСТЬ  {x_min}…{x_max}²"
        zoom_text = f"{int(round(self.zoom * 100))}%"
        w_move = fonts.width("semibold", 12, move_text)
        w_vis = fonts.width("semibold", 12, vis_text)
        w_zoom = fonts.width("mono", 11, zoom_text)
        fps_text = None
        w_fps = 0
        if self.preferences.show_fps:
            measured_fps = self.clock.get_fps()
            fps_text = f"{measured_fps:.0f} FPS" if measured_fps > 0.5 else "FPS —"
            w_fps = fonts.width("mono", 11, fps_text)
        pill_w = int(86 + w_move + w_vis + w_zoom + (26 + w_fps if fps_text else 0))
        rect = pygame.Rect(18, 18, pill_w, 34)
        self._draw_pill(rect)

        cy = rect.centery
        pulse = (
            0.55 + 0.45 * abs(math.sin(self.anim_time * 2.6))
            if self.preferences.animations else 1.0
        )
        dot_col = tuple(int(c * pulse) for c in ACCENT) if not self.paused else TEXT_DIM
        pygame.draw.circle(surf, dot_col, (rect.x + 20, cy), 3)
        cursor = rect.x + 30
        draw_text(surf, fonts, move_text, "semibold", 12, ACCENT, (cursor, cy), "midleft")
        cursor += w_move + 12
        pygame.draw.line(surf, DIVIDER, (cursor, rect.top + 10), (cursor, rect.bottom - 10), 1)
        cursor += 13
        draw_text(surf, fonts, vis_text, "semibold", 12, TEXT_SOFT, (cursor, cy), "midleft")
        cursor += w_vis + 14
        draw_text(surf, fonts, zoom_text, "mono", 11, TEXT_MUTED, (cursor, cy), "midleft")
        cursor += w_zoom
        if fps_text is not None:
            cursor += 12
            pygame.draw.line(surf, DIVIDER, (cursor, rect.top + 10), (cursor, rect.bottom - 10), 1)
            cursor += 13
            draw_text(surf, fonts, fps_text, "mono", 11, TEXT_MUTED, (cursor, cy), "midleft")

        outside = session.outside_count
        outside_text = f"СНАРУЖИ: {outside}"
        w_out = fonts.width("semibold", 12, outside_text)
        right_w = int(46 + w_out)
        right = pygame.Rect(VIEW_WIDTH - 18 - right_w, 18, right_w, 34)
        self._draw_pill(right)
        if session.king_outside:
            tone = DANGER
        elif outside:
            tone = WARN
        else:
            tone = TEXT_MUTED
        pygame.draw.rect(surf, tone, (right.x + 16, right.centery - 4, 7, 7), border_radius=2)
        draw_text(
            surf, fonts, outside_text, "semibold", 12,
            tone if outside else TEXT_MUTED, (right.x + 30, right.centery), "midleft",
        )

        # Очередь хода в дуэли: чей ход и не объявлен ли шах игроку.
        if session.is_duel:
            if session.is_ai_turn:
                turn_text = "FAIRY STOCKFISH ДУМАЕТ…"
                turn_tone = TEXT_MUTED
            elif session.player_in_check():
                turn_text = "ШАХ  •  ЗАЩИТИ КОРОЛЯ"
                turn_tone = DANGER
            else:
                side = "БЕЛЫЕ" if session.player_color == "w" else "ЧЁРНЫЕ"
                turn_text = f"ТВОЙ ХОД  •  {side}"
                turn_tone = ACCENT
            turn_w = fonts.width("semibold", 12, turn_text) + 44
            center_x = (rect.right + right.left) // 2
            turn_rect = pygame.Rect(center_x - turn_w // 2, 18, turn_w, 34)
            self._draw_pill(
                turn_rect,
                fill=(28, 15, 21, 215) if turn_tone == DANGER else (9, 15, 26, 215),
                border=(*turn_tone, 150),
            )
            pulse = (
                0.45 + 0.55 * abs(math.sin(self.anim_time * 3.0))
                if self.preferences.animations else 1.0
            )
            dot_color = tuple(int(c * (pulse if session.is_ai_turn else 1.0)) for c in turn_tone)
            pygame.draw.circle(surf, dot_color, (turn_rect.x + 17, turn_rect.centery), 3)
            draw_text(
                surf, fonts, turn_text, "semibold", 12, turn_tone,
                (turn_rect.x + 28, turn_rect.centery), "midleft",
            )

    def _draw_sniper_warning(self) -> None:
        if self.session.game_over is not None or self.paused or self.session.outside_count == 0:
            return
        remaining = self.session.tick_remaining
        if remaining > 2.2:
            return
        pulse = (
            0.55 + 0.45 * abs(math.sin(self.anim_time * 6.0))
            if self.preferences.animations else 1.0
        )
        text = "СНАЙПЕРЫ НАВОДЯТСЯ"
        width = int(tracked_width(self.fonts, text, "semibold", 10, 1.5) + 30)
        rect = pygame.Rect((VIEW_WIDTH - width) // 2, 62, width, 24)
        draw_round_alpha(self.screen, rect, (33, 13, 19, int(175 * max(0.55, pulse))), radius=12)
        draw_round_alpha(self.screen, rect, (*DANGER, int(150 * pulse)), radius=12, width=1)
        draw_tracked(
            self.screen, self.fonts, text, "semibold", 10, DANGER,
            VIEW_CENTER_X, 67, 1.5, "center",
        )

    def _hover_tip_text(self, cell: Coord) -> tuple[str, tuple[int, int, int]] | None:
        if cell is None or not in_world(*cell):
            return None
        x, y = cell
        session = self.session
        board = session.board
        piece = board.get(cell)
        visible = board.is_visible(x, y)
        prefix = f"X {x}   Y {y}   •   "
        if piece is not None:
            if piece is session.commander:
                return prefix + f"{piece_name(piece)}  •  Командующий", COMMANDER_GOLD
            return prefix + piece_name(piece), TEXT_SOFT
        if visible and cell in session.wanderers:
            wanderer = session.wanderers[cell]
            return prefix + f"{wanderer.name.lower()}  •  зрение {wanderer.radius}", WANDERER_GRAY
        if not visible:
            return prefix + "туман войны", TEXT_MUTED
        if in_box(x, y):
            return prefix + "безопасная коробка", TEXT_MUTED
        return prefix + "открытая пустошь", TEXT_MUTED

    def _draw_hover_tip(self) -> None:
        if self.input_active or self.paused or self.session.game_over is not None:
            return
        info = self._hover_tip_text(self._hover_cell())
        if info is None:
            return
        text, tone = info
        width = int(self.fonts.width("semibold", 12, text) + 28)
        rect = pygame.Rect(18, WINDOW_HEIGHT - 72, min(width, VIEW_WIDTH - 36), 28)
        self._draw_pill(rect, fill=(8, 14, 25, 188), border=(42, 60, 85, 210), radius=12)
        pygame.draw.rect(self.screen, tone, (rect.x + 12, rect.centery - 4, 4, 8), border_radius=2)
        draw_text(
            self.screen, self.fonts, text, "semibold", 12, tone,
            (rect.x + 22, rect.centery), "midleft",
        )

    def _draw_help_strip(self) -> None:
        rect = pygame.Rect(16, WINDOW_HEIGHT - 34, VIEW_WIDTH - 32, 24)
        self._draw_pill(rect, fill=(8, 14, 25, 172), border=(38, 56, 80, 185), radius=12)
        if self.session.is_duel and self.session.is_ai_turn:
            text = "Fairy Stockfish выбирает ход…   ·   P — пауза   ·   колесо — зум"
        elif self.session.is_duel:
            text = (
                "ЛКМ — выбрать / сходить   ·   Enter — дальний ход   ·   "
                "K — власть (не под шахом)   ·   P — пауза"
            )
        else:
            text = (
                "ЛКМ — выбрать / сходить   ·   Enter — дальний ход   ·   "
                "K — власть   ·   P — пауза   ·   колесо — зум"
            )
        draw_text(
            self.screen, self.fonts, text, "regular", 11, TEXT_MUTED,
            (VIEW_CENTER_X, rect.centery), "center",
        )

    def _draw_input_bar(self) -> None:
        if not self.input_active:
            return
        surf, fonts = self.screen, self.fonts
        rect = pygame.Rect(82, 674, 616, 86)
        draw_round_alpha(surf, rect.move(0, 5), (3, 6, 12, 160), radius=18)
        draw_round_alpha(surf, rect, (10, 17, 30, 243), radius=18)
        border = (*DANGER, 235) if self.input_error else (*ACCENT_DIM, 245)
        draw_round_alpha(surf, rect, border, radius=18, width=1)

        x = rect.x + 20
        title_w = draw_tracked(
            surf, fonts, "ДАЛЬНИЙ ХОД", "semibold", 10, ACCENT, x, rect.y + 9, 1.4,
        )
        piece = self.session.board.get(self.selected) if self.selected is not None else None
        if piece is not None and self.selected is not None:
            info = f"•  {piece_name(piece)}  ({self.selected[0]}, {self.selected[1]})"
            draw_text(surf, fonts, info, "regular", 11, TEXT_MUTED, (x + title_w + 12, rect.y + 8))

        field = pygame.Rect(rect.x + 20, rect.y + 28, 384, 31)
        pygame.draw.rect(surf, (6, 11, 21), field, border_radius=8)
        pygame.draw.rect(
            surf, DANGER if self.input_error else CARD_BORDER_LIGHT, field,
            width=1, border_radius=8,
        )
        text_x = field.x + 11
        text_y = field.centery
        if self.input_text:
            draw_text(surf, fonts, self.input_text, "mono", 16, TEXT_PRIMARY, (text_x, text_y), "midleft")
            caret_x = text_x + fonts.width("mono", 16, self.input_text) + 2
        else:
            placeholder = "X, Y   ·   например, -12, 26"
            draw_text(surf, fonts, placeholder, "regular", 13, TEXT_DIM, (text_x, text_y), "midleft")
            caret_x = text_x
        if not self.preferences.animations or (self.anim_time * 1.7) % 1.0 < 0.55:
            pygame.draw.line(surf, ACCENT, (caret_x, field.top + 7), (caret_x, field.bottom - 7), 2)

        right_x = field.right + 16
        draw_text(surf, fonts, "Enter — в путь", "semibold", 12, ACCENT, (right_x, rect.y + 34))
        draw_text(surf, fonts, "Esc — отмена", "regular", 11, TEXT_MUTED, (right_x, rect.y + 53))

        if self.input_error:
            draw_text(surf, fonts, self.input_error, "regular", 12, DANGER, (x, rect.y + 62))
        else:
            hint = "Целые X, Y. Мир: от −150 до 150. Линия хода должна быть свободна."
            draw_text(surf, fonts, hint, "regular", 12, TEXT_MUTED, (x, rect.y + 62))

    def _draw_toast(self) -> None:
        toast = self.toast
        if toast is None or self.paused or self.session.game_over is not None:
            return
        if time.perf_counter() >= toast["until"]:
            self.toast = None
            return
        fonts = self.fonts
        lines = fonts.wrap(toast["text"], "regular", 13, 612)
        line_h = 20
        width = min(664, max(fonts.width("regular", 13, line) for line in lines) + 44)
        height = 16 + len(lines) * line_h
        rect = pygame.Rect((VIEW_WIDTH - width) // 2, 668 - height, width, height)
        tone = tone_color(toast["tone"])
        draw_round_alpha(self.screen, rect.move(0, 4), (3, 6, 12, 145), radius=16)
        draw_round_alpha(self.screen, rect, (10, 17, 30, 237), radius=16)
        draw_round_alpha(self.screen, rect, (*tone, 170), radius=16, width=1)
        y = rect.y + 8
        for line in lines:
            draw_text(self.screen, fonts, line, "regular", 13, tone, (VIEW_CENTER_X, y), "midtop")
            y += line_h

    def _draw_world_dom(self) -> None:
        self._draw_top_pills()
        self._draw_sniper_warning()
        self._draw_hover_tip()
        if self.input_active:
            self._draw_input_bar()
        else:
            self._draw_help_strip()
        self._draw_toast()

    # ── Отрисовка: правая панель ────────────────────────────────────────────
    def _draw_card(
        self,
        rect: pygame.Rect,
        fill: tuple[int, int, int] = CARD_BG,
        border: tuple[int, int, int] = CARD_BORDER,
        radius: int = 16,
    ) -> None:
        pygame.draw.rect(self.screen, SHADOW, rect.move(0, 3), border_radius=radius)
        pygame.draw.rect(self.screen, fill, rect, border_radius=radius)
        pygame.draw.rect(self.screen, border, rect, width=1, border_radius=radius)

    def _draw_sidebar(self) -> None:
        surf, fonts, session = self.screen, self.fonts, self.session
        ox = SIDEBAR_X
        surf.blit(self.sidebar_bg, (ox, 0))
        pygame.draw.line(surf, DIVIDER, (ox, 0), (ox, WINDOW_HEIGHT), 1)

        # Логотип и подзаголовок.
        x = ox + 20
        logo_y = 9
        w_ch = draw_text(surf, fonts, "ch", "bold", 36, TEXT_PRIMARY, (x, logo_y)).width
        w_inf = draw_text(surf, fonts, "∞", "bold", 36, ACCENT, (x + w_ch, logo_y)).width
        draw_text(surf, fonts, "ss", "bold", 36, TEXT_PRIMARY, (x + w_ch + w_inf - 2, logo_y))
        logo_h = fonts.font("bold", 36).get_height()
        pygame.draw.line(surf, DIVIDER, (ox + 20, 62), (WINDOW_WIDTH - 20, 62), 1)

        # 1. Командующий.
        card = pygame.Rect(ox + 20, 88, 280, 88)
        has_commander = session.commander is not None
        self._draw_card(card, fill=(19, 25, 39), border=(63, 54, 38) if has_commander else CARD_BORDER)
        px = card.x + 18
        draw_tracked(
            surf, fonts, "КОМАНДУЮЩИЙ", "semibold", 10, COMMANDER_GOLD,
            px, card.y + 11, 1.35,
        )
        if has_commander:
            draw_text(
                surf, fonts, piece_name(session.commander), "semibold", 20, TEXT_PRIMARY,
                (px, card.y + 31),
            )
            if session.king_retired:
                sub = "Король уже в путешествии"
            elif session.is_duel and session.player_in_check():
                sub = "под шахом  •  власть передать нельзя"
            else:
                sub = "золотая рамка  •  гибель = поражение"
            draw_text(surf, fonts, sub, "regular", 11, TEXT_MUTED, (px, card.y + 62))
            cx, cy = card.right - 31, card.centery + 1
            self._paint_player_piece(surf, cx, cy, 46, session.commander)
            pygame.draw.circle(surf, COMMANDER_GOLD, (int(cx), int(cy)), 25, width=2)
        else:
            draw_text(surf, fonts, "Нет на доске", "semibold", 18, TEXT_MUTED, (px, card.y + 34))

        # 2. Снайперский таймер.
        card = pygame.Rect(ox + 20, 186, 280, 112)
        self._draw_card(card)
        draw_tracked(surf, fonts, "СНАЙПЕРСКИЙ ЗАЛП", "semibold", 10, ACCENT, px, card.y + 11, 1.2)
        draw_text(surf, fonts, "до следующего залпа", "regular", 11, TEXT_MUTED, (px, card.y + 27))
        remaining = session.tick_remaining
        if self.paused:
            draw_text(surf, fonts, "ПАУЗА", "semibold", 21, TEXT_MUTED, (card.right - 18, card.y + 13), "topright")
        else:
            time_color = WARN if remaining <= 1.5 else TEXT_PRIMARY
            draw_text(
                surf, fonts, f"{remaining:.1f} с", "semibold", 25, time_color,
                (card.right - 18, card.y + 7), "topright",
            )
        bar = pygame.Rect(px, card.y + 48, 244, 8)
        pygame.draw.rect(surf, (9, 15, 27), bar, border_radius=4)
        progress = clamp(remaining / CHECK_INTERVAL, 0.0, 1.0)
        if progress > 0:
            fill_w = max(2, int(round(bar.w * progress)))
            bar_color = TEXT_DIM if self.paused else (WARN if remaining <= 1.5 else ACCENT)
            pygame.draw.rect(surf, bar_color, (bar.x, bar.y, fill_w, bar.h), border_radius=4)
        outside = session.outside_count
        line1 = f"снаружи: {outside}   •   обычные — 40%"
        draw_text(surf, fonts, line1, "semibold", 11, WARN if outside else TEXT_MUTED, (px, card.y + 63))
        draw_text(
            surf, fonts, "Король — ровно 90% на каждой проверке", "regular", 11, TEXT_MUTED,
            (px, card.y + 80),
        )

        # 3. Испытание Короля (только пока Король снаружи) или подсказка о цели.
        card = pygame.Rect(ox + 20, 308, 280, 104)
        if session.king_outside:
            self._draw_card(card, fill=CARD_BG_WARM, border=(88, 69, 37))
            draw_tracked(
                surf, fonts, "ИСПЫТАНИЕ КОРОЛЯ", "semibold", 10, COMMANDER_GOLD,
                px, card.y + 12, 1.1,
            )
            draw_text(
                surf, fonts, f"{session.trial_survived}/{KING_TRIAL_TARGET}", "semibold", 25,
                COMMANDER_GOLD, (card.right - 18, card.y + 6), "topright",
            )
            for i in range(KING_TRIAL_TARGET):
                pcx = px + 7 + i * 29
                pcy = card.y + 47
                if i < session.trial_survived:
                    pygame.draw.circle(surf, COMMANDER_GOLD, (pcx, pcy), 6)
                    pygame.draw.circle(surf, (255, 230, 165), (pcx, pcy), 6, width=1)
                else:
                    pygame.draw.circle(surf, (16, 23, 35), (pcx, pcy), 6)
                    pygame.draw.circle(surf, (96, 78, 47), (pcx, pcy), 6, width=2)
            left = KING_TRIAL_TARGET - session.trial_survived
            if left == 1:
                bottom_line = "Ещё одна проверка — и автопобеда!"
            else:
                bottom_line = f"До автопобеды: {left}  •  шанс выжить: 10%"
            draw_text(surf, fonts, bottom_line, "regular", 11, TEXT_SOFT, (px, card.y + 72))
        else:
            self._draw_card(card)
            draw_tracked(surf, fonts, "ЦЕЛЬ", "semibold", 10, TEXT_MUTED, px, card.y + 12, 1.25)
            if session.king_retired:
                body = (
                    "Король ушёл в путешествие. Испытание и автопобеда больше недоступны — "
                    "остаётся выживать."
                )
            else:
                body = (
                    "Выведи Короля за коробку и переживи 5 проверок. [K] отправит его в путешествие, "
                    "но отнимет автопобеду."
                )
            lines = fonts.wrap(body, "regular", 12, 244)
            line_h = fonts.line_height("regular", 12)
            for i, line in enumerate(lines[:4]):
                draw_text(surf, fonts, line, "regular", 12, TEXT_SOFT, (px, card.y + 33 + i * line_h))

        # 4. Хроника событий.
        card = pygame.Rect(ox + 20, 422, 280, 314)
        self._draw_card(card)
        draw_tracked(surf, fonts, "ХРОНИКА", "semibold", 10, ACCENT, px, card.y + 12, 1.4)
        draw_text(
            surf, fonts, f"ХОД {session.completed_moves:02d}", "mono", 10, TEXT_DIM,
            (card.right - 18, card.y + 13), "topright",
        )
        pygame.draw.line(surf, DIVIDER, (px, card.y + 33), (card.right - 18, card.y + 33), 1)
        self._draw_log(
            pygame.Rect(px, card.y + 43, 244, 258),
        )

        # Нижняя строка-легенда.
        footer_y = 742
        left_text = f"СЕРАЯ СТАЯ: {len(session.wanderers)}"
        draw_text(surf, fonts, left_text, "semibold", 11, TEXT_MUTED, (ox + 20, footer_y))
        out_color = DANGER if session.king_outside else (WARN if outside else TEXT_MUTED)
        draw_text(
            surf, fonts, f"СНАРУЖИ: {outside}", "semibold", 11, out_color,
            (WINDOW_WIDTH - 20, footer_y), "topright",
        )
        radii = "ЗРЕНИЕ   " + "   ".join(kind_radius_label(k) for k in "PNBRQ")
        draw_tracked(surf, fonts, radii, "semibold", 9, TEXT_DIM, ox + 20, footer_y + 15, 1.05)
        draw_text(
            surf, fonts,
            f"ЗУМ {int(round(self.zoom * 100))}%   •   WASD — камера   •   H — правила",
            "regular", 10, TEXT_DIM, (ox + 20, footer_y + 30),
        )

    def _draw_log(self, area: pygame.Rect) -> None:
        surf, fonts = self.screen, self.fonts
        lh = fonts.line_height("regular", 13)
        gap = 7
        max_width = area.w - 12
        blocks: list[tuple[list[str], tuple[int, int, int]]] = []
        total = 0
        for entry in reversed(list(self.session.events)):
            wrapped = fonts.wrap(entry.text, "regular", 13, max_width)
            block_h = len(wrapped) * lh
            extra = block_h + (gap if blocks else 0)
            if total + extra > area.h:
                break
            blocks.append((wrapped, tone_color(entry.tone)))
            total += extra
        blocks.reverse()
        y = area.y
        for index, (wrapped, color) in enumerate(blocks):
            if index > 0:
                y += gap
            for line_index, line in enumerate(wrapped):
                if line_index == 0:
                    pygame.draw.circle(surf, color, (area.x + 3, y + lh // 2 + 1), 2)
                draw_text(surf, fonts, line, "regular", 13, color, (area.x + 12, y))
                y += lh

    # ── Отрисовка: пауза и правила ──────────────────────────────────────────
    def _draw_pause(self) -> None:
        surf, fonts = self.screen, self.fonts
        self._fx.fill((4, 8, 15, 214))
        surf.blit(self._fx, (0, 0))

        if self.session.is_duel:
            side_word = "белыми" if self.session.player_color == "w" else "чёрными"
            bullets = [
                (ACCENT, f"Ты играешь {side_word}; Fairy Stockfish ведёт противоположную сторону и ходит в ответ. Шах — Король под боем: нужно уйти из-под него. Мат сопернику — победа, мат тебе — поражение."),
                (COMMANDER_GOLD, "Твой Король — Командующий; его гибель = поражение. K — передать титул своему Ферзю и исчезнуть навсегда. Под шахом передача власти запрещена."),
                (TEXT_SOFT, "Каждый ход открывает +1 клетку видимости со всех сторон. Клик — ход по видимой клетке. Enter — дальний ход слона, ладьи или ферзя с вводом координат."),
                (WARN, "Выход из коробки в видимую клетку: 25% выжить. Дальний прыжок за видимую область: 10%. Бродяга ест снаружи в квадрате зрения (П1 К2 С3 Л5 Ф8); слон, ладья и ферзь бродяг бьют и по своим линиям без ограничения радиуса."),
                (DANGER, "Каждые 5 секунд — снайперский залп. Обычные фигуры снаружи погибают с шансом 40%. Для твоего Короля шанс погибнуть ровно 90% на каждой проверке; выжил — счётчик +1."),
                (ACCENT, "Твой Король пережил 5 проверок подряд снаружи — автопобеда. Вернулся в коробку — счётчик сбрасывается в 0/5."),
            ]
        else:
            bullets = [
                (ACCENT, "Ты управляешь всеми 32 фигурами. Белые и чёрные ходят и бьют по-шахматному; ход всегда за тобой."),
                (COMMANDER_GOLD, "Белый Король — Командующий. Его гибель = поражение. K — Король передаёт титул белому Ферзю и исчезает навсегда; Ферзю автопобеда не положена."),
                (TEXT_SOFT, "Каждый ход открывает +1 клетку видимости со всех сторон. Клик — ход по видимой клетке. Enter — дальний ход слона, ладьи или ферзя с вводом координат."),
                (WARN, "Выход из коробки в видимую клетку: 25% выжить. Дальний прыжок за видимую область: 10%. Бродяга ест снаружи в квадрате зрения (П1 К2 С3 Л5 Ф8); слон, ладья и ферзь бродяг бьют и по своим линиям без ограничения радиуса."),
                (DANGER, "Каждые 5 секунд — снайперский залп. Обычные фигуры снаружи погибают с шансом 40%. Для Короля шанс погибнуть ровно 90% на каждой проверке; выжил — счётчик +1."),
                (ACCENT, "Король пережил 5 проверок подряд снаружи — автопобеда. Вернулся в коробку — счётчик сбрасывается в 0/5. Это работает только для белого Короля."),
            ]
        body_size = 14
        body_lh = fonts.line_height("regular", body_size)
        card_w = VIEW_WIDTH - 72
        left = 36 + 32
        right = 36 + card_w - 32
        wrap_w = right - left - 24
        title_h = fonts.font("bold", 32).get_height()
        footer_h = fonts.line_height("semibold", 12)
        bullets_h = sum(
            len(fonts.wrap(text, "regular", body_size, wrap_w)) * body_lh + 7
            for _, text in bullets
        )
        controls_h = 3 * 23 + fonts.font("regular", 12).get_height()
        card_h = (
            24 + 22 + title_h + 10 + 1 + 16
            + bullets_h + 2 + 1 + 13 + 20
            + controls_h + 28 + footer_h + 20
        )
        card = pygame.Rect(36, max(16, (WINDOW_HEIGHT - card_h) // 2), card_w, card_h)
        draw_round_alpha(surf, card.move(0, 8), (1, 3, 8, 150), radius=24)
        draw_round_alpha(surf, card, (13, 21, 36, 252), radius=24)
        draw_round_alpha(surf, card, (*ACCENT_DIM, 235), radius=24, width=1)

        y = card.y + 24
        draw_tracked(surf, fonts, "ПАУЗА", "semibold", 11, ACCENT, left, y, 2.0)
        draw_tracked(
            surf, fonts, "ТАЙМЕР ОСТАНОВЛЕН", "semibold", 9, TEXT_MUTED,
            right, y + 1, 1.35, "right",
        )
        y += 22
        title_rect = draw_text(surf, fonts, "Правила хаоса", "bold", 32, TEXT_PRIMARY, (left, y))
        y = title_rect.bottom + 10
        pygame.draw.line(surf, DIVIDER, (left, y), (right, y), 1)
        y += 16

        for tone, text in bullets:
            lines = fonts.wrap(text, "regular", body_size, wrap_w)
            dot_x = left + 5
            dot_y = y + body_lh // 2
            pygame.draw.polygon(
                surf, tone,
                [(dot_x, dot_y - 4), (dot_x + 4, dot_y), (dot_x, dot_y + 4), (dot_x - 4, dot_y)],
            )
            for line in lines:
                draw_text(surf, fonts, line, "regular", body_size, TEXT_SOFT, (left + 22, y))
                y += body_lh
            y += 7

        y += 2
        pygame.draw.line(surf, DIVIDER, (left, y), (right, y), 1)
        y += 13
        draw_tracked(surf, fonts, "УПРАВЛЕНИЕ", "semibold", 9, TEXT_MUTED, left, y, 1.5)
        y += 20
        controls_left = [
            ("WASD / стрелки", "свободная камера"),
            ("Колесо мыши", "зум к курсору"),
            ("ЛКМ", "выбрать фигуру или сходить"),
            ("ПКМ / Esc", "снять выбор"),
        ]
        controls_right = [
            ("Enter", "дальний ход (X, Y)"),
            ("K", "передать власть (не под шахом)" if self.session.is_duel else "передать власть Ферзю"),
            ("P / H", "пауза"),
            ("C", "центр на Командующем"),
        ]
        col_gap = 18
        col_w = (right - left - col_gap) // 2
        for i, (key, desc) in enumerate(controls_left):
            row_y = y + i * 23
            draw_text(surf, fonts, key, "semibold", 12, ACCENT, (left, row_y))
            key_w = fonts.width("semibold", 12, key)
            draw_text(surf, fonts, "— " + desc, "regular", 12, TEXT_SOFT, (left + key_w + 6, row_y))
        for i, (key, desc) in enumerate(controls_right):
            row_y = y + i * 23
            rx = left + col_w + col_gap
            draw_text(surf, fonts, key, "semibold", 12, ACCENT, (rx, row_y))
            key_w = fonts.width("semibold", 12, key)
            draw_text(surf, fonts, "— " + desc, "regular", 12, TEXT_SOFT, (rx + key_w + 6, row_y))

        footer = "P / Esc — продолжить   ·   R — заново   ·   M — в меню   ·   Q — выйти"
        draw_text(
            surf, fonts, footer, "semibold", 12, TEXT_MUTED,
            (VIEW_CENTER_X, card.bottom - 20 - footer_h), "midtop",
        )

    # ── Отрисовка: финальный экран ──────────────────────────────────────────
    def _draw_gameover(self) -> None:
        surf, fonts, session = self.screen, self.fonts, self.session
        victory = session.game_over == "victory"
        draw = session.game_over == "draw"
        accent = COMMANDER_GOLD if victory else (WARN if draw else DANGER)

        self._full_fx.fill((4, 8, 15, 228))
        surf.blit(self._full_fx, (0, 0))
        if victory:
            self._full_fx.fill((0, 0, 0, 0))
            for p in self.confetti:
                px = (p["x"] + self.anim_time * 12 * p["sway"]
                      + math.sin(self.anim_time * p["sway"] + p["phase"]) * 38) % WINDOW_WIDTH
                py = (p["y"] + self.anim_time * p["speed"]) % (WINDOW_HEIGHT + 30) - 15
                color = (*p["color"], p["alpha"])
                size = p["size"]
                if p["shape"] == 0:
                    pygame.draw.circle(self._full_fx, color, (int(px), int(py)), max(2, int(size * 0.6)))
                elif p["shape"] == 1:
                    angle = self.anim_time * 2.4 + p["phase"]
                    dx, dy = math.cos(angle) * size * 1.7, math.sin(angle) * size * 1.7
                    pygame.draw.line(
                        self._full_fx, color, (int(px - dx), int(py - dy)),
                        (int(px + dx), int(py + dy)), max(2, int(size * 0.55)),
                    )
                else:
                    pygame.draw.rect(
                        self._full_fx, color,
                        pygame.Rect(int(px - size), int(py - size * 0.55), int(size * 2), int(size * 1.1)),
                        border_radius=2,
                    )
            surf.blit(self._full_fx, (0, 0))

        if victory:
            title = "ПОБЕДА" if session.is_duel else "АВТОПОБЕДА"
            if session.outcome_kind == "checkmate":
                overline = "МАТ СОПЕРНИКУ"
            elif session.outcome_kind == "king_fallen":
                overline = "КОРОЛЬ СОПЕРНИКА ПОВЕРЖЕН"
            else:
                overline = "ИСПЫТАНИЕ ПРОЙДЕНО"
        elif draw:
            title = "НИЧЬЯ"
            overline = "ПАТ"
        else:
            title = "ПОРАЖЕНИЕ"
            overline = (
                "МАТ СОПЕРНИКА"
                if session.outcome_kind == "checkmate_against"
                else "ПАРТИЯ ОКОНЧЕНА"
            )
        reason = session.outcome_reason or ("Партия окончена." if not victory else "Король прошёл испытание.")
        detail = session.outcome_detail

        card_w = 760
        pad_x = 54
        pad_top = 30
        inner_w = card_w - 2 * pad_x
        reason_size, reason_role = 20, "semibold"
        detail_role, detail_size = "regular", 14
        reason_lines = fonts.wrap(reason, reason_role, reason_size, inner_w)
        detail_lines = fonts.wrap(detail, detail_role, detail_size, inner_w) if detail else []
        reason_lh = fonts.line_height(reason_role, reason_size)
        detail_lh = fonts.line_height(detail_role, detail_size)
        title_size = 58
        title_surface = fonts.render("bold", title_size, title, accent)
        title_h = title_surface.get_height()
        stats_h, button_h = 68, 48
        card_h = (
            pad_top + 16 + 8 + title_h + 4 + 16 + 12
            + len(reason_lines) * reason_lh + 8
            + len(detail_lines) * detail_lh
            + 22 + stats_h + 22 + button_h + 14 + 16 + 28
        )
        card = pygame.Rect((WINDOW_WIDTH - card_w) // 2, max(20, (WINDOW_HEIGHT - card_h) // 2), card_w, card_h)

        draw_round_alpha(surf, card.move(0, 10), (0, 0, 0, 125), radius=26)
        draw_round_alpha(surf, card, (12, 20, 35, 252), radius=26)
        draw_round_alpha(surf, card, (*accent, 205), radius=26, width=2)

        cx = WINDOW_WIDTH // 2
        y = card.y + pad_top
        draw_tracked(
            surf, fonts, overline, "semibold", 11, accent, cx, y, 2.0, "center",
        )
        y += 16 + 8
        surf.blit(title_surface, title_surface.get_rect(midtop=(cx, y)))
        y += title_h + 4

        # Орнамент под заголовком.
        line_y = y + 8
        for direction in (-1, 1):
            start_x = cx + direction * 19
            end_x = cx + direction * 170
            pygame.draw.line(surf, accent, (start_x, line_y), (end_x, line_y), 1)
            pygame.draw.circle(surf, accent, (end_x, line_y), 2)
        pygame.draw.polygon(
            surf, accent,
            [(cx, line_y - 7), (cx + 7, line_y), (cx, line_y + 7), (cx - 7, line_y)],
            width=1,
        )
        y += 16 + 12

        for line in reason_lines:
            draw_text(surf, fonts, line, reason_role, reason_size, TEXT_PRIMARY, (cx, y), "midtop")
            y += reason_lh
        y += 8
        for line in detail_lines:
            draw_text(surf, fonts, line, detail_role, detail_size, TEXT_MUTED, (cx, y), "midtop")
            y += detail_lh
        y += 22

        # Три карточки статистики.
        stat_gap = 10
        stat_w = (inner_w - 2 * stat_gap) // 3
        stats = [
            ("ХОДОВ", f"{session.completed_moves}"),
            ("ВРЕМЯ", fmt_time(session.elapsed)),
            (
                ("СОПЕРНИК", "Fairy SF")
                if session.is_duel
                else ("ИСПЫТАНИЕ", f"{session.trial_survived}/{KING_TRIAL_TARGET}")
            ),
        ]
        for i, (label, value) in enumerate(stats):
            box = pygame.Rect(card.x + pad_x + i * (stat_w + stat_gap), y, stat_w, stats_h)
            draw_round_alpha(surf, box, (17, 26, 43, 245), radius=13)
            draw_round_alpha(surf, box, (*CARD_BORDER_LIGHT, 180), radius=13, width=1)
            draw_tracked(surf, fonts, label, "semibold", 9, TEXT_MUTED, box.x + 14, box.y + 10, 1.35)
            draw_text(surf, fonts, value, "semibold", 25, TEXT_PRIMARY, (box.x + 14, box.y + 29))
        y += stats_h + 22

        # Кнопки.
        primary_text = "Выбрать сторону   [Enter]"
        secondary_text = "Выйти   [Esc]"
        primary_w = fonts.width("semibold", 15, primary_text) + 58
        secondary_w = fonts.width("semibold", 15, secondary_text) + 50
        total_w = primary_w + 16 + secondary_w
        bx = cx - total_w // 2
        self.restart_rect = pygame.Rect(bx, y, primary_w, button_h)
        self.quit_rect = pygame.Rect(bx + primary_w + 16, y, secondary_w, button_h)
        try:
            mouse = pygame.mouse.get_pos()
            mouse_focused = bool(pygame.mouse.get_focused())
        except pygame.error:
            mouse, mouse_focused = (-1, -1), False

        for rect, text, primary in (
            (self.restart_rect, primary_text, True),
            (self.quit_rect, secondary_text, False),
        ):
            hovered = mouse_focused and rect.collidepoint(mouse)
            if primary:
                fill = accent if not hovered else tuple(min(255, int(c * 1.08 + 6)) for c in accent)
                text_color = (12, 18, 28)
            else:
                fill = (24, 36, 56) if hovered else (17, 27, 44)
                text_color = TEXT_PRIMARY if hovered else TEXT_SOFT
            pygame.draw.rect(surf, fill, rect, border_radius=14)
            if not primary:
                pygame.draw.rect(surf, CARD_BORDER_LIGHT, rect, width=1, border_radius=14)
            draw_text(
                surf, fonts, text, "semibold", 15, text_color,
                (rect.centerx, rect.centery - 1), "center",
            )
        y += button_h + 14

        footer = "Enter / R — выбрать сторону заново   ·   M — в меню   ·   Esc — выйти"
        draw_text(surf, fonts, footer, "regular", 11, TEXT_DIM, (cx, y), "midtop")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="ch∞ss — шахматная игра с туманом, хаосом и Fairy Stockfish."
    )
    parser.add_argument("--seed", type=int, default=None, help="детерминированный посев случайности")
    args = parser.parse_args(argv)
    game = Game(seed=args.seed)
    game.run()


if __name__ == "__main__":
    main()
