"""Headless-тесты нового старта: выбор стороны, движок и автосохранение."""
from __future__ import annotations

import os
import shutil
import sys
import time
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
from engine import EngineUnavailable, fallback_ai_move  # noqa: E402
from settings import DARK_SQUARE, LIGHT_SQUARE, TITLE  # noqa: E402


class FakeKeys:
    def __init__(self, pressed=()):
        self.pressed = set(pressed)

    def __getitem__(self, key):
        return key in self.pressed


def key_event(key, unicode=""):
    return pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode, mod=0)


def click_cell(game, cell):
    x, y = game._cell_center(cell)
    game.handle_event(
        pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, button=1, pos=(int(round(x)), int(round(y)))
        )
    )


def advance_ai(game, timeout=2.0):
    """Прокрутить кадры, пока фоновый ход Fairy Stockfish не завершится."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        worker = getattr(game, "_ai_worker", None)
        game._advance(0.05)
        if worker is not None and worker.is_alive():
            worker.join(timeout=0.005)
        if not game.session.is_ai_turn or game.session.game_over is not None:
            return
        time.sleep(0.002)
    raise AssertionError("Fairy Stockfish не завершила ход за отведённое время")


class QueueEngine:
    """Управляемый двойник Fairy Stockfish для быстрых headless-тестов."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail = False
        self.scripted: list[tuple[tuple[int, int], tuple[int, int]]] = []
        self.closed = False

    def choose_move(self, session):
        self.calls += 1
        if self.fail:
            raise EngineUnavailable("тестовый движок недоступен")
        if self.scripted:
            return self.scripted.pop(0)
        return fallback_ai_move(session)

    def close(self):
        self.closed = True


class DuelUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_path = ROOT / "tests" / f".tmp-duel-ui-{uuid.uuid4().hex}"
        cls.tmp_path.mkdir()
        cls.pref_path = cls.tmp_path / "preferences.json"
        cls.save_path = cls.tmp_path / "savegame.json"
        cls.engine = QueueEngine()
        cls.game = game_main.Game(
            seed=2,
            preferences_path=cls.pref_path,
            save_path=cls.save_path,
            engine=cls.engine,
        )

    @classmethod
    def tearDownClass(cls):
        cls.engine.closed = True
        pygame.quit()
        shutil.rmtree(cls.tmp_path, ignore_errors=True)

    def setUp(self):
        g = self.game
        g.running = True
        g.seed = 2
        g.engine = self.engine = QueueEngine()
        g.save_store.delete()
        if self.pref_path.exists():
            self.pref_path.unlink()
        g.new_game()
        g.show_menu()
        try:
            pygame.mouse.set_pos((900, 300))
        except pygame.error:
            pass
        pygame.event.clear()

    def start_from_menu(self, color: str = "w") -> None:
        g = self.game
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "side_select")
        self.assertEqual(g.side_select.focus_key, "w")
        if color == "b":
            g.handle_event(key_event(pygame.K_RIGHT))
            self.assertEqual(g.side_select.focus_key, "b")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "game")

    # ── Вход и выбор стороны ────────────────────────────────────────────────
    def test_start_opens_side_select_and_back_returns_to_menu(self):
        g = self.game
        self.assertEqual(g.scene, "menu")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "side_select")
        self.assertEqual(g.side_select.focus_key, "w")
        self.assertIsNone(g.side_select.save_summary)
        self.assertEqual(self.engine.calls, 0)
        g.render()   # карточка выбора стороны рисуется без исключений
        g.handle_event(key_event(pygame.K_ESCAPE))
        self.assertEqual(g.scene, "menu")
        self.assertEqual(self.engine.calls, 0)
        self.assertFalse(self.save_path.exists())

    def test_start_mouse_opens_side_select_and_mouse_chooses_black(self):
        g = self.game
        start = g.menu._buttons_by_key["start"].rect.center
        g.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        g.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=start))
        self.assertEqual(g.scene, "side_select")
        black = g.side_select.side_rects["b"].center
        g.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=black))
        g.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=black))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.player_color, "b")
        self.assertEqual(g.session.opponent, "stockfish")
        self.assertTrue(g.session.is_ai_turn)
        self.assertTrue(g.flipped)
        self.assertTrue(self.save_path.exists())
        g.render()

    def test_keyboard_navigation_skips_resume_for_new_game_after_finish(self):
        g = self.game
        self.start_from_menu("w")
        g.session._win()
        g._advance(0.016)
        self.assertTrue(self.save_path.exists())
        self.assertEqual(g.save_store.load().game_over, "victory")
        g.handle_event(key_event(pygame.K_r, "r"))
        self.assertEqual(g.scene, "side_select")
        self.assertIsNotNone(g.side_select.save_summary)
        self.assertEqual(g.side_select.focus_key, "w")

    # ── Дуэль, движок и сохранение ──────────────────────────────────────────
    def test_white_duel_click_move_triggers_engine_and_autosaves(self):
        g = self.game
        self.start_from_menu("w")
        self.assertEqual(g.session.turn, "w")
        self.assertTrue(g._persist_current)
        saved = g.save_store.load()
        self.assertEqual(saved.moves, 0)
        self.assertEqual(saved.plies, 0)
        self.assertEqual(saved.player_color, "w")
        click_cell(g, (4, 1))
        self.assertEqual(g.selected, (4, 1))
        click_cell(g, (4, 3))   # e2-e4
        self.assertEqual(g.session.plies, 1)
        self.assertEqual(g.session.moves, 0)
        self.assertEqual(g.session.completed_moves, 0)   # 1-й ход ещё не завершён
        self.assertEqual(g.session.turn, "b")
        self.assertTrue(g.session.is_ai_turn)
        self.assertIsNone(g.selected)
        self.assertEqual(g.save_store.load().plies, 1)
        self.assertEqual(g.save_store.load().moves, 0)
        advance_ai(g)
        self.assertEqual(self.engine.calls, 1)
        self.assertEqual(g.session.plies, 2)
        self.assertEqual(g.session.moves, 1)
        self.assertEqual(g.session.completed_moves, 1)   # белые + чёрные = 1 ход
        self.assertEqual(g.session.turn, "w")
        self.assertIsNotNone(g.session.board.get((4, 3)))   # белая пешка осталась на e4
        loaded = g.save_store.load()
        self.assertEqual(loaded.plies, 2)
        self.assertEqual(loaded.moves, 1)
        self.assertEqual(loaded.completed_moves, 1)
        self.assertEqual(loaded.turn, "w")
        self.assertEqual(loaded.to_dict(), g.session.to_dict())
        self.assertEqual(g.save_store.summary()["moves"], 1)
        self.assertEqual(g.save_store.summary()["plies"], 2)
        g.render()

    def test_fairy_stockfish_thinks_before_moving(self):
        g = self.game
        self.start_from_menu("w")
        click_cell(g, (4, 1))
        click_cell(g, (4, 3))   # e2-e4
        self.assertTrue(g.session.is_ai_turn)
        self.assertEqual(g.session.plies, 1)
        self.assertEqual(self.engine.calls, 0)
        self.assertGreaterEqual(g.ai_think_delay, 0.5)

        g._advance(0.2)   # расчёт уже в фоне, но пауза на раздумье ещё идёт
        self.assertEqual(g.session.plies, 1)
        self.assertEqual(g.session.turn, "b")
        self.assertIsNotNone(g._ai_active_token)
        self.assertLess(g._ai_think_elapsed, g.ai_think_delay)
        g._advance(0.3)
        self.assertEqual(g.session.plies, 1)   # ход всё ещё не мгновенный
        self.assertEqual(g.session.turn, "b")
        g.render()                             # «думающая» плашка рисуется без сбоев

        g.paused = True                        # пауза останавливает и отсчёт раздумья
        g._advance(1.0)
        self.assertEqual(g.session.plies, 1)
        g.paused = False
        advance_ai(g)
        self.assertEqual(g.session.plies, 2)
        self.assertEqual(g.session.moves, 1)
        self.assertEqual(g.session.turn, "w")
        self.assertIsNone(g._ai_active_token)

    def test_black_duel_engine_moves_first_then_player_replies(self):
        g = self.game
        self.start_from_menu("b")
        self.assertEqual(g.session.player_color, "b")
        self.assertEqual(g.session.turn, "w")
        self.assertEqual(g.session.moves, 0)
        self.assertEqual(g.session.plies, 0)
        self.assertTrue(g.flipped)
        advance_ai(g)
        self.assertEqual(self.engine.calls, 1)
        self.assertEqual(g.session.plies, 1)
        self.assertEqual(g.session.moves, 0)
        self.assertEqual(g.session.completed_moves, 0)   # ход белых от движка — половина хода
        self.assertEqual(g.session.turn, "b")
        self.assertTrue(g.save_store.exists())
        g.render()
        # Игрок-чёрные может ходить своей пешкой; после хода снова очередь движка.
        click_cell(g, (4, 6))
        self.assertEqual(g.selected, (4, 6))
        click_cell(g, (4, 4))
        self.assertEqual(g.session.plies, 2)
        self.assertEqual(g.session.moves, 1)
        self.assertEqual(g.session.completed_moves, 1)   # ответ чёрных завершил ход
        self.assertEqual(g.session.turn, "w")
        self.assertEqual(g.save_store.load().plies, 2)
        self.assertEqual(g.save_store.load().moves, 1)
        self.assertEqual(g.save_store.summary()["moves"], 1)
        self.assertEqual(g.save_store.summary()["plies"], 2)

    def test_black_perspective_rotates_geometry_and_keeps_clicks_accurate(self):
        g = self.game
        self.start_from_menu("b")
        self.assertTrue(g.flipped)
        # Для чёрных белые фигуры сверху, чёрные — снизу; h8 слева внизу.
        white_king = g._cell_center((4, 0))
        black_king = g._cell_center((4, 7))
        self.assertEqual(white_king, (365.0, 225.0))
        self.assertEqual(black_king, (365.0, 575.0))
        self.assertLess(white_king[1], black_king[1])
        self.assertGreater(g._cell_center((0, 0))[0], g._cell_center((7, 0))[0])
        self.assertLess(g._cell_center((7, 7))[0], g._cell_center((0, 7))[0])
        for cell in ((0, 0), (7, 7), (4, 0), (4, 7), (2, 5), (6, 1)):
            self.assertEqual(g.screen_to_cell(g._cell_center(cell)), cell)
            rect = g._cell_rect(cell)
            self.assertTrue(rect.collidepoint(g._cell_center(cell)))
        # Зум к курсору сохраняет клетку под курсором и на перевёрнутой доске.
        anchor = (247, 267)   # не на границе клеток, чтобы floor не зависел от округления
        before = g.screen_to_cell(anchor)
        g._zoom_at(anchor[0], anchor[1], 1.5)
        self.assertEqual(g.screen_to_cell(anchor), before)
        # Камера тоже двигается относительно экрана: вправо/вверх — как видит игрок.
        g.cam_x = g.cam_y = 4.0
        with patch.object(pygame.key, "get_pressed", return_value=FakeKeys({pygame.K_d})):
            g._update_camera(0.1)
        self.assertLess(g.cam_x, 4.0)
        self.assertEqual(g.cam_y, 4.0)
        g.cam_x = g.cam_y = 4.0
        with patch.object(pygame.key, "get_pressed", return_value=FakeKeys({pygame.K_w})):
            g._update_camera(0.1)
        self.assertEqual(g.cam_x, 4.0)
        self.assertLess(g.cam_y, 4.0)
        g.render()   # чёрная перспектива рисует подписи и фигуры без исключений

    def test_loaded_black_game_remains_flipped(self):
        g = self.game
        self.start_from_menu("b")
        advance_ai(g)   # белый ход Fairy Stockfish
        click_cell(g, (4, 6))
        click_cell(g, (4, 4))   # чёрные отвечают e7-e5
        self.assertEqual(g.session.completed_moves, 1)
        expected = g.session.to_dict()
        g.show_menu()
        g.show_side_select()
        self.assertEqual(g.side_select.focus_key, "resume")
        self.assertEqual(g.side_select.save_summary["moves"], 1)
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.to_dict(), expected)
        self.assertTrue(g.flipped)
        self.assertEqual(g.session.completed_moves, 1)
        self.assertLess(g._cell_center((4, 0))[1], g._cell_center((4, 7))[1])
        g.render()

    def test_standard_square_colors_keep_bishops_on_correct_color_for_both_sides(self):
        # a1 — тёмная; значит c1 (тёмнопольный слон белых) тёмная, f1 — светлая.
        self.assertEqual(game_main.board_square_color(0, 0), DARK_SQUARE)
        self.assertEqual(game_main.board_square_color(2, 0), DARK_SQUARE)
        self.assertEqual(game_main.board_square_color(5, 0), LIGHT_SQUARE)
        self.assertEqual(game_main.board_square_color(3, 0), LIGHT_SQUARE)

        g = self.game
        for side in ("w", "b"):
            g.new_game(player_color=side, opponent="stockfish")
            g.render()
            # d4 (3,3) — тёмная, e4 (4,3) — светлая; в начале обе пусты.
            for cell, expected in (((3, 3), DARK_SQUARE), ((4, 3), LIGHT_SQUARE)):
                cx, cy = g._cell_center(cell)
                pixel = g.screen.get_at((int(round(cx)), int(round(cy))))[:3]
                self.assertEqual(pixel, expected, (side, cell))
            # Поворот на 180° сохраняет чётность (x+y): цвет клетки не меняется.
            for x, y in ((0, 0), (2, 0), (5, 0), (3, 3), (4, 3)):
                self.assertEqual(
                    game_main.board_square_color(x, y),
                    game_main.board_square_color(7 - x, 7 - y),
                )

    def test_continue_restores_saved_game_from_side_select(self):
        g = self.game
        self.start_from_menu("w")
        click_cell(g, (4, 1))
        click_cell(g, (4, 3))
        advance_ai(g)   # Fairy Stockfish отвечает
        expected = g.session.to_dict()
        self.assertEqual(g.session.plies, 2)
        self.assertEqual(g.session.moves, 1)

        # Новая игровая сессия с тем же путём сохранения.
        reloaded_engine = QueueEngine()
        reloaded = game_main.Game(
            seed=99,
            preferences_path=self.pref_path,
            save_path=self.save_path,
            engine=reloaded_engine,
        )
        self.assertEqual(reloaded.scene, "menu")
        reloaded.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(reloaded.scene, "side_select")
        self.assertIsNotNone(reloaded.side_select.save_summary)
        self.assertEqual(reloaded.side_select.focus_key, "resume")
        reloaded.render()
        reloaded.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(reloaded.scene, "game")
        self.assertEqual(reloaded.session.to_dict(), expected)
        self.assertTrue(reloaded._persist_current)
        self.assertEqual(reloaded_engine.calls, 0)
        reloaded.render()
        reloaded_engine.closed = True

    def test_defeat_deletes_save_and_side_select_has_no_resume(self):
        g = self.game
        self.start_from_menu("w")
        self.assertTrue(self.save_path.exists())
        g.session._lose("Командующий погиб: тест.", "Тестовая причина.")
        g._advance(0.016)
        self.assertFalse(g._persist_current)
        self.assertFalse(self.save_path.exists())
        g.render()
        g.show_side_select()
        self.assertIsNone(g.side_select.save_summary)
        self.assertEqual(g.side_select.focus_key, "w")
        g.render()

    def test_victory_is_saved_and_resume_restores_victory_screen(self):
        g = self.game
        self.start_from_menu("w")
        g.session._win()
        g._advance(0.016)
        self.assertTrue(self.save_path.exists())
        loaded = g.save_store.load()
        self.assertEqual(loaded.game_over, "victory")
        g.show_side_select()
        self.assertEqual(g.side_select.focus_key, "resume")
        self.assertEqual(g.side_select.save_summary["game_over"], "victory")
        g.handle_event(key_event(pygame.K_RETURN, "\r"))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.game_over, "victory")
        self.assertEqual(g.session.outcome_kind, "trial")
        g.render()

    def test_engine_failure_falls_back_to_legal_move_and_warns_player(self):
        g = self.game
        self.start_from_menu("w")
        self.engine.fail = True
        click_cell(g, (4, 1))
        click_cell(g, (4, 3))
        advance_ai(g)
        self.assertEqual(g.session.plies, 2)
        self.assertEqual(g.session.moves, 1)
        self.assertEqual(g.session.turn, "w")
        self.assertIsNotNone(g.toast)
        self.assertIn("Fairy Stockfish недоступна", g.toast["text"])
        self.assertEqual(self.engine.calls, 1)
        g.render()
        g._advance(0.016)
        self.assertEqual(self.engine.calls, 1)   # предупреждение и движок не дёргаются зря

    def test_hotkey_k_is_rejected_under_check(self):
        g = self.game
        self.start_from_menu("w")
        session = g.session
        session.wanderers.clear()
        session.board.pieces.clear()
        king = Piece("K", "w")
        session.board.place(4, 0, king)
        session.board.place(3, 0, Piece("Q", "w"))
        session.board.place(4, 7, Piece("R", "b"))
        session.board.place(7, 7, Piece("K", "b"))
        session.commander = king
        session.turn = "w"
        session.board.reveal = 2
        self.assertTrue(session.player_in_check())
        g.handle_event(key_event(pygame.K_k, "k"))
        self.assertFalse(session.king_retired)
        self.assertIs(session.commander, king)
        self.assertIsNotNone(session.board.get((4, 0)))
        self.assertIn("под шахом", g.toast["text"])
        g.render()

    # ── Заголовок ───────────────────────────────────────────────────────────
    def test_window_title_is_just_chss_and_old_subtitle_is_gone(self):
        self.assertEqual(pygame.display.get_caption()[0], TITLE)
        self.assertEqual(TITLE, "ch∞ss")
        self.assertNotIn("за пределами доски", pygame.display.get_caption()[0].lower())
        import settings
        self.assertFalse(hasattr(settings, "SUBTITLE"))
        g = self.game
        self.start_from_menu("w")
        g.render()


if __name__ == "__main__":
    unittest.main(verbosity=2)
