"""Тесты дуэли ch∞ss: стороны, Fairy Stockfish, шах/мат и сохранения."""
from __future__ import annotations

import json
import shutil
import sys
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from board import Piece  # noqa: E402
from chaos import Session  # noqa: E402
from engine import (  # noqa: E402
    ENGINE_DIR,
    WINDOWS_ENGINE,
    FairyStockfish,
    fallback_ai_move,
    parse_uci_move,
)
from pieces import is_in_check, transfer_command  # noqa: E402
from savegame import SaveStore  # noqa: E402


@contextmanager
def workspace_temp_dir():
    path = ROOT / "tests" / f".tmp-duel-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def bare_duel(player_color: str = "w", turn: str | None = None) -> Session:
    """Дуэль без бродяг и фигур — холст для точных шахматных позиций."""
    session = Session(seed=1, player_color=player_color, opponent="stockfish")
    session.wanderers.clear()
    session.board.pieces.clear()
    session.events.clear()
    session.board.reveal = 0
    session.commander = None
    if turn is not None:
        session.turn = turn
    return session


class TurnAndCheckTests(unittest.TestCase):
    def test_full_move_counter_treats_white_and_black_reply_as_one_move(self):
        session = Session(seed=3, player_color="w", opponent="stockfish")
        self.assertEqual(session.plies, 0)
        self.assertEqual(session.moves, 0)
        self.assertEqual(session.completed_moves, 0)
        self.assertEqual(session.full_moves, 0)
        self.assertEqual(session.move_number, 1)

        self.assertTrue(session.move((4, 1), (4, 3)))   # 1. e4 — ход ещё не полный
        self.assertEqual(session.plies, 1)
        self.assertEqual(session.moves, 0)
        self.assertEqual(session.completed_moves, 0)
        self.assertEqual(session.move_number, 1)

        self.assertTrue(session.move((4, 6), (4, 4)))   # 1... e5 — вот теперь 1 ход
        self.assertEqual(session.plies, 2)
        self.assertEqual(session.moves, 1)
        self.assertEqual(session.completed_moves, 1)
        self.assertEqual(session.fullmoves, 1)
        self.assertEqual(session.move_number, 2)

        self.assertTrue(session.move((6, 0), (5, 2)))   # 2. Nf3 — второй ход начат
        self.assertEqual(session.plies, 3)
        self.assertEqual(session.moves, 1)
        self.assertEqual(session.completed_moves, 1)
        self.assertEqual(session.move_number, 2)

    def test_black_player_move_counter_does_not_count_opening_halfmove(self):
        session = Session(seed=3, player_color="b", opponent="stockfish")
        self.assertEqual(session.completed_moves, 0)
        self.assertTrue(session.move((4, 1), (4, 2)))   # ход белых от движка
        self.assertEqual(session.plies, 1)
        self.assertEqual(session.completed_moves, 0)
        self.assertEqual(session.move_number, 1)
        self.assertTrue(session.move((4, 6), (4, 4)))   # ответ чёрных
        self.assertEqual(session.plies, 2)
        self.assertEqual(session.completed_moves, 1)
        self.assertEqual(session.move_number, 2)

    def test_white_player_and_black_ai_alternate(self):
        session = Session(seed=3, player_color="w", opponent="stockfish")
        self.assertEqual(session.turn, "w")
        self.assertTrue(session.is_player_turn)
        self.assertFalse(session.is_ai_turn)
        # Чужой фигурой игрок не ходит.
        self.assertFalse(session.move((4, 6), (4, 4)))
        self.assertFalse(session.move((1, 7), (2, 5)))
        self.assertEqual(session.plies, 0)
        self.assertTrue(session.move((4, 1), (4, 3)))
        self.assertEqual(session.turn, "b")
        self.assertTrue(session.is_ai_turn)
        # Пока думает движок, интерфейс игрока не получает ходов AI-фигур.
        self.assertEqual(session.targets_for((4, 6)), set())
        # Ход чёрной пешки принимается уже как ход стороны движка.
        self.assertTrue(session.move((4, 6), (4, 4)))
        self.assertEqual(session.turn, "w")
        self.assertEqual(session.plies, 2)
        self.assertEqual(session.moves, 1)

    def test_black_player_waits_for_white_fairy_stockfish(self):
        session = Session(seed=3, player_color="b", opponent="stockfish")
        self.assertEqual(session.player_color, "b")
        self.assertEqual(session.ai_color, "w")
        self.assertEqual(session.turn, "w")
        self.assertTrue(session.is_ai_turn)
        self.assertFalse(session.is_player_turn)
        self.assertIsNotNone(session.commander)
        self.assertEqual(session.commander.color, "b")
        self.assertEqual(session.royal_king_pos(), (4, 7))
        self.assertEqual(session.targets_for((4, 1)), set())
        self.assertTrue(session.legal_ai_moves())
        self.assertTrue(session.move((4, 1), (4, 2)))   # первый ход белых от движка
        self.assertEqual(session.turn, "b")
        self.assertTrue(session.move((4, 6), (4, 4)))

    def test_checkmate_against_opposite_side_is_victory(self):
        session = bare_duel("w", "w")
        white_king = Piece("K", "w")
        black_king = Piece("K", "b")
        queen = Piece("Q", "w")
        session.board.place(5, 5, white_king)
        session.board.place(6, 4, queen)
        session.board.place(7, 7, black_king)
        session.commander = white_king
        self.assertIn((6, 6), session.targets_for((6, 4)))
        self.assertTrue(session.move((6, 4), (6, 6)))   # Qg7#
        self.assertEqual(session.game_over, "victory")
        self.assertEqual(session.outcome_kind, "checkmate")
        self.assertEqual(session.turn, "b")
        self.assertIn("Мат", session.outcome_reason)
        self.assertIn("МАТ", session.events[-1].text)
        self.assertTrue(is_in_check(session.board, "b"))

    def test_checkmate_against_player_is_defeat_even_with_trial_mechanics(self):
        session = bare_duel("b", "b")
        black_king = Piece("K", "b")
        white_king = Piece("K", "w")
        queen = Piece("Q", "w")
        session.board.place(7, 7, black_king)
        session.board.place(5, 5, white_king)
        session.board.place(6, 6, queen)
        session.commander = black_king
        # Внешнее кольцо уже открыто, но занято бродягами — бегство за коробку невозможно.
        from chaos import Wanderer
        for cell in ((8, 7), (7, 8)):
            session.wanderers[cell] = Wanderer("P", cell)
        session.board.reveal = 2
        session.board.reveal = 1
        session._refresh_outcome()
        self.assertEqual(session.game_over, "defeat")
        self.assertEqual(session.outcome_kind, "checkmate_against")
        self.assertIn("Мат", session.outcome_reason)

    def test_stalemate_is_draw_not_victory(self):
        session = bare_duel("w", "b")
        session.board.place(7, 7, Piece("K", "b"))
        white_king = Piece("K", "w")
        session.board.place(5, 6, white_king)
        session.board.place(6, 5, Piece("Q", "w"))
        session.commander = white_king
        session._refresh_outcome()
        self.assertEqual(session.game_over, "draw")
        self.assertEqual(session.outcome_kind, "stalemate")
        self.assertFalse(is_in_check(session.board, "b"))

    def test_check_restricts_player_moves_and_forbids_power_transfer(self):
        session = bare_duel("w", "w")
        king = Piece("K", "w")
        queen = Piece("Q", "w")
        black_king = Piece("K", "b")
        rook = Piece("R", "b")
        session.board.place(4, 0, king)
        session.board.place(3, 0, queen)
        session.board.place(4, 7, rook)
        session.board.place(7, 7, black_king)
        session.commander = king
        session.board.reveal = 2
        self.assertTrue(session.player_in_check())
        legal_king_moves = session.targets_for((4, 0))
        self.assertTrue(legal_king_moves)
        self.assertNotIn((4, 0), legal_king_moves)
        self.assertNotIn((4, 1), legal_king_moves)   # всё ещё на линии ладьи
        for destination in legal_king_moves:
            after = dict(session.board.pieces)
            after.pop((4, 0))
            after[destination] = king
            from board import Board
            trial = Board()
            trial.pieces = after
            self.assertFalse(is_in_check(trial, "w"))
        self.assertFalse(session.transfer_power())
        self.assertFalse(session.king_retired)
        self.assertIs(session.commander, king)
        self.assertEqual(session.board.get((4, 0)), king)
        self.assertIn("под шахом", session.events[-1].text)
        self.assertEqual(session.turn, "w")
        # Низкоуровневая функция тоже не мутирует доску под шахом.
        before = dict(session.board.pieces)
        direct = transfer_command(session.board, king, False, color="w")
        self.assertFalse(direct.ok)
        self.assertEqual(session.board.pieces, before)

    def test_transfer_is_allowed_when_not_in_check_but_ends_turn(self):
        session = bare_duel("w", "w")
        king = Piece("K", "w")
        queen = Piece("Q", "w")
        black_king = Piece("K", "b")
        session.board.place(4, 0, king)
        session.board.place(3, 0, queen)
        session.board.place(7, 7, black_king)
        session.commander = king
        self.assertFalse(session.player_in_check())
        self.assertTrue(session.transfer_power())
        self.assertTrue(session.king_retired)
        self.assertIs(session.commander, queen)
        self.assertIsNone(session.board.find("w", "K"))
        self.assertEqual(session.turn, "b")
        self.assertIsNone(session.engine_fen())
        self.assertEqual(session.targets_for((3, 0)), set())
        self.assertFalse(session.transfer_power())   # уже нельзя и сейчас не ход игрока

    def test_missing_ai_king_from_chaos_is_victory(self):
        session = bare_duel("w", "w")
        king = Piece("K", "w")
        session.board.place(4, 0, king)
        session.board.place(4, 7, Piece("K", "b"))
        session.commander = king
        session.board.remove((4, 7))
        session._refresh_outcome()
        self.assertEqual(session.game_over, "victory")
        self.assertEqual(session.outcome_kind, "king_fallen")


