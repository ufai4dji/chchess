"""Headless-тесты интерфейса ch∞ss (pygame-ce, драйвер dummy).

Запуск из корня проекта:
    python -m unittest tests.test_ui -v
"""
from __future__ import annotations

import os
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import main as game_main  # noqa: E402
from board import Piece  # noqa: E402
from settings import WANDERER_TINT, WINDOW_HEIGHT, WINDOW_SIZE, WINDOW_WIDTH  # noqa: E402


class FixedRandom:
    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    def random(self):
        self.calls += 1
        return self.values.pop(0)


class FakeKeys:
    def __init__(self, pressed=()):
        self.pressed = set(pressed)

    def __getitem__(self, key):
        return key in self.pressed


def key_event(key, unicode=""):
    return pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode, mod=0)


def click_event(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=(int(pos[0]), int(pos[1])))


def click_cell(game, cell, button=1):
    x, y = game._cell_center(cell)
    game.handle_event(click_event((int(round(x)), int(round(y))), button))


def type_text(game, text):
    for ch in text:
        game.handle_event(key_event(pygame.K_UNKNOWN, ch))


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.save_path = ROOT / "tests" / f".tmp-ui-save-{uuid.uuid4().hex}.json"
        cls.game = game_main.Game(seed=2, save_path=cls.save_path)

    @classmethod
    def tearDownClass(cls):
        pygame.quit()
        cls.save_path.unlink(missing_ok=True)

    def setUp(self):
        self.game = self.__class__.game
        self.game.running = True
        self.game.seed = 2
        self.game.save_store.delete()
        self.game.new_game()
        self.game.save_store.delete()
        self.game.session.wanderers.clear()
        self.game.session.rng = FixedRandom([0.0] * 30)
        pygame.event.clear()
        try:
            pygame.mouse.set_pos((900, 300))
        except pygame.error:
            pass
        self.game.render()

    # ── Базовое окно и отрисовка ────────────────────────────────────────────
    def test_window_and_initial_layout(self):
        self.assertEqual(pygame.display.get_surface().get_size(), WINDOW_SIZE)
        self.assertEqual(WINDOW_SIZE, (1100, 800))
        self.assertEqual((WINDOW_WIDTH, WINDOW_HEIGHT), (1100, 800))
        self.assertEqual((self.game.cam_x, self.game.cam_y), (4.0, 4.0))
        self.assertAlmostEqual(self.game.zoom, 1.0)
        self.assertEqual(len(self.game.session.board.pieces), 32)
        self.assertEqual(self.game.session.commander.kind, "K")
        # Все обязательные слои рисуются без исключений в разных состояниях.
        self.game.render()
        self.game.paused = True
        self.game.render()
        self.game.paused = False
        self.game.session._win()
        self.game.render()
        self.game.session.game_over = None
        self.game.session._lose("Командующий погиб: тест.", "Тестовая причина.")
        self.game.render()

    def test_click_select_and_move_pawn(self):
        g = self.game
        click_cell(g, (4, 1))
        self.assertEqual(g.selected, (4, 1))
        click_cell(g, (4, 4))
        # Пешка так далеко не ходит: выбор не сработал как ход.
        self.assertEqual(g.session.plies, 0)
        click_cell(g, (4, 1))   # выбор остался/вернулся
        click_cell(g, (4, 3))
        self.assertEqual(g.session.plies, 1)
        self.assertEqual(g.session.board.reveal, 1)
        self.assertEqual(g.session.board.get((4, 3)).kind, "P")
        self.assertIsNone(g.session.board.get((4, 1)))
        self.assertEqual(g.session.board.visible_bounds, (-1, -1, 8, 8))
        self.assertIsNone(g.selected)
        g.render()

    def test_knight_move_and_deselect(self):
        g = self.game
        click_cell(g, (1, 0))
        self.assertEqual(g.selected, (1, 0))
        click_cell(g, (2, 2))
        self.assertEqual(g.session.board.get((2, 2)).kind, "N")
        self.assertEqual(g.session.plies, 1)
        # ПКМ снимает выбор, не совершая хода.
        click_cell(g, (0, 1))
        self.assertEqual(g.selected, (0, 1))
        click_cell(g, (3, 3), button=3)
        self.assertIsNone(g.selected)
        self.assertEqual(g.session.plies, 1)

    def test_clicking_wanderer_does_not_capture_it(self):
        g = self.game
        from chaos import Wanderer

        g.session.wanderers[(9, 4)] = Wanderer("P", (9, 4))
        g.session.board.reveal = 2   # (9,4) становится видимой
        g.session.board.place(7, 3, Piece("N", "w"))
        moves_before = g.session.plies
        g.render()
        click_cell(g, (7, 3))
        self.assertEqual(g.selected, (7, 3))
        click_cell(g, (9, 4))   # клетка занята бродягой — хода нет
        self.assertEqual(g.session.plies, moves_before)
        self.assertEqual(g.selected, (7, 3))  # выбор остался, а не сбросился
        self.assertIsNotNone(g.toast)
        self.assertIn("Бродяга", g.toast["text"])
        g.render()

    # ── Дальний ход и строка ввода ──────────────────────────────────────────
    def test_far_move_flow_with_keyboard(self):
        g = self.game
        g.session.rng = FixedRandom([0.0])   # 0% < 10% — выжил
        click_cell(g, (0, 0))
        self.assertEqual(g.selected, (0, 0))
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertTrue(g.input_active)
        type_text(g, "-12, 0")
        self.assertEqual(g.input_text, "-12, 0")
        self.assertIsNone(g.input_error)
        g.render()   # строка ввода и предпросмотр пути рисуются
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertFalse(g.input_active)
        self.assertIsNone(g.selected)
        self.assertEqual(g.session.board.get((-12, 0)).kind, "R")
        self.assertEqual(g.session.plies, 1)
        self.assertEqual(g.session.board.reveal, 1)
        self.assertEqual(g.session.rng.calls, 1)
        g.render()

    def test_far_input_rejects_non_slider(self):
        g = self.game
        click_cell(g, (1, 0))
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertFalse(g.input_active)
        self.assertIsNotNone(g.toast)
        self.assertIn("Слону, Ладье и Ферзю", g.toast["text"])

    def test_far_input_errors_and_escape(self):
        g = self.game
        click_cell(g, (0, 0))
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertTrue(g.input_active)
        type_text(g, "abc")            # буквы игнорируются
        self.assertEqual(g.input_text, "")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertTrue(g.input_active)
        self.assertIsNotNone(g.input_error)
        self.assertIn("два целых числа", g.input_error)

        g.handle_event(key_event(pygame.K_BACKSPACE))
        type_text(g, "999, 0")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertTrue(g.input_active)
        self.assertIn("Мир ограничен", g.input_error)

        g.handle_event(key_event(pygame.K_ESCAPE))
        self.assertFalse(g.input_active)
        self.assertEqual(g.input_text, "")
        self.assertEqual(g.session.plies, 0)

    def test_far_input_blocked_path_error(self):
        g = self.game
        click_cell(g, (0, 0))          # ладья a1
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        type_text(g, "0, 5")           # вертикаль закрыта пешкой и чёрными фигурами
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertTrue(g.input_active)
        self.assertIsNotNone(g.input_error)
        self.assertEqual(g.session.plies, 0)
        g.render()

    def test_hotkeys_are_ignored_in_input_mode(self):
        g = self.game
        click_cell(g, (0, 0))
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        type_text(g, "к")
        g.handle_event(key_event(pygame.K_k, "к"))
        self.assertFalse(g.session.king_retired)
        self.assertTrue(g.input_active)
        self.assertEqual(g.input_text, "")

    # ── Командующий, пауза, рестарт ─────────────────────────────────────────
    def test_k_transfers_power_to_queen(self):
        g = self.game
        g.handle_event(key_event(pygame.K_k, "k"))
        self.assertTrue(g.session.king_retired)
        self.assertEqual(g.session.commander.kind, "Q")
        self.assertEqual(g.session.commander_pos(), (3, 0))
        self.assertIsNone(g.session.board.find("w", "K"))
        self.assertEqual(g.selected, (3, 0))
        self.assertIsNotNone(g.toast)
        g.render()
        # Повторное K не ломает партию и не находит Короля.
        g.handle_event(key_event(pygame.K_k, "k"))
        self.assertEqual(g.session.commander.kind, "Q")
        self.assertEqual(g.session.plies, 0)

    def test_pause_help_overlay_and_resume(self):
        g = self.game
        g.handle_event(key_event(pygame.K_p, "p"))
        self.assertTrue(g.paused)
        g.render()
        g.handle_event(key_event(pygame.K_ESCAPE))
        self.assertFalse(g.paused)
        g.handle_event(key_event(pygame.K_h, "h"))
        self.assertTrue(g.paused)
        g.handle_event(key_event(pygame.K_p, "p"))
        self.assertFalse(g.paused)

    def test_restart_from_pause(self):
        g = self.game
        click_cell(g, (4, 1))
        click_cell(g, (4, 3))
        self.assertEqual(g.session.plies, 1)
        g.handle_event(key_event(pygame.K_p, "p"))
        g.handle_event(key_event(pygame.K_r, "r"))
        self.assertFalse(g.paused)
        self.assertEqual(g.scene, "side_select")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.opponent, "stockfish")
        self.assertEqual(g.session.plies, 0)
        self.assertEqual(len(g.session.board.pieces), 32)
        self.assertEqual(g.selected, None)
        self.assertEqual(len(g.session.wanderers), sum(game_main.SPAWN_COUNTS.values()))

    # ── Камера ──────────────────────────────────────────────────────────────
    def test_camera_wasd_moves_and_respects_pause(self):
        g = self.game
        with patch.object(game_main.pygame.key, "get_pressed", return_value=FakeKeys({pygame.K_d})):
            g._update_camera(0.1)
            self.assertGreater(g.cam_x, 4.0)
            self.assertEqual(g.cam_y, 4.0)
        old_x, old_y = g.cam_x, g.cam_y
        g.paused = True
        with patch.object(game_main.pygame.key, "get_pressed", return_value=FakeKeys({pygame.K_w})):
            g._update_camera(0.1)
        self.assertEqual((g.cam_x, g.cam_y), (old_x, old_y))

    def test_camera_arrows_and_diagonal(self):
        g = self.game
        with patch.object(game_main.pygame.key, "get_pressed", return_value=FakeKeys({pygame.K_UP, pygame.K_LEFT})):
            g._update_camera(0.1)
        self.assertLess(g.cam_x, 4.0)
        self.assertGreater(g.cam_y, 4.0)
        self.assertAlmostEqual(abs(g.cam_x - 4.0), g.cam_y - 4.0, places=9)

    def test_zoom_keeps_point_under_cursor(self):
        g = self.game
        anchor = (240, 260)
        old_scale = game_main.CELL_SIZE * g.zoom
        world_x = g.cam_x + (anchor[0] - game_main.VIEW_CENTER_X) / old_scale
        world_y = g.cam_y - (anchor[1] - game_main.VIEW_CENTER_Y) / old_scale
        g._zoom_at(anchor[0], anchor[1], 1.5)
        new_scale = game_main.CELL_SIZE * g.zoom
        after_x = g.cam_x + (anchor[0] - game_main.VIEW_CENTER_X) / new_scale
        after_y = g.cam_y - (anchor[1] - game_main.VIEW_CENTER_Y) / new_scale
        self.assertAlmostEqual(world_x, after_x, places=9)
        self.assertAlmostEqual(world_y, after_y, places=9)
        self.assertGreater(g.zoom, 1.0)

    def test_mouse_wheel_over_board_zooms(self):
        g = self.game
        pygame.mouse.set_pos((300, 300))
        before = g.zoom
        g.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
        self.assertGreater(g.zoom, before)
        g.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-1))
        self.assertAlmostEqual(g.zoom, before, places=9)

    def test_zoom_limits(self):
        g = self.game
        for _ in range(100):
            g._zoom_at(300, 300, 1.5)
        self.assertAlmostEqual(g.zoom, game_main.ZOOM_MAX)
        for _ in range(200):
            g._zoom_at(300, 300, 0.5)
        self.assertAlmostEqual(g.zoom, game_main.ZOOM_MIN)

    def test_center_on_commander(self):
        g = self.game
        g.cam_x, g.cam_y = 30.0, -40.0
        g.handle_event(key_event(pygame.K_c, "c"))
        self.assertEqual((g.cam_x, g.cam_y), (4.5, 0.5))
        self.assertEqual(g.selected, None)

    # ── Финальные экраны и кнопки ───────────────────────────────────────────
    def test_victory_screen_restart_by_button(self):
        g = self.game
        g.session._win()
        g.render()
        self.assertEqual(g.session.game_over, "victory")
        self.assertGreater(g.restart_rect.w, 0)
        g.handle_event(click_event(g.restart_rect.center))
        self.assertEqual(g.scene, "side_select")
        g.render()
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "game")
        self.assertIsNone(g.session.game_over)
        self.assertEqual(g.session.plies, 0)
        self.assertFalse(g.session.king_retired)
        self.assertEqual(len(g.session.board.pieces), 32)
        self.assertEqual(g.selected, None)

    def test_defeat_screen_quit_by_button(self):
        g = self.game
        g.session._lose("Командующий погиб: тест.", "Причина.")
        g.render()
        self.assertEqual(g.session.game_over, "defeat")
        self.assertGreater(g.quit_rect.w, 0)
        g.running = True
        g.handle_event(click_event(g.quit_rect.center))
        self.assertFalse(g.running)

    def test_gameover_keyboard_restart_and_escape(self):
        g = self.game
        g.session._win()
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "side_select")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "game")
        self.assertIsNone(g.session.game_over)
        g.session._lose("Командующий погиб: тест.", "Причина.")
        g.running = True
        g.handle_event(key_event(pygame.K_ESCAPE))
        self.assertFalse(g.running)

    def test_trial_card_state_renders_only_when_king_outside(self):
        g = self.game
        s = g.session
        # Соберём минимальную партию: Король снаружи, счётчик 3/5.
        s.board.pieces.clear()
        s.wanderers.clear()
        s.commander = Piece("K", "w")
        s.board.reveal = 2
        s.board.place(9, 4, s.commander)
        s.trial_survived = 3
        self.assertTrue(s.king_outside)
        g.selected = (9, 4)
        g.render()
        # Возврат в коробку сбрасывает счётчик и убирает карточку испытания.
        s.board.move_piece((9, 4), (7, 4))
        s.trial_survived = 0
        self.assertFalse(s.king_outside)
        g.render()

    # ── Спрайты фигур ───────────────────────────────────────────────────────
    def test_piece_art_uses_all_twelve_wikipedia_icons(self):
        art = self.game.piece_art
        for color in "wb":
            for kind in "KQRBNP":
                path = game_main.PIECE_ART_DIR / f"{color}{kind}.png"
                self.assertTrue(path.is_file(), path)
                source = pygame.image.load(str(path)).convert_alpha()
                self.assertEqual(source.get_size(), (80, 80))
                scaled = art.surface(kind, color, 50)
                self.assertEqual(scaled.get_size(), (50, 50))
                self.assertGreater(scaled.get_bounding_rect(min_alpha=1).height, 30)
        self.assertNotEqual(
            pygame.image.tobytes(art.surface("K", "w", 80), "RGBA"),
            pygame.image.tobytes(art.surface("K", "b", 80), "RGBA"),
        )

    def test_wanderer_sprites_are_recolored_white_pieces(self):
        art = self.game.piece_art
        expected_tint = (*WANDERER_TINT, 255)
        for kind in "KQRBNP":
            original = pygame.image.tobytes(art.surface(kind, "w", 80), "RGBA")
            recolored = pygame.image.tobytes(
                art.surface(kind, "w", 80, wanderer=True), "RGBA",
            )
            # Перекраска не меняет силуэт и сглаживание — только цвет заливки.
            self.assertEqual(original[3::4], recolored[3::4], kind)
            source_pixels = [tuple(original[i:i + 4]) for i in range(0, len(original), 4)]
            result_pixels = [tuple(recolored[i:i + 4]) for i in range(0, len(recolored), 4)]
            white_pixels = sum(pixel == (255, 255, 255, 255) for pixel in source_pixels)
            self.assertGreater(white_pixels, 100, kind)
            self.assertEqual(
                white_pixels,
                sum(pixel == expected_tint for pixel in result_pixels),
                kind,
            )
            self.assertFalse(
                any(pixel[3] > 0 and pixel[:3] == (255, 255, 255) for pixel in result_pixels),
                kind,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
