"""Главное меню ch∞ss: фон, PNG-кнопки и экран настроек.

Модуль не зависит от ``main``: ему достаточно банка шрифтов с методами
``render``/``width``.  Все четыре изображения из ``assets/menu`` используются
по назначению: ``menu.png`` — фон, ``start.png`` / ``settings.png`` /
``exit.png`` — лицевые стороны интерактивных кнопок.  Кнопки остаются на тех
местах, для которых нарисованы, поэтому при наведении двигается и светится
сама картинка, а не отдельная нарисованная подпись.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import pygame

from app_paths import bundle_dir, user_data_dir
from settings import (
    ACCENT,
    ACCENT_DIM,
    CARD_BG,
    CARD_BORDER,
    CARD_BORDER_LIGHT,
    DEFAULT_MUSIC_VOLUME,
    DEFAULT_SFX_VOLUME,
    DIVIDER,
    TEXT_DIM,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SOFT,
    VOLUME_STEP,
    WINDOW_HEIGHT,
    WINDOW_SIZE,
    WINDOW_WIDTH,
)

MENU_ART_DIR = bundle_dir() / "assets" / "menu"
DEFAULT_PREFERENCES_PATH = user_data_dir() / "preferences.json"

# Ключ, имя файла и пояснение для нижней строки меню.
MENU_BUTTONS = (
    ("start", "start.png", "Начать новую партию"),
    ("settings", "settings.png", "Открыть настройки"),
    ("exit", "exit.png", "Закрыть игру"),
)

# Переключатели: атрибут Preferences, заголовок и пояснение в настройках.
TOGGLE_OPTIONS = (
    (
        "show_hints",
        "Подсказки ходов",
        "Отмечать безопасные клетки, риск и угрозы после выбора фигуры.",
    ),
    (
        "animations",
        "Плавные анимации",
        "Пульс интерфейса, курсор ввода и конфетти на экране победы.",
    ),
    (
        "show_fps",
        "Счётчик кадров",
        "Показывать FPS поверх игрового поля во время партии.",
    ),
)

# Ползунки громкости. Значения хранятся в Preferences как float от 0.0 до 1.0.
VOLUME_OPTIONS = (
    (
        "music_volume",
        "Громкость музыки",
        "Меню, партия, пауза и финальные экраны.",
    ),
    (
        "sfx_volume",
        "Громкость эффектов",
        "Ходы, выход из коробки и взятие фигуры.",
    ),
)

# Все строки окна настроек сверху вниз: сначала переключатели, затем ползунки.
PREFERENCE_OPTIONS = TOGGLE_OPTIONS + VOLUME_OPTIONS
_TOGGLE_KEYS = tuple(option[0] for option in TOGGLE_OPTIONS)
_VOLUME_KEYS = tuple(option[0] for option in VOLUME_OPTIONS)
_PREFERENCE_KEYS = _TOGGLE_KEYS + _VOLUME_KEYS


def _clamp_volume(value: float) -> float:
    """Привести громкость к диапазону 0..1, отбросив некорректные значения."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return max(0.0, min(1.0, number))