class FenTests(unittest.TestCase):
    def test_engine_fen_matches_opening_position(self):
        session = Session(seed=3, player_color="w", opponent="stockfish")
        self.assertEqual(
            session.engine_fen(),
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1",
        )
        self.assertTrue(session.move((4, 1), (4, 3)))
        self.assertEqual(
            session.engine_fen(),
            "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b - - 0 1",
        )
        self.assertTrue(session.move((4, 6), (4, 4)))
        self.assertEqual(
            session.engine_fen(),
            "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w - - 0 1",
        )

    def test_fen_is_none_when_classic_position_is_impossible(self):
        session = bare_duel("w", "w")
        session.board.place(4, 0, Piece("K", "w"))
        session.board.place(4, 7, Piece("K", "b"))
        session.commander = session.board.get((4, 0))
        self.assertIsNotNone(session.engine_fen())
        # Король игрока ушёл в туман — FEN без него не бывает.
        session.board.remove((4, 0))
        session.board.place(4, -1, session.commander)
        session.board.reveal = 2
        self.assertIsNone(session.engine_fen())
        # Без Короля движок не опрашивается, но запасной ход остаётся легальным.
        session.turn = "b"
        move = fallback_ai_move(session)
        self.assertIsNotNone(move)
        self.assertTrue(session.is_ai_move_legal(*move))
        # Передача власти тоже убирает Короля с доски.
        transferred = Session(seed=3, player_color="w", opponent="stockfish")
        self.assertTrue(transferred.transfer_power())
        self.assertIsNone(transferred.engine_fen())

    def test_fen_ignores_outside_player_pieces_if_both_kings_in_box(self):
        session = Session(seed=3, player_color="w", opponent="stockfish")
        self.assertTrue(session.move((4, 1), (4, 3)))
        session.board.place(9, 4, Piece("N", "w"))   # фигура игрока в тумане
        self.assertIsNotNone(session.engine_fen())
        self.assertEqual(session.engine_fen().split()[0].split("/")[0], "rnbqkbnr")


