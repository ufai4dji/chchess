"""Логические тесты ch∞ss: доска, ходы, Командующий, хаос и таймер.

Запуск из корня проекта:
    python -m unittest tests.test_logic -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from board import Board, Piece, in_box, in_world  # noqa: E402
from chaos import (  # noqa: E402
    CHECK_INTERVAL,
    FAR_SURVIVAL,
    KING_KILL_CHANCE,
    KING_TRIAL_TARGET,
    SNIPER_KILL_CHANCE,
    SPAWN_COUNTS,
    VOID_SURVIVAL,
    WANDERER_VISION,
    Session,
    Wanderer,
    attacker_for,
    sniper_aligned,
)
from pieces import (  # noqa: E402
    click_destinations,
    far_destinations,
    parse_coordinates,
    raw_destinations,
    transfer_command,
)


class ScriptedRandom:
    """Мини-заглушка random.Random: выдаёт заранее заданные числа."""

    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    def random(self):
        self.calls += 1
        if not self.values:
            raise AssertionError("ScriptedRandom исчерпан")
        return self.values.pop(0)

    def choice(self, seq):
        return seq[0]


def empty_session(seed=0):
    """Сессия без фигур и бродяг — чистый холст для точных проверок."""
    s = Session(seed=seed)
    s.board.pieces.clear()
    s.wanderers.clear()
    s.commander = None
    s.king_retired = False
    s.trial_survived = 0
    s.events.clear()
    s.board.reveal = 0
    s.elapsed = 0.0
    s.tick_elapsed = 0.0
    return s


class BoardTests(unittest.TestCase):
    def test_classic_setup(self):
        b = Board.classic_setup()
        self.assertEqual(len(b.pieces), 32)
        self.assertEqual("".join(b.at(x, 0).kind for x in range(8)), "RNBQKBNR")
        self.assertEqual("".join(b.at(x, 7).kind for x in range(8)), "RNBQKBNR")
        for x in range(8):
            self.assertEqual((b.at(x, 1).kind, b.at(x, 1).color), ("P", "w"))
            self.assertEqual((b.at(x, 6).kind, b.at(x, 6).color), ("P", "b"))
        self.assertEqual((b.pieces[(4, 0)].kind, b.pieces[(4, 0)].color), ("K", "w"))
        self.assertTrue(all(p.color == "w" for pos, p in b.pieces.items() if pos[1] <= 1))
        self.assertTrue(all(p.color == "b" for pos, p in b.pieces.items() if pos[1] >= 6))

    def test_initial_visibility_and_expansion(self):
        b = Board.classic_setup()
        self.assertEqual(b.reveal, 0)
        self.assertEqual(b.visible_bounds, (0, 0, 7, 7))
        self.assertTrue(b.is_visible(0, 0) and b.is_visible(7, 7))
        self.assertFalse(b.is_visible(-1, 0) or b.is_visible(8, 8))
        b.on_move_completed()
        self.assertEqual(b.visible_bounds, (-1, -1, 8, 8))
        self.assertEqual(b.reveal, 1)
        b.expand_reveal()
        self.assertEqual(b.visible_bounds, (-2, -2, 9, 9))

    def test_visibility_clamps_to_world(self):
        b = Board.classic_setup()
        b.reveal = 10000
        self.assertEqual(b.visible_bounds, (-150, -150, 150, 150))
        # Мир не бесконечный.
        self.assertFalse(in_world(-151, 0) or in_world(0, 151) or in_world(151, -1))
        self.assertTrue(in_world(-150, 150) and in_world(150, -150))
        self.assertFalse(in_box(-1, 0) or in_box(8, 7))


class MovementTests(unittest.TestCase):
    def test_opening_moves_and_own_blockers(self):
        b = Board.classic_setup()
        self.assertEqual(click_destinations(b, (1, 0)), {(0, 2), (2, 2)})
        self.assertEqual(click_destinations(b, (4, 1)), {(4, 2), (4, 3)})
        self.assertEqual(click_destinations(b, (3, 0)), set())       # ферзь заперт
        self.assertEqual(click_destinations(b, (4, 0)), set())       # король заперт
        # Сырые ходы коня включают и клетки за коробкой — их отсекает туман.
        raw_knight = raw_destinations(b, (1, 0))
        self.assertTrue({(0, 2), (2, 2), (-1, -1), (2, -2)}.issubset(raw_knight))

    def test_slider_path_capture_and_blocking(self):
        b = Board()
        rook = Piece("R", "w")
        b.place(0, 0, rook)
        b.place(0, 3, Piece("P", "b"))
        b.place(0, 6, Piece("P", "w"))
        targets = raw_destinations(b, (0, 0))
        self.assertIn((0, 3), targets)       # взять чёрную пешку можно
        self.assertNotIn((0, 4), targets)    # за ней путь закрыт
        self.assertIn((3, 0), targets)
        self.assertIn((-1, 0), targets)      # мир простирается далеко за коробку
        self.assertNotIn((-151, 0), targets)  # а вот за границей мира ходов нет
        self.assertNotIn((0, 6), targets)

    def test_bishop_and_queen_directions(self):
        b = Board()
        b.place(4, 4, Piece("B", "w"))
        b.place(6, 6, Piece("P", "b"))
        b.place(2, 6, Piece("P", "b"))
        targets = raw_destinations(b, (4, 4))
        self.assertIn((6, 6), targets)
        self.assertNotIn((7, 7), targets)
        self.assertIn((2, 6), targets)
        b2 = Board()
        b2.place(4, 4, Piece("Q", "w"))
        q = raw_destinations(b2, (4, 4))
        self.assertTrue({(4, 5), (5, 4), (5, 5), (0, 4), (4, 0)}.issubset(q))

    def test_click_moves_need_visibility_but_far_moves_do_not(self):
        b = Board.classic_setup()
        self.assertEqual(click_destinations(b, (0, 0)), set())
        far = far_destinations(b, (0, 0))
        self.assertIn((-150, 0), far)
        self.assertIn((0, -150), far)
        self.assertNotIn((1, 0), far)       # свой конь
        self.assertNotIn((-151, 0), far)     # мира нет
        b.on_move_completed()
        self.assertIn((-1, 0), click_destinations(b, (0, 0)))
        self.assertIn((0, -1), click_destinations(b, (0, 0)))
        self.assertEqual(far_destinations(b, (1, 0)), set())   # конь не умеет дальний ход
        self.assertEqual(far_destinations(b, (4, 1)), set())   # пешка тоже

    def test_knight_jumps_and_wanderer_blocks_only_landing(self):
        b = Board()
        b.place(5, 5, Piece("N", "w"))
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            b.place(5 + dx, 5 + dy, Piece("P", "w"))
        wanderers = {(6, 7)}
        targets = raw_destinations(b, (5, 5), wanderers)
        self.assertEqual(
            targets,
            {(7, 6), (7, 4), (6, 3), (4, 3), (3, 4), (3, 6), (4, 7)},
        )
        self.assertNotIn((6, 7), targets)

    def test_pawn_moves_captures_and_no_forward_capture(self):
        b = Board()
        b.place(4, 1, Piece("P", "w"))
        b.place(5, 2, Piece("P", "b"))
        b.place(3, 2, Piece("P", "w"))
        targets = raw_destinations(b, (4, 1))
        self.assertEqual(targets, {(4, 2), (4, 3), (5, 2)})

        b2 = Board()
        b2.place(4, 3, Piece("P", "w"))
        b2.place(4, 4, Piece("P", "b"))
        self.assertNotIn((4, 4), raw_destinations(b2, (4, 3)))

        b3 = Board()
        b3.place(4, 6, Piece("P", "b"))
        self.assertEqual(raw_destinations(b3, (4, 6)), {(4, 5), (4, 4)})

    def test_pawn_promotion_only_inside_box(self):
        s = empty_session()
        pawn = Piece("P", "w")
        s.board.place(0, 6, pawn)
        self.assertTrue(s.move((0, 6), (0, 7)))
        self.assertEqual(s.board.get((0, 7)).kind, "Q")
        self.assertEqual((s.board.reveal, s.plies), (1, 1))

        s2 = empty_session()
        pawn = Piece("P", "b")
        s2.board.place(5, 1, pawn)
        self.assertTrue(s2.move((5, 1), (5, 0)))
        self.assertEqual(s2.board.get((5, 0)).kind, "Q")

    def test_protected_commander_cannot_be_captured(self):
        b = Board()
        black_rook = Piece("R", "b")
        white_king = Piece("K", "w")
        b.place(0, 0, black_rook)
        b.place(0, 4, white_king)
        with_guard = raw_destinations(b, (0, 0), protected=white_king)
        self.assertNotIn((0, 4), with_guard)
        self.assertIn((0, 3), with_guard)
        without_guard = raw_destinations(b, (0, 0))
        self.assertIn((0, 4), without_guard)
        self.assertNotIn((0, 5), without_guard)  # король всё равно блокирует линию

    def test_wanderer_blocks_slider_path_and_is_not_capturable(self):
        b = Board()
        b.place(0, 0, Piece("R", "w"))
        targets = raw_destinations(b, (0, 0), {(0, 2)})
        self.assertIn((0, 1), targets)
        self.assertNotIn((0, 2), targets)
        self.assertNotIn((0, 3), targets)

    def test_coordinate_parser(self):
        self.assertEqual(parse_coordinates("12, -4"), (12, -4))
        self.assertEqual(parse_coordinates(" -3 8 "), (-3, 8))
        self.assertEqual(parse_coordinates("(0; 7)"), (0, 7))
        self.assertEqual(parse_coordinates("−5, 26"), (-5, 26))
        self.assertEqual(parse_coordinates("+5 -6"), (5, -6))
        for bad in ("", "12", "12,", "a, b", "1, 2, 3", "1.5, 2", None):
            self.assertIsNone(parse_coordinates(bad))


class CommanderTests(unittest.TestCase):
    def test_initial_commander_and_transfer(self):
        s = Session(seed=0)
        king_pos, king = s.board.find("w", "K")
        queen_pos, queen = s.board.find("w", "Q")
        self.assertEqual((king_pos, queen_pos), ((4, 0), (3, 0)))
        self.assertIs(s.commander, king)
        self.assertEqual(s.commander_pos(), (4, 0))
        self.assertFalse(s.king_retired)
        self.assertFalse(s.king_outside)

        self.assertTrue(s.transfer_power())
        self.assertTrue(s.king_retired)
        self.assertIs(s.commander, queen)
        self.assertEqual(s.commander_pos(), (3, 0))
        self.assertIsNone(s.board.find("w", "K"))
        self.assertIsNone(s.royal_king_pos())
        self.assertEqual(s.trial_survived, 0)
        self.assertIn("кругосветное", s.events[-1].text)
        # Власть передаётся только один раз.
        self.assertFalse(s.transfer_power())
        self.assertIs(s.commander, queen)

    def test_transfer_requires_living_white_queen(self):
        s = Session(seed=0)
        qpos, _ = s.board.find("w", "Q")
        s.board.remove(qpos)
        king = s.commander
        self.assertFalse(s.transfer_power())
        self.assertFalse(s.king_retired)
        self.assertIs(s.commander, king)
        self.assertIsNotNone(s.board.find("w", "K"))

    def test_transfer_function_does_not_mutate_on_refusal(self):
        b = Board.classic_setup()
        king = b.at(4, 0)
        qpos, _ = b.find("w", "Q")
        b.remove(qpos)
        before = dict(b.pieces)
        result = transfer_command(b, king, False)
        self.assertFalse(result.ok)
        self.assertEqual(b.pieces, before)

    def test_commander_death_is_immediate_defeat(self):
        s = empty_session()
        queen = Piece("Q", "w")
        s.commander = queen
        s.board.place(9, 5, queen)
        s.board.reveal = 2
        s.rng = ScriptedRandom([0.0])  # 0.0 < 0.40 — снайпер попадает
        s.sniper_check()
        self.assertEqual(s.game_over, "defeat")
        self.assertIsNone(s.board.get((9, 5)))
        self.assertIn("Командующий погиб", s.outcome_reason)

    def test_black_king_is_not_commander_and_has_no_trial(self):
        s = Session(seed=0)
        black_king_pos, black_king = s.board.find("b", "K")
        self.assertIsNot(s.commander, black_king)
        # Уберём всё, кроме чёрного короля снаружи, и дадим ему выживать.
        s.board.pieces.clear()
        s.wanderers.clear()
        s.commander = None
        s.board.place(9, 5, black_king)
        s.board.reveal = 2
        s.rng = ScriptedRandom([0.95] * 8)
        for _ in range(6):
            s.advance(CHECK_INTERVAL)
        self.assertIsNone(s.game_over)
        self.assertEqual(s.trial_survived, 0)
        self.assertIsNotNone(s.board.get((9, 5)))


class ChaosTests(unittest.TestCase):
    def test_rule_constants(self):
        self.assertAlmostEqual(VOID_SURVIVAL, 0.25)
        self.assertAlmostEqual(FAR_SURVIVAL, 0.10)
        self.assertAlmostEqual(SNIPER_KILL_CHANCE, 0.40)
        self.assertAlmostEqual(KING_KILL_CHANCE, 0.90)
        self.assertEqual(CHECK_INTERVAL, 5.0)
        self.assertEqual(KING_TRIAL_TARGET, 5)

    def test_vision_radii_values(self):
        self.assertEqual(WANDERER_VISION, {"P": 1, "N": 2, "B": 3, "R": 5, "Q": 8})

    def test_wanderers_never_attack_inside_box(self):
        b = Board.classic_setup()
        wanderers = {
            (-1, 0): Wanderer("Q", (-1, 0)),
            (-2, 0): Wanderer("R", (-2, 0)),
            (0, -1): Wanderer("P", (0, -1)),
            (3, 5): Wanderer("N", (3, 5)),
        }
        for target in ((0, 0), (4, 4), (7, 7), (0, 7)):
            self.assertIsNone(attacker_for(b, wanderers, target))

    def test_vision_radius_and_edge(self):
        # Конь-бродяга видит ровно на 2 клетки (квадрат Чебышёва), дальше — нет.
        w = Wanderer("N", (20, 20))
        wanderers = {(20, 20): w}
        self.assertIs(attacker_for(Board(), wanderers, (22, 22)), w)
        self.assertIsNone(attacker_for(Board(), wanderers, (23, 20)))
        self.assertIsNone(attacker_for(Board(), wanderers, (20, 23)))
        # Пешка — на 1 клетку, включая диагональ.
        w = Wanderer("P", (20, 20))
        self.assertIs(attacker_for(Board(), {(20, 20): w}, (21, 21)), w)
        self.assertIsNone(attacker_for(Board(), {(20, 20): w}, (22, 20)))
        # Слон-бродяга видит на 3, но по диагонали бьёт и дальше радиуса.
        w = Wanderer("B", (20, 20))
        self.assertIs(attacker_for(Board(), {(20, 20): w}, (23, 23)), w)   # зона
        self.assertIs(attacker_for(Board(), {(20, 20): w}, (26, 26)), w)   # линия слона
        self.assertIsNone(attacker_for(Board(), {(20, 20): w}, (26, 20)))  # вне зоны и не по линии
        # На линии блокировка работает.
        b = Board()
        b.place(24, 24, Piece("N", "w"))
        self.assertIsNone(attacker_for(b, {(20, 20): w}, (26, 26)))

    def test_sniper_line_attack_beyond_radius(self):
        w = Wanderer("R", (20, 10))
        wanders = {(20, 10): w}
        self.assertTrue(sniper_aligned("R", (20, 10), (5, 10)))
        self.assertTrue(sniper_aligned("B", (20, 10), (15, 15)))
        self.assertTrue(sniper_aligned("Q", (20, 10), (14, 10)))
        self.assertFalse(sniper_aligned("N", (20, 10), (5, 10)))
        self.assertIs(attacker_for(Board(), wanders, (5, 10)), w)  # далеко за радиусом 5

        b = Board()
        b.place(12, 10, Piece("P", "w"))   # препятствие на линии
        self.assertIsNone(attacker_for(b, wanders, (5, 10)))
        b.place(15, 10, Piece("P", "b"))   # второе препятствие
        b.remove((12, 10))
        self.assertIsNone(attacker_for(b, wanders, (5, 10)))  # теперь мешает пешка на 15
        b.remove((15, 10))
        self.assertIs(attacker_for(b, wanders, (5, 10)), w)
        self.assertIsNone(attacker_for(b, {(20, 10): Wanderer("N", (20, 10))}, (5, 10)))

        bishop = Wanderer("B", (20, 10))
        self.assertIs(attacker_for(Board(), {(20, 10): bishop}, (8, 22)), bishop)
        self.assertIsNone(attacker_for(Board(), {(20, 10): bishop}, (8, 21)))

    def test_exit_survival_probabilities(self):
        s = empty_session()
        s.board.reveal = 2  # видим -2..9
        cases = [
            (Piece("N", "w"), (7, 4), (9, 5), VOID_SURVIVAL),    # обычный выход в видимое
            (Piece("R", "w"), (7, 4), (9, 4), VOID_SURVIVAL),    # слайдер в видимое
            (Piece("B", "w"), (7, 4), (20, 17), FAR_SURVIVAL),   # дальний прыжок в туман
            (Piece("Q", "w"), (0, 4), (-1, 4), VOID_SURVIVAL),   # в видимое кольцо
            (Piece("P", "w"), (7, 4), (8, 4), VOID_SURVIVAL),    # пешка / любая обычная фигура
        ]
        for piece, origin, dest, expected in cases:
            self.assertEqual(s.exit_survival_chance(piece, origin, dest), expected, (piece, dest))
        self.assertEqual(s.exit_survival_chance(Piece("B", "w"), (20, 20), (25, 25)), FAR_SURVIVAL)
        self.assertEqual(s.exit_survival_chance(Piece("N", "w"), (20, 20), (21, 21)), None)
        # Король-Командующий не бросает общий кубик выхода.
        self.assertIsNone(s.exit_survival_chance(Piece("K", "w"), (7, 4), (8, 4)))
        # Чёрный король — не Командующий, для пустоты он обычная фигура.
        self.assertEqual(s.exit_survival_chance(Piece("K", "b"), (7, 4), (8, 4)), VOID_SURVIVAL)
        # Внутри коробки риска нет.
        self.assertIsNone(s.exit_survival_chance(Piece("R", "w"), (0, 0), (7, 0)))

    def test_void_kills_ordinary_piece_and_expands_visibility(self):
        s = empty_session()
        s.board.reveal = 2
        s.board.place(7, 3, Piece("N", "w"))
        s.rng = ScriptedRandom([0.99])  # >= 0.25 — не повезло
        moves_before = s.plies
        self.assertTrue(s.move((7, 3), (9, 4)))
        self.assertIsNone(s.board.get((9, 4)))
        self.assertEqual(s.plies, moves_before + 1)
        self.assertEqual(s.board.reveal, 3)
        self.assertIsNone(s.game_over)
        self.assertIn("пустоте", s.events[-1].text)

    def test_void_can_kill_queen_commander_but_not_king(self):
        s = empty_session()
        s.board.reveal = 2
        queen = Piece("Q", "w")
        s.board.place(7, 4, queen)
        s.commander = queen
        s.rng = ScriptedRandom([0.99])
        self.assertTrue(s.move((7, 4), (8, 4)))
        self.assertEqual(s.game_over, "defeat")
        self.assertIsNone(s.board.get((8, 4)))
        self.assertIn("Командующий погиб", s.outcome_reason)

        # А белый Король — особый: общего броска пустоты у него нет,
        # вместо этого сразу начинается испытание.
        s2 = empty_session()
        s2.board.reveal = 2
        king = Piece("K", "w")
        s2.board.place(7, 4, king)
        s2.commander = king
        s2.rng = ScriptedRandom([0.999])
        self.assertTrue(s2.move((7, 4), (8, 4)))
        self.assertIs(s2.board.get((8, 4)), king)
        self.assertIsNone(s2.game_over)
        self.assertTrue(s2.king_outside)
        self.assertEqual(s2.rng.calls, 0)
        self.assertEqual(s2.trial_survived, 0)

    def test_far_jump_uses_ten_percent_before_visibility_expands(self):
        s = empty_session()
        s.board.reveal = 0
        rook = Piece("R", "w")
        s.board.place(0, 0, rook)
        s.rng = ScriptedRandom([0.05])
        self.assertTrue(s.move((0, 0), (-1, 0), far=True))
        self.assertIs(s.board.get((-1, 0)), rook)
        self.assertEqual(s.board.reveal, 1)
        self.assertTrue(s.board.is_visible(-1, 0))  # уже после хода

        s2 = empty_session()
        s2.board.place(0, 0, Piece("R", "w"))
        s2.rng = ScriptedRandom([0.20])   # 20% >= 10% — гибель
        self.assertTrue(s2.move((0, 0), (-1, 0), far=True))
        self.assertIsNone(s2.board.get((-1, 0)))
        self.assertEqual(s2.board.reveal, 1)

    def test_click_cannot_jump_into_fog_and_knight_cannot_far(self):
        s = empty_session()
        s.board.place(0, 0, Piece("R", "w"))
        s.board.place(1, 0, Piece("N", "w"))
        s.rng = ScriptedRandom([])
        self.assertFalse(s.move((0, 0), (-1, 0), far=False))   # туман, rng не тронут
        self.assertFalse(s.move((1, 0), (2, 2), far=True))     # конь не дальнобойный
        self.assertTrue(s.move((1, 0), (2, 2)))                # кликом по видимой клетке — можно
        self.assertEqual(s.plies, 1)
        self.assertEqual(s.rng.calls, 0)

    def test_immediate_wanderer_attack_after_exit(self):
        s = empty_session()
        s.board.reveal = 2
        w = Wanderer("P", (9, 5))   # видит (9,4) по диагонали (радиус 1)
        s.wanderers[(9, 5)] = w
        s.board.place(7, 3, Piece("N", "w"))
        s.rng = ScriptedRandom([0.0])  # бросок пустоты — выжил
        # (7,3) → (9,4): выход из коробки, а клетка (9,4) — в зоне видимости бродяги.
        self.assertTrue(s.move((7, 3), (9, 4)))
        self.assertIsNone(s.board.get((9, 4)))
        self.assertIsNone(s.game_over)
        self.assertTrue(any("мгновенно замечает" in e.text for e in s.events))

    def test_immediate_attacker_can_kill_king(self):
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(7, 4, king)
        s.commander = king
        s.wanderers[(9, 4)] = Wanderer("P", (9, 4))
        self.assertTrue(s.move((7, 4), (8, 4)))
        self.assertEqual(s.game_over, "defeat")
        self.assertIsNone(s.board.get((8, 4)))
        self.assertIn("Командующий погиб", s.outcome_reason)

    def test_timer_boundaries(self):
        s = empty_session()
        s.board.reveal = 2
        s.board.place(9, 4, Piece("N", "w"))
        s.rng = ScriptedRandom([0.99])
        s.advance(4.999)
        self.assertEqual(s.checks, 0)
        self.assertEqual(s.rng.calls, 0)
        s.advance(0.001)
        self.assertEqual(s.checks, 1)
        self.assertEqual(s.rng.calls, 1)
        self.assertAlmostEqual(s.tick_elapsed, 0.0, places=9)
        self.assertAlmostEqual(s.elapsed, CHECK_INTERVAL, places=9)
        self.assertIsNotNone(s.board.get((9, 4)))  # 0.99 >= 0.40 — выжил

    def test_ordinary_sniper_chance_is_forty_percent(self):
        s = empty_session()
        s.board.reveal = 2
        s.board.place(9, 4, Piece("N", "w"))
        s.rng = ScriptedRandom([0.39])
        s.advance(5.0)
        self.assertIsNone(s.board.get((9, 4)))
        self.assertEqual(s.checks, 1)

        s2 = empty_session()
        s2.board.reveal = 2
        s2.board.place(9, 4, Piece("N", "w"))
        s2.rng = ScriptedRandom([0.40])  # ровно 40% — уже выжил
        s2.advance(5.0)
        self.assertIsNotNone(s2.board.get((9, 4)))

    def test_multiple_ordinary_pieces_roll_separately(self):
        s = empty_session()
        s.board.reveal = 2
        s.board.place(9, 4, Piece("N", "w"))
        s.board.place(9, 6, Piece("N", "w"))
        s.rng = ScriptedRandom([0.1, 0.9])  # первый погиб, второй выжил
        s.advance(5.0)
        self.assertIsNone(s.board.get((9, 4)))
        self.assertIsNotNone(s.board.get((9, 6)))
        self.assertEqual(s.rng.calls, 2)

    def test_king_trial_chance_is_exactly_ninety_percent(self):
        self.assertEqual(KING_KILL_CHANCE, 0.90)
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(9, 5, king)
        s.commander = king
        s.rng = ScriptedRandom([0.95])  # >= 0.90 — выжил (шанс выжить 10%)
        s.advance(5.0)
        self.assertIs(s.board.get((9, 5)), king)
        self.assertEqual(s.trial_survived, 1)
        self.assertEqual(s.rng.calls, 1)

        s2 = empty_session()
        s2.board.reveal = 2
        king2 = Piece("K", "w")
        s2.board.place(9, 5, king2)
        s2.commander = king2
        s2.rng = ScriptedRandom([0.0899])  # чуть меньше 0.10 — съеден
        s2.sniper_check()
        self.assertEqual(s2.game_over, "defeat")
        self.assertEqual(s2.rng.calls, 1)

    def test_king_trial_autowin_after_five_survivals(self):
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(9, 5, king)
        s.commander = king
        s.rng = ScriptedRandom([0.95] * 5)  # 0.95 >= 0.90 — все пять пережил
        for expected in range(1, 5):
            s.advance(5.0)
            self.assertEqual(s.trial_survived, expected)
            self.assertIsNone(s.game_over)
        s.advance(5.0)
        self.assertEqual(s.game_over, "victory")
        self.assertEqual(s.trial_survived, 5)
        self.assertIsNotNone(s.board.get((9, 5)))
        self.assertIn("АВТОПОБЕДА", s.events[-1].text)

    def test_king_trial_stops_at_death_mid_series(self):
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(9, 5, king)
        s.commander = king
        s.trial_survived = 2
        s.rng = ScriptedRandom([0.05])  # 90% смерти
        s.sniper_check()
        self.assertEqual(s.game_over, "defeat")
        self.assertIsNone(s.board.get((9, 5)))
        self.assertEqual(s.trial_survived, 2)
        self.assertFalse(in_box(9, 5))

    def test_king_shot_does_not_also_roll_forty_percent(self):
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(9, 5, king)
        s.commander = king
        s.rng = ScriptedRandom([0.95])  # хватит только на королевский бросок
        s.sniper_check()
        self.assertEqual(s.rng.calls, 1)
        self.assertEqual(s.trial_survived, 1)

    def test_trial_counter_resets_only_when_king_returns_to_box(self):
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(9, 4, king)
        s.commander = king
        s.trial_survived = 3
        moves_before = s.plies
        self.assertTrue(s.move((9, 4), (9, 5)))   # снаружи → снаружи: счётчик жив
        self.assertEqual(s.trial_survived, 3)
        self.assertTrue(s.move((9, 5), (8, 5)))   # всё ещё снаружи
        self.assertEqual(s.trial_survived, 3)
        self.assertTrue(s.move((8, 5), (7, 4)))   # вернулся в коробку
        self.assertEqual(s.trial_survived, 0)
        self.assertIs(s.board.get((7, 4)), king)
        self.assertFalse(s.king_outside)
        self.assertEqual(s.plies, moves_before + 3)

    def test_king_leaving_box_starts_trial_at_zero(self):
        s = empty_session()
        s.board.reveal = 2
        king = Piece("K", "w")
        s.board.place(7, 4, king)
        s.commander = king
        s.trial_survived = 4  # например, старый счётчик; выход должен начать заново
        self.assertTrue(s.move((7, 4), (8, 4)))
        self.assertEqual(s.trial_survived, 0)
        self.assertTrue(s.king_outside)
        self.assertTrue(any("Начато испытание" in e.text for e in s.events))

    def test_queen_commander_has_no_trial_or_autowin(self):
        s = empty_session()
        s.board.reveal = 2
        queen = Piece("Q", "w")
        s.board.place(9, 5, queen)
        s.commander = queen
        s.rng = ScriptedRandom([0.95] * 30)
        for _ in range(7):
            s.advance(5.0)
        self.assertIsNone(s.game_over)
        self.assertEqual(s.trial_survived, 0)
        self.assertIs(s.board.get((9, 5)), queen)

    def test_queen_commander_dies_from_ordinary_forty_percent(self):
        s = empty_session()
        s.board.reveal = 2
        queen = Piece("Q", "w")
        s.board.place(9, 5, queen)
        s.commander = queen
        s.rng = ScriptedRandom([0.20])
        s.sniper_check()
        self.assertEqual(s.game_over, "defeat")
        self.assertIsNone(s.board.get((9, 5)))

    def test_transfer_cancels_trial_and_removes_king(self):
        s = Session(seed=0)
        s.board.reveal = 3
        s.trial_survived = 2
        self.assertTrue(s.transfer_power())
        self.assertEqual(s.trial_survived, 0)
        self.assertIsNone(s.royal_king_pos())
        self.assertFalse(s.king_outside)

    def test_sniper_check_does_nothing_when_nobody_outside(self):
        s = empty_session()
        s.board.place(4, 4, Piece("Q", "w"))
        s.rng = ScriptedRandom([])
        s.advance(5.0)
        self.assertEqual(s.checks, 1)
        self.assertEqual(s.rng.calls, 0)
        self.assertIsNone(s.game_over)

    def test_advance_can_process_multiple_ticks(self):
        s = empty_session()
        s.board.reveal = 2
        s.board.place(9, 4, Piece("N", "w"))
        s.rng = ScriptedRandom([0.95, 0.95, 0.95])
        s.advance(15.0)
        self.assertEqual(s.checks, 3)
        self.assertEqual(s.rng.calls, 3)
        self.assertIsNotNone(s.board.get((9, 4)))

    def test_spawn_properties_for_many_seeds(self):
        total = sum(SPAWN_COUNTS.values())
        for seed in range(25):
            s = Session(seed=seed)
            self.assertEqual(len(s.wanderers), total)
            self.assertEqual(len(s.board.pieces), 32)
            kinds = [w.kind for w in s.wanderers.values()]
            for kind, count in SPAWN_COUNTS.items():
                self.assertEqual(kinds.count(kind), count, (seed, kind))
            for pos, w in s.wanderers.items():
                self.assertEqual(pos, w.pos)
                self.assertFalse(in_box(*pos), (seed, pos))
                self.assertTrue(in_world(*pos))
                # Зона зрения бродяги не должна накрывать первое кольцо вокруг коробки.
                x0, y0, x1, y1 = -1, -1, 8, 8
                for x in range(x0, x1 + 1):
                    for y in range(y0, y1 + 1):
                        if in_box(x, y):
                            continue
                        self.assertGreater(
                            max(abs(x - pos[0]), abs(y - pos[1])), w.radius, (seed, kind, pos, (x, y))
                        )

    def test_initial_spawn_includes_every_sniper_kind(self):
        s = Session(seed=0)
        self.assertTrue({"B", "R", "Q"}.issubset({w.kind for w in s.wanderers.values()}))

    def test_legal_playthrough_from_start_to_autowin(self):
        """Без правки доски: e2-e4, Король выходит вниз и переживает пять залпов."""
        s = Session(seed=0)
        s.rng = ScriptedRandom([0.95] * 5)   # все пять королевских бросков — выживание
        self.assertTrue(s.move((4, 1), (4, 3)))    # e2-e4, открывает кольцо видимости
        self.assertEqual(s.board.reveal, 1)
        self.assertTrue(s.move((4, 0), (4, -1)))   # белый Король шагает из коробки вниз
        self.assertEqual(s.king_pos, (4, -1))
        self.assertTrue(s.king_outside)
        self.assertEqual(s.trial_survived, 0)
        self.assertEqual(s.plies, 2)
        self.assertIsNone(s.game_over)
        for survived in range(1, 5):
            s.advance(CHECK_INTERVAL)
            self.assertEqual(s.trial_survived, survived)
            self.assertIsNone(s.game_over)
            self.assertIsNotNone(s.board.get((4, -1)))
        s.advance(CHECK_INTERVAL)
        self.assertEqual(s.game_over, "victory")
        self.assertEqual(s.trial_survived, 5)
        self.assertEqual(s.plies, 2)
        self.assertAlmostEqual(s.elapsed, 25.0, places=9)
        self.assertIsNotNone(s.board.get((4, -1)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
