"""Экран выбора стороны перед новой партией против Fairy Stockfish."""
from __future__ import annotations

import math

import pygame

from settings import (
    ACCENT,
    ACCENT_DIM,
    CARD_BG,
    CARD_BORDER,
    CARD_BORDER_LIGHT,
    COMMANDER_GOLD,
    DIVIDER,
    SHADOW,
    SUCCESS,
    TEXT_DIM,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SOFT,
    WINDOW_HEIGHT,
    WINDOW_SIZE,
    WINDOW_WIDTH,
)

class SideSelectScreen:
    """Карточка «Выбери сторону» с продолжением сохранённой партии.

    ``handle_event`` возвращает одно из действий: ``"resume"``, ``"new:w"``,
    ``"new:b"``, ``"back"`` или ``None``. Экран не знает о ``Game`` и не меняет
    партию — только рисует и разбирает ввод.
    """

    def __init__(self, fonts, piece_art, background: pygame.Surface) -> None:
        self.fonts = fonts
        self.piece_art = piece_art
        self.background = background
        tiny = pygame.transform.smoothscale(self.background, (WINDOW_WIDTH // 8, WINDOW_HEIGHT // 8))
        self._backdrop = pygame.transform.smoothscale(tiny, WINDOW_SIZE).convert()

        self.card = pygame.Rect(60, 36, 980, 728)
        self.resume_rect = pygame.Rect(124, 180, 852, 64)
        card_w = 412
        self.side_rects = {
            "w": pygame.Rect(124, 264, card_w, 348),
            "b": pygame.Rect(564, 264, card_w, 348),
        }
        self.back_rect = pygame.Rect(124, 662, 164, 44)
        self.save_summary: dict | None = None
        self.focus_key: str = "w"
        self.pressed_key: str | None = None
        self.time = 0.0

    # ── Состояние и ввод ────────────────────────────────────────────────────
    def open(
        self, save_summary: dict | None = None, *, prefer_resume: bool = True
    ) -> None:
        self.save_summary = dict(save_summary) if save_summary else None
        self.focus_key = (
            "resume" if self.save_summary is not None and prefer_resume else "w"
        )
        self.pressed_key = None
        self.time = 0.0

    def _item_keys(self) -> list[str]:
        keys: list[str] = []
        if self.save_summary is not None:
            keys.append("resume")
        keys.extend(("w", "b"))
        return keys

    def _item_at(self, pos: tuple[float, float]) -> str | None:
        if self.save_summary is not None and self.resume_rect.collidepoint(pos):
            return "resume"
        for key, rect in self.side_rects.items():
            if rect.collidepoint(pos):
                return key
        return None

    def _move_focus(self, step: int) -> None:
        keys = self._item_keys()
        if self.focus_key in keys:
            index = keys.index(self.focus_key)
        else:
            index = 0 if step >= 0 else len(keys) - 1
        self.focus_key = keys[(index + step) % len(keys)]
        self.pressed_key = None

    def _action_for(self, key: str) -> str | None:
        if key == "resume":
            return "resume" if self.save_summary is not None else None
        if key in ("w", "b"):
            return f"new:{key}"
        if key == "back":
            return "back"
        return None

    def handle_event(self, event: pygame.event.Event) -> str | None:
        if event.type == pygame.MOUSEMOTION:
            key = self._item_at(event.pos)
            if key is not None:
                self.focus_key = key
            return None
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            key = self._item_at(event.pos)
            if key is not None:
                self.focus_key = key
                self.pressed_key = key
            elif self.back_rect.collidepoint(event.pos):
                self.focus_key = "back"
                self.pressed_key = "back"
            return None
        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            pressed = self.pressed_key
            self.pressed_key = None
            if pressed == "back":
                if self.back_rect.collidepoint(event.pos):
                    return "back"
                return None
            key = self._item_at(event.pos)
            if pressed is not None and key == pressed:
                return self._action_for(pressed)
            return None
        if event.type == pygame.WINDOWFOCUSLOST:
            self.pressed_key = None
            return None
        if event.type != pygame.KEYDOWN:
            return None

        key = event.key
        if key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
            return "back"
        if key in (pygame.K_LEFT, pygame.K_UP):
            self._move_focus(-1)
        elif key in (pygame.K_RIGHT, pygame.K_DOWN):
            self._move_focus(1)
        elif key == pygame.K_TAB:
            shift = bool(getattr(event, "mod", 0) & pygame.KMOD_SHIFT)
            self._move_focus(-1 if shift else 1)
        elif key == pygame.K_HOME:
            self.focus_key = self._item_keys()[0]
            self.pressed_key = None
        elif key == pygame.K_END:
            self.focus_key = self._item_keys()[-1]
            self.pressed_key = None
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self.pressed_key = None
            return self._action_for(self.focus_key)
        return None

    def update(self, dt: float, animations: bool = True) -> None:
        if animations:
            self.time += max(0.0, min(float(dt), 0.1))

    # ── Отрисовка ───────────────────────────────────────────────────────────
    def _text(
        self,
        surface: pygame.Surface,
        text: str,
        role: str,
        size: int,
        color: tuple[int, ...],
        pos: tuple[float, float],
        anchor: str = "topleft",
    ) -> pygame.Rect:
        rendered = self.fonts.render(role, size, text, color)
        rect = rendered.get_rect(**{anchor: (int(round(pos[0])), int(round(pos[1])))})
        surface.blit(rendered, rect)
        return rect

    def _tracked(
        self,
        surface: pygame.Surface,
        text: str,
        size: int,
        color: tuple[int, ...],
        x: float,
        y: float,
        spacing: float,
    ) -> None:
        cursor = x
        for char in text:
            glyph = self.fonts.render("semibold", size, char, color)
            surface.blit(glyph, (int(round(cursor)), int(round(y))))
            cursor += self.fonts.width("semibold", size, char) + spacing

    def _draw_resume(self, surface: pygame.Surface) -> None:
        rect = self.resume_rect
        focused = self.focus_key == "resume"
        pressed = self.pressed_key == "resume"
        offset = 2 if pressed else 0
        draw_rect = rect.move(0, offset)
        if focused:
            border = ACCENT
            fill = (20, 47, 57)
        else:
            border = CARD_BORDER_LIGHT
            fill = (17, 31, 49)
        pygame.draw.rect(surface, fill, draw_rect, border_radius=16)
        pygame.draw.rect(surface, border, draw_rect, width=2 if focused else 1, border_radius=16)
        if self.save_summary is None:
            self._text(
                surface, "Сохранённой партии нет", "semibold", 16, TEXT_MUTED,
                (draw_rect.x + 24, draw_rect.y + 15),
            )
            self._text(
                surface, "Выбери сторону для новой игры — она будет сохраняться автоматически.",
                "regular", 12, TEXT_DIM, (draw_rect.x + 24, draw_rect.y + 39),
            )
            return
        summary = self.save_summary
        side = "белых" if summary["player_color"] == "w" else "чёрных"
        human = summary.get("opponent") == "human"
        game_over = summary.get("game_over")
        if human:
            mode = "свободная игра"
        elif game_over == "victory":
            mode = "победа"
        elif game_over == "draw":
            mode = "ничья"
        else:
            mode = "партия продолжается"
        minutes, seconds = divmod(max(0, int(summary.get("elapsed", 0.0))), 60)
        info = (
            f"{mode}  ·  за {side}  ·  ходов: {summary.get('moves', 0)}  ·  "
            f"{minutes:02d}:{seconds:02d}"
        )
        self._text(
            surface, "ПРОДОЛЖИТЬ ПАРТИЮ", "semibold", 18, ACCENT if focused else TEXT_PRIMARY,
            (draw_rect.x + 24, draw_rect.y + 11),
        )
        self._text(
            surface, info, "regular", 12, TEXT_SOFT, (draw_rect.x + 24, draw_rect.y + 38),
        )
        self._text(
            surface, "СОХРАНЕНО", "semibold", 9, SUCCESS,
            (draw_rect.right - 90, draw_rect.centery), "midright",
        )
        # Стрелка справа, как у выбранного пункта меню.
        cy = draw_rect.centery
        ax = draw_rect.right - 48
        shift = int(round(2 * math.sin(self.time * 4.0)))
        pygame.draw.lines(
            surface, ACCENT if focused else ACCENT_DIM, False,
            [(ax + shift, cy - 7), (ax + 9 + shift, cy), (ax + shift, cy + 7)], 2,
        )

    def _draw_side_card(self, surface: pygame.Surface, key: str) -> None:
        rect = self.side_rects[key]
        focused = self.focus_key == key
        pressed = self.pressed_key == key
        draw_rect = rect.move(0, 2 if pressed else 0)
        white_side = key == "w"
        accent = COMMANDER_GOLD if white_side else ACCENT

        pygame.draw.rect(surface, SHADOW, rect.move(0, 7), border_radius=22)
        fill = (17, 30, 47) if focused else CARD_BG
        pygame.draw.rect(surface, fill, draw_rect, border_radius=22)
        pygame.draw.rect(
            surface, accent if focused else CARD_BORDER_LIGHT, draw_rect,
            width=2 if focused else 1, border_radius=22,
        )
        if focused:
            pulse = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(self.time * 2.6))
            glow = pygame.Surface(rect.inflate(26, 26).size, pygame.SRCALPHA)
            pygame.draw.rect(
                glow, (*accent, int(24 * pulse)), glow.get_rect(), width=5,
                border_radius=28,
            )
            surface.blit(glow, rect.inflate(26, 26).topleft)
            # Поверх свечения карточка остаётся чёткой.
            pygame.draw.rect(surface, fill, draw_rect, border_radius=22)
            pygame.draw.rect(
                surface, accent, draw_rect, width=2, border_radius=22,
            )

        # Номер стороны и маленькая метка выбора.
        self._text(
            surface, "01" if white_side else "02", "monobold", 11, accent if focused else TEXT_MUTED,
            (draw_rect.x + 22, draw_rect.y + 18),
        )
        if focused:
            self._text(
                surface, "ВЫБРАНО", "semibold", 9, accent,
                (draw_rect.right - 22, draw_rect.y + 19), "topright",
            )

        # Мягкое пятно под фигурой.
        halo = pygame.Surface((190, 150), pygame.SRCALPHA)
        for step in range(8, 0, -1):
            radius = 62 * step // 8
            pygame.draw.circle(halo, (*accent, 5), (95, 75), radius)
        surface.blit(halo, halo.get_rect(center=(draw_rect.centerx, draw_rect.y + 124)))

        king = self.piece_art.surface("K", key, 112)
        surface.blit(king, king.get_rect(center=(draw_rect.centerx, draw_rect.y + 122)))
        title = "БЕЛЫЕ" if white_side else "ЧЁРНЫЕ"
        self._text(
            surface, title, "bold", 31, TEXT_PRIMARY,
            (draw_rect.centerx, draw_rect.y + 197), "midtop",
        )
        underline = pygame.Rect(0, 0, 54, 3)
        underline.midtop = (draw_rect.centerx, draw_rect.y + 242)
        pygame.draw.rect(surface, accent, underline, border_radius=1)
        if white_side:
            line1 = "Ты играешь белыми и ходишь первым."
            line2 = "Fairy Stockfish поведёт чёрных."
        else:
            line1 = "Ты играешь чёрными."
            line2 = "Fairy Stockfish откроет партию белыми."
        self._text(
            surface, line1, "regular", 13, TEXT_SOFT,
            (draw_rect.centerx, draw_rect.y + 260), "midtop",
        )
        self._text(
            surface, line2, "regular", 13, TEXT_MUTED,
            (draw_rect.centerx, draw_rect.y + 281), "midtop",
        )
        hint = "Нажми, чтобы играть" if not focused else "Enter — подтвердить"
        self._text(
            surface, hint, "semibold", 11, accent if focused else TEXT_DIM,
            (draw_rect.centerx, draw_rect.bottom - 32), "midtop",
        )

    def render(self, surface: pygame.Surface) -> None:
        surface.blit(self._backdrop, (0, 0))
        dim = pygame.Surface(WINDOW_SIZE, pygame.SRCALPHA)
        dim.fill((3, 8, 17, 208))
        surface.blit(dim, (0, 0))

        card = self.card
        pygame.draw.rect(surface, (0, 3, 8), card.move(0, 12), border_radius=28)
        pygame.draw.rect(surface, (12, 20, 35), card, border_radius=28)
        pygame.draw.rect(surface, ACCENT_DIM, card, width=1, border_radius=28)
        pygame.draw.rect(surface, ACCENT, (card.x + 44, card.y + 28, 46, 3), border_radius=1)

        self._tracked(
            surface, "CH∞SS   /   НОВАЯ ПАРТИЯ", 10, ACCENT, card.x + 46, card.y + 45, 1.7,
        )
        self._text(
            surface, "Выбери сторону", "bold", 40, TEXT_PRIMARY, (card.x + 44, card.y + 66),
        )
        self._text(
            surface,
            "Противоположной стороной управляет Fairy Stockfish. Партия сохраняется, пока ты не проиграл.",
            "regular", 14, TEXT_MUTED, (card.x + 46, card.y + 124),
        )
        self._draw_resume(surface)
        for key in ("w", "b"):
            self._draw_side_card(surface, key)

        # Кнопка «Назад».
        focused = self.focus_key == "back" or self.pressed_key == "back"
        back_fill = (23, 38, 58) if focused else (16, 27, 44)
        pygame.draw.rect(
            surface, back_fill, self.back_rect.move(0, 2 if self.pressed_key == "back" else 0),
            border_radius=12,
        )
        pygame.draw.rect(
            surface, ACCENT if focused else CARD_BORDER_LIGHT, self.back_rect, width=1, border_radius=12,
        )
        self._text(
            surface, "←  В меню", "semibold", 14, TEXT_PRIMARY if focused else TEXT_SOFT,
            (self.back_rect.centerx, self.back_rect.centery - 1), "center",
        )
        self._text(
            surface,
            "← → — выбрать   ·   Enter — подтвердить   ·   Esc — в меню",
            "regular", 12, TEXT_MUTED,
            (card.right - 64, self.back_rect.centery), "midright",
        )
        self._text(
            surface,
            "Строгий шах и мат на доске 8×8  ·  туман, бродяги и снайперы остаются с тобой",
            "regular", 11, TEXT_DIM, (card.centerx, card.bottom - 30), "midtop",
        )