class FallbackAndEngineTests(unittest.TestCase):
    def test_uci_parser(self):
        self.assertEqual(parse_uci_move("e2e4"), ((4, 1), (4, 3)))
        self.assertEqual(parse_uci_move("a7a8q"), ((0, 6), (0, 7)))
        self.assertEqual(parse_uci_move("h2h1n"), ((7, 1), (7, 0)))
        for bad in ("", "e2e9", "e2e4x", "0000", "(none)", None):
            self.assertIsNone(parse_uci_move(bad))

    def test_fallback_returns_only_legal_ai_moves(self):
        session = Session(seed=4, player_color="w", opponent="stockfish")
        self.assertTrue(session.move((4, 1), (4, 3)))
        move = fallback_ai_move(session)
        self.assertIsNotNone(move)
        self.assertTrue(session.is_ai_move_legal(*move))
        self.assertTrue(session.move(*move))
        self.assertEqual(session.turn, "w")

    def test_bundled_fairy_stockfish_chooses_legal_moves_for_both_sides(self):
        self.assertTrue(ENGINE_DIR.is_dir())
        if WINDOWS_ENGINE.is_file():
            self.assertGreater(WINDOWS_ENGINE.stat().st_size, 500_000)
        engine = FairyStockfish(movetime_ms=100)
        if engine.path is None or not Path(engine.path).is_file():
            self.skipTest("На этой платформе нет бинарника Fairy Stockfish")
        try:
            white = Session(seed=0, player_color="w", opponent="stockfish")
            self.assertTrue(white.move((4, 1), (4, 3)))
            answer = engine.choose_move(white)
            self.assertIsNotNone(answer, engine.last_error)
            self.assertTrue(white.is_ai_move_legal(*answer))
            self.assertTrue(white.move(*answer))
            self.assertEqual(white.turn, "w")

            black = Session(seed=0, player_color="b", opponent="stockfish")
            self.assertTrue(black.is_ai_turn)
            opening = engine.choose_move(black)
            self.assertIsNotNone(opening, engine.last_error)
            self.assertTrue(black.is_ai_move_legal(*opening))
            self.assertTrue(black.move(*opening))
            self.assertEqual(black.turn, "b")
            self.assertTrue(engine.last_candidates)
        finally:
            engine.close()