@dataclass
class Preferences:
    """Пользовательские переключатели, сохраняемые рядом с игрой."""

    show_hints: bool = True
    animations: bool = True
    show_fps: bool = False
    music_volume: float = DEFAULT_MUSIC_VOLUME
    sfx_volume: float = DEFAULT_SFX_VOLUME
    storage_path: Path | None = field(default=None, repr=False, compare=False)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Preferences":
        storage = Path(path) if path is not None else DEFAULT_PREFERENCES_PATH
        preferences = cls(storage_path=storage)
        try:
            raw = json.loads(storage.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return preferences
        if isinstance(raw, dict):
            for key in _TOGGLE_KEYS:
                value = raw.get(key)
                if isinstance(value, bool):
                    setattr(preferences, key, value)
            for key in _VOLUME_KEYS:
                value = raw.get(key)
                # bool в Python — подкласс int, поэтому его явно отсеиваем.
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    setattr(preferences, key, round(_clamp_volume(value), 4))
        return preferences

    def save(self) -> bool:
        """Записать настройки; не ронять игру, если папка только для чтения."""
        if self.storage_path is None:
            return False
        payload: dict[str, object] = {"version": 1}
        for key in _TOGGLE_KEYS:
            payload[key] = bool(getattr(self, key))
        for key in _VOLUME_KEYS:
            payload[key] = round(_clamp_volume(getattr(self, key)), 4)
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            self.storage_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            return False
        return True

    def toggle(self, key: str) -> bool:
        if key not in _TOGGLE_KEYS:
            raise KeyError(key)
        value = not bool(getattr(self, key))
        setattr(self, key, value)
        self.save()
        return value

    def set_value(self, key: str, value: bool | float) -> bool | float:
        if key not in _PREFERENCE_KEYS:
            raise KeyError(key)
        if key in _TOGGLE_KEYS:
            value = bool(value)
        else:
            value = round(_clamp_volume(float(value)), 4)
        if getattr(self, key) != value:
            setattr(self, key, value)
            self.save()
        return value

    def reset(self) -> None:
        defaults = Preferences()
        for key in _PREFERENCE_KEYS:
            setattr(self, key, getattr(defaults, key))
        self.save()


@dataclass
class MenuButton:
    """Одна PNG-кнопка: обрезанная по альфе картинка и её место на экране."""

    key: str
    caption: str
    rect: pygame.Rect
    image: pygame.Surface

    @property
    def hit_rect(self) -> pygame.Rect:
        # Небольшой запас вокруг рамки делает тонкую рукописную обводку удобнее.
        return self.rect.inflate(8, 8)


# ── Небольшие помощники отрисовки ───────────────────────────────────────────
def _draw_round_alpha(
    target: pygame.Surface,
    rect: pygame.Rect,
    rgba: tuple[int, ...],
    radius: int = 0,
    width: int = 0,
) -> None:
    rect = pygame.Rect(rect)
    if rect.w <= 0 or rect.h <= 0:
        return
    layer = pygame.Surface((rect.w, rect.h), pygame.SRCALPHA)
    pygame.draw.rect(
        layer,
        rgba,
        layer.get_rect(),
        width=width,
        border_radius=min(max(0, int(radius)), min(rect.w, rect.h) // 2),
    )
    target.blit(layer, rect.topleft)


def _draw_text(
    target: pygame.Surface,
    fonts,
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


def _draw_tracked(
    target: pygame.Surface,
    fonts,
    text: str,
    role: str,
    size: int,
    color: tuple[int, ...],
    x: float,
    y: float,
    spacing: float = 1.3,
    align: str = "left",
) -> float:
    widths = [fonts.width(role, size, ch) for ch in text]
    total = sum(widths) + spacing * max(0, len(text) - 1)
    if align == "center":
        x -= total / 2
    elif align == "right":
        x -= total
    cursor = x
    for ch, ch_width in zip(text, widths):
        glyph = fonts.render(role, size, ch, color)
        target.blit(glyph, (int(round(cursor)), int(round(y))))
        cursor += ch_width + spacing
    return total


def _mix(color_a: tuple[int, ...], color_b: tuple[int, ...], amount: float) -> tuple[int, int, int]:
    amount = max(0.0, min(1.0, amount))
    return tuple(
        int(round(a * (1.0 - amount) + b * amount))
        for a, b in zip(color_a[:3], color_b[:3])
    )


class MenuScreen:
    """Меню, его фокус, мышь/клавиатура и модальное окно настроек."""

    def __init__(self, fonts, preferences: Preferences | None = None, *, art_dir: Path | None = None) -> None:
        self.fonts = fonts
        self.preferences = preferences if preferences is not None else Preferences()
        self.art_dir = Path(art_dir) if art_dir is not None else MENU_ART_DIR

        self.background = self._load_art("menu.png")
        self.buttons: list[MenuButton] = []
        for key, filename, caption in MENU_BUTTONS:
            art = self._load_art(filename)
            visible = art.get_bounding_rect(min_alpha=1).copy()
            if visible.w == 0 or visible.h == 0:
                raise ValueError(f"В {filename} нет видимой кнопки")
            # Храним только область с пикселями, но рисуем на исходном месте:
            # так композиция в точности совпадает с задуманной раскладкой PNG.
            self.buttons.append(
                MenuButton(key=key, caption=caption, rect=visible, image=art.subsurface(visible).copy())
            )
        self._buttons_by_key = {button.key: button for button in self.buttons}
        self._button_order = [button.key for button in self.buttons]
        self._blurred_background = self._make_blurred_background()

        # Геометрия окна настроек. Ряды и кнопки — настоящие Rect-ы для мыши.
        # Пять строк (три переключателя и два ползунка) помещаются в карточку
        # 860×736; координаты ниже — относительно её верхнего левого угла.
        self.card_rect = pygame.Rect(120, 32, 860, 736)
        self.row_rects = [
            pygame.Rect(self.card_rect.x + 40, self.card_rect.y + 150 + i * 88, 780, 78)
            for i in range(len(PREFERENCE_OPTIONS))
        ]
        self.switch_rects = {
            key: self._switch_rect(self.row_rects[i]) for i, key in enumerate(_TOGGLE_KEYS)
        }
        self.volume_tracks = {
            key: self._volume_track_rect(self.row_rects[len(TOGGLE_OPTIONS) + i])
            for i, key in enumerate(_VOLUME_KEYS)
        }
        self.volume_hit_rects = {
            key: rect.inflate(20, 30) for key, rect in self.volume_tracks.items()
        }
        button_y = self.card_rect.y + 614
        self.reset_rect = pygame.Rect(self.card_rect.x + 44, button_y, 190, 46)
        self.back_rect = pygame.Rect(self.card_rect.right - 44 - 206, button_y, 206, 46)
        self._dragging_volume: str | None = None

        self.time = 0.0
        self.open_menu()

    # ── Загрузка и состояние ────────────────────────────────────────────────
    def _load_art(self, filename: str) -> pygame.Surface:
        path = self.art_dir / filename
        try:
            art = pygame.image.load(str(path)).convert_alpha()
        except (pygame.error, FileNotFoundError) as exc:
            raise RuntimeError(f"Не удалось загрузить изображение меню {path}") from exc
        if art.get_size() != WINDOW_SIZE:
            raise ValueError(f"{filename}: ожидается {WINDOW_SIZE}, получено {art.get_size()}")
        return art

    def _make_blurred_background(self) -> pygame.Surface:
        """Дешёвое размытие для подложки настроек: уменьшить и растянуть."""
        tiny = pygame.transform.smoothscale(
            self.background, (max(1, WINDOW_WIDTH // 10), max(1, WINDOW_HEIGHT // 10))
        )
        return pygame.transform.smoothscale(tiny, WINDOW_SIZE)

    def open_menu(self) -> None:
        """Сбросить меню в стартовое состояние (фокус — на START)."""
        self.settings_open = False
        self.focus_key: str | None = "start"
        self.pressed_key: str | None = None
        self.panel_focus = 0
        self.panel_pressed: int | None = None
        self._dragging_volume = None
        self.time = 0.0

    def open_settings(self) -> None:
        self.settings_open = True
        self.pressed_key = None
        self.panel_focus = 0
        self.panel_pressed = None
        self._dragging_volume = None

    def close_settings(self) -> None:
        self.settings_open = False
        self.panel_pressed = None
        self._dragging_volume = None
        # Возвращаем фокус на ту кнопку, через которую открыли настройки.
        self.focus_key = "settings"

    def update(self, dt: float) -> None:
        """Продвинуть только декоративные часы; логика партии от них не зависит."""
        if self.preferences.animations:
            self.time += max(0.0, min(float(dt), 0.1))

    # ── Ввод: главное меню ──────────────────────────────────────────────────
    def _button_at(self, pos: tuple[float, float]) -> str | None:
        for button in self.buttons:
            if button.hit_rect.collidepoint(pos):
                return button.key
        return None

    def _move_menu_focus(self, step: int) -> None:
        if self.focus_key in self._button_order:
            index = self._button_order.index(self.focus_key)
        else:
            index = 0 if step >= 0 else len(self._button_order) - 1
        self.focus_key = self._button_order[(index + step) % len(self._button_order)]
        self.pressed_key = None

    def _activate_button(self, key: str) -> str | None:
        if key == "start":
            return "start"
        if key == "settings":
            self.open_settings()
            return None
        if key == "exit":
            return "exit"
        return None

    def _handle_menu_event(self, event: pygame.event.Event) -> str | None:
        if event.type == pygame.MOUSEMOTION:
            key = self._button_at(event.pos)
            if key is not None:
                self.focus_key = key
            return None

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            key = self._button_at(event.pos)
            if key is not None:
                self.focus_key = key
                self.pressed_key = key
            return None

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            pressed = self.pressed_key
            self.pressed_key = None
            key = self._button_at(event.pos)
            if pressed is not None and key == pressed:
                return self._activate_button(pressed)
            return None

        if event.type == pygame.WINDOWFOCUSLOST:
            self.pressed_key = None
            return None

        if event.type == pygame.KEYDOWN:
            key = event.key
            if key in (pygame.K_DOWN,):
                self._move_menu_focus(1)
            elif key in (pygame.K_UP,):
                self._move_menu_focus(-1)
            elif key == pygame.K_TAB:
                shift = bool(getattr(event, "mod", 0) & pygame.KMOD_SHIFT)
                self._move_menu_focus(-1 if shift else 1)
            elif key == pygame.K_HOME:
                self.focus_key = self._button_order[0]
                self.pressed_key = None
            elif key == pygame.K_END:
                self.focus_key = self._button_order[-1]
                self.pressed_key = None
            elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                if self.focus_key is not None:
                    return self._activate_button(self.focus_key)
        return None

    # ── Ввод: окно настроек ─────────────────────────────────────────────────
    @property
    def panel_item_count(self) -> int:
        # Все строки настроек, затем «Сбросить» и «Назад».
        return len(PREFERENCE_OPTIONS) + 2

    def _panel_item_at(self, pos: tuple[float, float]) -> int | None:
        for index, rect in enumerate(self.row_rects):
            if rect.collidepoint(pos):
                return index
        if self.reset_rect.collidepoint(pos):
            return len(PREFERENCE_OPTIONS)
        if self.back_rect.collidepoint(pos):
            return len(PREFERENCE_OPTIONS) + 1
        return None

    def _move_panel_focus(self, step: int) -> None:
        self.panel_focus = (self.panel_focus + step) % self.panel_item_count
        self.panel_pressed = None
        self._dragging_volume = None

    def _apply_preference(self, index: int, value: bool | None = None) -> None:
        key = TOGGLE_OPTIONS[index][0]
        if value is None:
            self.preferences.toggle(key)
        else:
            self.preferences.set_value(key, value)

    def _set_volume(self, key: str, value: float) -> None:
        self.preferences.set_value(key, value)

    def _set_volume_from_x(self, key: str, x: float) -> None:
        track = self.volume_tracks[key]
        fraction = (x - track.x) / max(1, track.w)
        self._set_volume(key, fraction)

    def _change_volume(self, key: str, delta: float) -> None:
        self._set_volume(key, getattr(self.preferences, key) + delta)

    def _activate_panel_item(self, index: int) -> None:
        if index < len(TOGGLE_OPTIONS):
            self._apply_preference(index)
        elif index < len(PREFERENCE_OPTIONS):
            # Ползунки меняются стрелками или мышью; Enter их не сбрасывает.
            return
        elif index == len(PREFERENCE_OPTIONS):
            self.preferences.reset()
        elif index == len(PREFERENCE_OPTIONS) + 1:
            self.close_settings()

    def _handle_settings_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.MOUSEMOTION:
            if self._dragging_volume is not None:
                self._set_volume_from_x(self._dragging_volume, event.pos[0])
                return
            index = self._panel_item_at(event.pos)
            if index is not None:
                self.panel_focus = index
            return

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            index = self._panel_item_at(event.pos)
            if index is not None:
                self.panel_focus = index
                self.panel_pressed = None
                if index < len(TOGGLE_OPTIONS):
                    self.panel_pressed = index
                elif index < len(PREFERENCE_OPTIONS):
                    key = VOLUME_OPTIONS[index - len(TOGGLE_OPTIONS)][0]
                    if self.volume_hit_rects[key].collidepoint(event.pos):
                        self._dragging_volume = key
                        self._set_volume_from_x(key, event.pos[0])
                else:
                    self.panel_pressed = index
            return

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self._dragging_volume is not None:
                key = self._dragging_volume
                self._set_volume_from_x(key, event.pos[0])
                self._dragging_volume = None
                return
            pressed = self.panel_pressed
            self.panel_pressed = None
            index = self._panel_item_at(event.pos)
            if pressed is not None and index == pressed:
                self._activate_panel_item(pressed)
            return

        if event.type == pygame.WINDOWFOCUSLOST:
            self.panel_pressed = None
            self._dragging_volume = None
            return

        if event.type != pygame.KEYDOWN:
            return
        key = event.key
        if key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
            self.close_settings()
        elif key == pygame.K_DOWN:
            self._move_panel_focus(1)
        elif key == pygame.K_UP:
            self._move_panel_focus(-1)
        elif key == pygame.K_TAB:
            shift = bool(getattr(event, "mod", 0) & pygame.KMOD_SHIFT)
            self._move_panel_focus(-1 if shift else 1)
        elif key == pygame.K_HOME:
            self.panel_focus = 0
            self.panel_pressed = None
            self._dragging_volume = None
        elif key == pygame.K_END:
            self.panel_focus = self.panel_item_count - 1
            self.panel_pressed = None
            self._dragging_volume = None
        elif key in (pygame.K_LEFT, pygame.K_RIGHT) and self.panel_focus < len(PREFERENCE_OPTIONS):
            if self.panel_focus < len(TOGGLE_OPTIONS):
                self._apply_preference(self.panel_focus, key == pygame.K_RIGHT)
            else:
                volume_key = VOLUME_OPTIONS[self.panel_focus - len(TOGGLE_OPTIONS)][0]
                self._change_volume(volume_key, VOLUME_STEP if key == pygame.K_RIGHT else -VOLUME_STEP)
            self.panel_pressed = None
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self.panel_pressed = None
            self._activate_panel_item(self.panel_focus)

    # ── События ─────────────────────────────────────────────────────────────
    def handle_event(self, event: pygame.event.Event) -> str | None:
        """Обработать событие; вернуть ``"start"``/``"exit"`` либо ``None``."""
        if self.settings_open:
            self._handle_settings_event(event)
            return None
        return self._handle_menu_event(event)

    # ── Отрисовка: меню ─────────────────────────────────────────────────────
    def _button_pulse(self, index: int) -> float:
        if not self.preferences.animations:
            return 0.72
        return 0.72 + 0.28 * (0.5 + 0.5 * math.sin(self.time * 2.4 + index * 0.8))

    def _draw_button_highlight(self, surface: pygame.Surface, button: MenuButton, pulse: float) -> None:
        rect = button.rect
        # Мягкое бирюзовое свечение снаружи: три слоя с разным радиусом.
        _draw_round_alpha(
            surface, rect.inflate(24, 24), (*ACCENT, int(9 + 5 * pulse)), radius=17
        )
        _draw_round_alpha(
            surface, rect.inflate(12, 12), (*ACCENT, int(13 + 8 * pulse)), radius=12
        )
        _draw_round_alpha(
            surface,
            rect.inflate(8, 8),
            (*ACCENT, int(126 + 58 * pulse)),
            radius=10,
            width=2,
        )
        # Лёгкая тонировка внутри рамки — исходный белый текст остаётся белым.
        _draw_round_alpha(surface, rect.inflate(-4, -4), (*ACCENT, int(18 + 9 * pulse)), radius=6)

    def _draw_button_art(self, surface: pygame.Surface, button: MenuButton, *, focused: bool, pressed: bool) -> None:
        art = button.image
        if focused:
            # Подмешиваем каплю бирюзы в серую обводку; белые буквы не темнеют.
            art = art.copy()
            art.fill((7, 15, 16, 0), special_flags=pygame.BLEND_RGBA_ADD)
        if pressed:
            art = art.copy()
            art.fill((206, 211, 214, 255), special_flags=pygame.BLEND_RGBA_MULT)

        scale = 0.985 if pressed else (1.022 if focused else 1.0)
        rect = button.rect.copy()
        if abs(scale - 1.0) > 1e-6:
            new_size = (max(1, round(art.get_width() * scale)), max(1, round(art.get_height() * scale)))
            art = pygame.transform.smoothscale(art, new_size)
            rect = art.get_rect(center=button.rect.center)
        else:
            rect = art.get_rect(topleft=button.rect.topleft)
        if pressed:
            rect.move_ip(0, 3)
        surface.blit(art, rect.topleft)

    def _draw_menu_buttons(self, surface: pygame.Surface) -> None:
        for index, button in enumerate(self.buttons):
            focused = button.key == self.focus_key
            pressed = focused and self.pressed_key == button.key
            if focused:
                self._draw_button_highlight(surface, button, self._button_pulse(index))
            self._draw_button_art(surface, button, focused=focused, pressed=pressed)

            if focused and not pressed:
                # Маленький бирюзовый шеврон справа подсказывает, что пункт выбран.
                ax = button.rect.right + 19
                cy = button.rect.centery
                shift = int(round(2 * math.sin(self.time * 4.0))) if self.preferences.animations else 0
                color = _mix(ACCENT_DIM, ACCENT, self._button_pulse(index))
                points = [(ax + shift, cy - 7), (ax + 9 + shift, cy), (ax + shift, cy + 7)]
                pygame.draw.lines(surface, color, False, points, 3)
                pygame.draw.line(
                    surface, _mix(ACCENT_DIM, (20, 34, 39), 0.55),
                    (ax + 17 + shift, cy), (ax + 36 + shift, cy), 1,
                )

    def _draw_menu_chrome(self, surface: pygame.Surface) -> None:
        fonts = self.fonts
        focused = self._buttons_by_key.get(self.focus_key) if self.focus_key else None
        caption = focused.caption if focused is not None else "Выберите пункт меню"
        _draw_text(surface, fonts, caption, "semibold", 13, TEXT_SOFT, (28, 717))
        hint = "↑ ↓ — выбрать   ·   Enter — подтвердить"
        _draw_text(surface, fonts, hint, "regular", 12, TEXT_MUTED, (28, 746))

        # Тонкая подпись версии у правого нижнего края — только в тёмной зоне.
        _draw_text(
            surface, fonts, "v1.0", "mono", 10, (66, 82, 104),
            (WINDOW_WIDTH - 24, WINDOW_HEIGHT - 22), "bottomright",
        )

    # ── Отрисовка: окно настроек ─────────────────────────────────────────────
    @staticmethod
    def _switch_rect(row: pygame.Rect) -> pygame.Rect:
        return pygame.Rect(row.right - 88, row.centery - 17, 64, 34)

    @staticmethod
    def _volume_track_rect(row: pygame.Rect) -> pygame.Rect:
        return pygame.Rect(row.right - 290, row.y + 51, 244, 8)

    def _draw_gear(self, surface: pygame.Surface, center: tuple[int, int]) -> None:
        cx, cy = center
        for i in range(8):
            angle = i * math.tau / 8 + math.pi / 8
            dx, dy = math.cos(angle), math.sin(angle)
            pygame.draw.line(
                surface,
                ACCENT_DIM,
                (int(round(cx + dx * 19)), int(round(cy + dy * 19))),
                (int(round(cx + dx * 29)), int(round(cy + dy * 29))),
                3,
            )
        pygame.draw.circle(surface, ACCENT_DIM, center, 16, width=3)
        pygame.draw.circle(surface, ACCENT, center, 5, width=2)

    def _draw_switch(self, surface: pygame.Surface, track: pygame.Rect, enabled: bool, focused: bool) -> None:
        if enabled:
            fill = ACCENT
            knob = (7, 20, 27)
            border = _mix(ACCENT, (255, 255, 255), 0.25)
        else:
            fill = (11, 20, 34)
            knob = TEXT_MUTED if not focused else TEXT_SOFT
            border = CARD_BORDER_LIGHT if focused else CARD_BORDER
        pygame.draw.rect(surface, fill, track, border_radius=track.h // 2)
        pygame.draw.rect(surface, border, track, width=1, border_radius=track.h // 2)
        knob_x = track.right - 18 if enabled else track.left + 18
        pygame.draw.circle(surface, knob, (knob_x, track.centery), 12)
        # Маленький блик на ручке делает переключатель объёмнее.
        if enabled:
            pygame.draw.circle(surface, (159, 236, 227), (knob_x - 4, track.centery - 4), 2)

    def _draw_volume_slider(
        self,
        surface: pygame.Surface,
        track: pygame.Rect,
        volume: float,
        focused: bool,
    ) -> None:
        volume = _clamp_volume(volume)
        # Тёмное корыто и четыре риски делений под ним.
        pygame.draw.rect(surface, (8, 15, 28), track, border_radius=track.h // 2)
        pygame.draw.rect(surface, CARD_BORDER, track, width=1, border_radius=track.h // 2)
        for i in range(5):
            tick_x = track.x + round(track.w * i / 4)
            tick_h = 5 if i in (0, 4) else 3
            pygame.draw.line(
                surface, DIVIDER, (tick_x, track.bottom + 5), (tick_x, track.bottom + 5 + tick_h), 1
            )
        fill_w = round(track.w * volume)
        if fill_w > 0:
            pygame.draw.rect(
                surface,
                ACCENT if focused else ACCENT_DIM,
                pygame.Rect(track.x, track.y, max(2, fill_w), track.h),
                border_radius=track.h // 2,
            )
        knob_x = track.x + fill_w
        if focused:
            pygame.draw.circle(surface, ACCENT_DIM, (knob_x, track.centery), 13, width=1)
        pygame.draw.circle(surface, (4, 9, 17), (knob_x, track.centery + 1), 11)
        if volume > 0:
            knob_color = ACCENT if focused else (142, 219, 211)
        else:
            knob_color = TEXT_SOFT if focused else TEXT_MUTED
        pygame.draw.circle(surface, knob_color, (knob_x, track.centery), 9)
        if volume > 0:
            pygame.draw.circle(surface, (201, 248, 241), (knob_x - 3, track.centery - 3), 2)

    def _draw_setting_rows(self, surface: pygame.Surface) -> None:
        fonts = self.fonts
        for index, (key, title, description) in enumerate(PREFERENCE_OPTIONS):
            rect = self.row_rects[index]
            focused = self.panel_focus == index
            pressed = focused and self.panel_pressed == index
            fill = (17, 29, 46) if focused else CARD_BG
            if pressed:
                fill = (12, 22, 36)
            _draw_round_alpha(surface, rect.move(0, 4), (1, 4, 10, 105), radius=16)
            _draw_round_alpha(surface, rect, (*fill, 245), radius=16)
            _draw_round_alpha(
                surface,
                rect,
                (*(ACCENT if focused else CARD_BORDER_LIGHT), 245 if focused else 200),
                radius=16,
                width=2 if focused else 1,
            )
            if focused:
                _draw_round_alpha(
                    surface,
                    pygame.Rect(rect.x, rect.y + 15, 4, rect.h - 30),
                    (*ACCENT, 255),
                    radius=2,
                )

            # Номер-бейдж слева.
            badge = pygame.Rect(rect.x + 18, rect.centery - 16, 32, 32)
            _draw_round_alpha(
                surface, badge, (*ACCENT_DIM, 86 if focused else 46), radius=9
            )
            _draw_round_alpha(
                surface, badge, (*ACCENT_DIM, 225 if focused else 145), radius=9, width=1
            )
            _draw_text(
                surface, fonts, f"{index + 1:02d}", "monobold", 11,
                ACCENT if focused else TEXT_MUTED, badge.center, "center",
            )

            _draw_text(
                surface, fonts, title, "semibold", 17,
                TEXT_PRIMARY if focused else TEXT_SOFT, (rect.x + 64, rect.y + 16),
            )
            _draw_text(
                surface, fonts, description, "regular", 13,
                TEXT_SOFT if focused else TEXT_MUTED, (rect.x + 64, rect.y + 45),
            )

            if index < len(TOGGLE_OPTIONS):
                enabled = bool(getattr(self.preferences, key))
                track = self.switch_rects[key]
                state_text = "ВКЛ" if enabled else "ВЫКЛ"
                _draw_tracked(
                    surface, fonts, state_text, "semibold", 10,
                    ACCENT if enabled else TEXT_MUTED,
                    track.x - 14, track.centery - 5, 1.2, "right",
                )
                self._draw_switch(surface, track, enabled, focused)
            else:
                volume = _clamp_volume(getattr(self.preferences, key))
                percent = int(round(volume * 100))
                track = self.volume_tracks[key]
                _draw_text(
                    surface, fonts, f"{percent}%", "semibold", 18,
                    ACCENT if percent > 0 else TEXT_MUTED,
                    (track.right, rect.y + 15), "topright",
                )
                self._draw_volume_slider(surface, track, volume, focused)

    def _draw_panel_button(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        label: str,
        *,
        primary: bool,
        focused: bool,
        pressed: bool,
    ) -> None:
        offset = 2 if pressed else 0
        draw_rect = rect.move(0, offset)
        _draw_round_alpha(surface, rect.move(0, 4), (0, 3, 8, 115), radius=13)
        if primary:
            fill = ACCENT if focused else ((19, 64, 70) if not pressed else (16, 52, 58))
            border = ACCENT if focused else ACCENT_DIM
            text_color = (8, 18, 25) if focused else TEXT_SOFT
        else:
            fill = (23, 38, 58) if focused else ((16, 27, 44) if not pressed else (12, 22, 37))
            border = ACCENT if focused else CARD_BORDER_LIGHT
            text_color = TEXT_PRIMARY if focused else TEXT_SOFT
        pygame.draw.rect(surface, fill, draw_rect, border_radius=13)
        pygame.draw.rect(surface, border, draw_rect, width=1, border_radius=13)
        _draw_text(
            surface, self.fonts, label, "semibold", 15, text_color,
            (draw_rect.centerx, draw_rect.centery - 1), "center",
        )

    def _draw_settings(self, surface: pygame.Surface) -> None:
        fonts = self.fonts
        card = self.card_rect

        # Размытый и затемнённый фон: меню уходит на второй план, карточка читается.
        surface.blit(self._blurred_background, (0, 0))
        dim = pygame.Surface(WINDOW_SIZE, pygame.SRCALPHA)
        dim.fill((3, 8, 17, 204))
        surface.blit(dim, (0, 0))

        # Тёплая внешняя подсветка и тень карточки.
        _draw_round_alpha(surface, card.inflate(34, 34), (*ACCENT_DIM, 12), radius=38)
        _draw_round_alpha(surface, card.move(0, 14).inflate(12, 12), (0, 2, 7, 135), radius=34)
        _draw_round_alpha(surface, card, (12, 20, 35, 252), radius=26)
        _draw_round_alpha(surface, card, (*ACCENT_DIM, 230), radius=26, width=1)
        # Тонкий световой акцент над заголовком.
        _draw_round_alpha(surface, pygame.Rect(card.x + 44, card.y + 24, 42, 3), (*ACCENT, 255), radius=1)

        _draw_tracked(
            surface, fonts, "CH∞SS   /   ПАРАМЕТРЫ ИГРЫ", "semibold", 10, ACCENT,
            card.x + 44, card.y + 38, 1.75,
        )
        _draw_text(
            surface, fonts, "Настройки", "bold", 38, TEXT_PRIMARY, (card.x + 44, card.y + 55)
        )
        _draw_text(
            surface, fonts, "Изменения применяются сразу.", "regular", 14, TEXT_MUTED,
            (card.x + 44, card.y + 108),
        )
        self._draw_gear(surface, (card.right - 76, card.y + 76))

        pygame.draw.line(surface, DIVIDER, (card.x + 40, card.y + 136), (card.right - 40, card.y + 136), 1)

        self._draw_setting_rows(surface)

        divider_y = self.card_rect.y + 596
        pygame.draw.line(surface, DIVIDER, (card.x + 40, divider_y), (card.right - 40, divider_y), 1)

        self._draw_panel_button(
            surface, self.reset_rect, "Сбросить",
            primary=False,
            focused=self.panel_focus == len(PREFERENCE_OPTIONS),
            pressed=self.panel_pressed == len(PREFERENCE_OPTIONS),
        )
        self._draw_panel_button(
            surface, self.back_rect, "Назад",
            primary=True,
            focused=self.panel_focus == len(PREFERENCE_OPTIONS) + 1,
            pressed=self.panel_pressed == len(PREFERENCE_OPTIONS) + 1,
        )
        footer = "↑ ↓ — выбрать   ·   Enter / ← → — изменить   ·   Esc — закрыть"
        _draw_text(
            surface, fonts, footer, "regular", 12, TEXT_MUTED,
            (card.centerx, card.y + 678), "midtop",
        )

    def render(self, surface: pygame.Surface) -> None:
        surface.blit(self.background, (0, 0))
        if self.settings_open:
            self._draw_settings(surface)
            return
        self._draw_menu_buttons(surface)
        self._draw_menu_chrome(surface)