class PersistenceTests(unittest.TestCase):
    def test_roundtrip_preserves_full_duel_state_including_rng(self):
        session = Session(seed=11, player_color="w", opponent="stockfish")
        self.assertTrue(session.move((4, 1), (4, 3)))
        self.assertTrue(session.move((4, 6), (4, 4)))
        session.advance(1.75)
        session.rng.random()
        raw = json.loads(json.dumps(session.to_dict(), ensure_ascii=False))
        restored = Session.from_dict(raw)
        self.assertEqual(restored.to_dict(), session.to_dict())
        self.assertEqual(restored.turn, "w")
        self.assertEqual(restored.player_color, "w")
        self.assertEqual(restored.ai_color, "b")
        self.assertEqual(restored.plies, 2)
        self.assertEqual(restored.moves, 1)
        self.assertEqual(restored.rng.getstate(), session.rng.getstate())
        self.assertEqual(
            [(p.kind, p.color) for p in restored.board.pieces.values()],
            [(p.kind, p.color) for p in session.board.pieces.values()],
        )
        next_a = session.rng.random()
        next_b = restored.rng.random()
        self.assertEqual(next_a, next_b)

    def test_bad_save_data_is_rejected(self):
        for raw in (
            {},
            {"version": 999},
            {"version": 1, "player_color": "x", "opponent": "stockfish"},
            {"version": 1, "player_color": "w", "opponent": "stockfish", "turn": "b", "board": {}},
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    Session.from_dict(raw)

    def test_store_saves_active_and_victory_but_not_defeat(self):
        with workspace_temp_dir() as tmp:
            path = tmp / "nested" / "savegame.json"
            store = SaveStore(path)
            session = Session(seed=5, player_color="b", opponent="stockfish")
            self.assertIsNone(store.load())
            self.assertTrue(store.save(session))
            self.assertTrue(path.is_file())
            loaded = store.load()
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.player_color, "b")
            self.assertEqual(loaded.turn, "w")
            summary = store.summary()
            self.assertEqual(summary["player_color"], "b")
            self.assertEqual(summary["opponent"], "stockfish")
            self.assertEqual((summary["moves"], summary["plies"]), (0, 0))
            self.assertTrue(session.move((4, 1), (4, 2)))   # ход белых
            self.assertTrue(store.save(session))
            one_ply = store.summary()
            self.assertEqual((one_ply["moves"], one_ply["plies"]), (0, 1))
            self.assertTrue(session.move((4, 6), (4, 4)))   # ответ чёрных
            self.assertTrue(store.save(session))
            full_move = store.summary()
            self.assertEqual((full_move["moves"], full_move["plies"]), (1, 2))

            session._win()
            self.assertTrue(store.save(session))    # победа — не поражение, сохраняется
            self.assertEqual(store.summary()["game_over"], "victory")

            session.game_over = None
            session._lose("Командующий погиб: тест.", "Тест.")
            self.assertFalse(store.save(session))
            self.assertFalse(path.exists())
            self.assertIsNone(store.load())
            self.assertIsNone(store.summary())

    def test_draw_is_saved_and_corrupted_file_does_not_crash(self):
        with workspace_temp_dir() as tmp:
            path = tmp / "save.json"
            store = SaveStore(path)
            session = Session(seed=1, player_color="w", opponent="stockfish")
            session.game_over = "draw"
            session.outcome_kind = "stalemate"
            self.assertTrue(store.save(session))
            self.assertEqual(store.load().game_over, "draw")
            path.write_text("{это не json", encoding="utf-8")
            self.assertIsNone(store.load())
            self.assertIsNone(store.summary())

    def test_unwritable_save_returns_false_without_crashing(self):
        with workspace_temp_dir() as tmp:
            store = SaveStore(tmp)   # путь указывает на каталог
            session = Session(seed=1, player_color="w", opponent="stockfish")
            self.assertFalse(store.save(session))
            self.assertIsNone(store.load())


if __name__ == "__main__":
    unittest.main(verbosity=2)
