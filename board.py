"""Доска ch∞ss: фигуры, стартовая расстановка и туман войны.

Доска намеренно не знает о pygame. Координаты — целые клетки:
X растёт вправо, Y растёт вверх. Белые начинают снизу (y=0,1), чёрные — сверху.
"""
from __future__ import annotations

from dataclasses import dataclass

from settings import BOX_MAX, BOX_MIN, WORLD_MAX, WORLD_MIN

Coord = tuple[int, int]
KINDS = "KQRBNP"
COLORS = "wb"
BACK_RANK = "RNBQKBNR"


def in_box(x: int, y: int) -> bool:
    """Находится ли клетка в стартовой безопасной коробке 8×8."""
    return BOX_MIN <= x <= BOX_MAX and BOX_MIN <= y <= BOX_MAX


def in_world(x: int, y: int) -> bool:
    """Не выходит ли клетка за границы мира."""
    return WORLD_MIN <= x <= WORLD_MAX and WORLD_MIN <= y <= WORLD_MAX


@dataclass(eq=False)
class Piece:
    """Шахматная фигура. Объект живёт ровно столько, сколько фигура на доске."""

    kind: str          # K, Q, R, B, N или P
    color: str         # 'w' или 'b'

    def __repr__(self) -> str:  # удобно для отладки и логов
        return f"{self.color}{self.kind}"


class Board:
    """Словарь фигур ``{(x, y): Piece}`` и состояние видимости.

    ``reveal`` — число завершённых ходов игрока (каждый расширяет видимость
    на одну клетку во все стороны). ``visible_bounds`` возвращает клетки
    включительно: (x_min, y_min, x_max, y_max).
    """

    def __init__(self) -> None:
        self.pieces: dict[Coord, Piece] = {}
        self.reveal = 0

    # ── Создание ────────────────────────────────────────────────────────────
    @classmethod
    def classic_setup(cls) -> "Board":
        """Классическая расстановка: 32 фигуры, белые внизу, чёрные сверху."""
        board = cls()
        for x, kind in enumerate(BACK_RANK):
            board.place(x, 0, Piece(kind, "w"))
            board.place(x, 7, Piece(kind, "b"))
        for x in range(8):
            board.place(x, 1, Piece("P", "w"))
            board.place(x, 6, Piece("P", "b"))
        return board

    # ── Доступ к клеткам ────────────────────────────────────────────────────
    def get(self, pos: Coord) -> Piece | None:
        return self.pieces.get(pos)

    def at(self, x: int, y: int) -> Piece | None:
        return self.pieces.get((x, y))

    def place(self, x: int, y: int, piece: Piece) -> None:
        self.pieces[(x, y)] = piece

    def remove(self, pos: Coord) -> Piece | None:
        return self.pieces.pop(pos, None)

    def find(self, color: str, kind: str) -> tuple[Coord, Piece] | None:
        """Первая фигура заданного цвета и вида вместе с её клеткой."""
        for pos, piece in self.pieces.items():
            if piece.color == color and piece.kind == kind:
                return pos, piece
        return None

    def position_of(self, wanted: Piece) -> Coord | None:
        """Клетка конкретного объекта-фигуры (важно для Командующего)."""
        for pos, piece in self.pieces.items():
            if piece is wanted:
                return pos
        return None

    # ── Ходы и видимость ────────────────────────────────────────────────────
    def move_piece(self, origin: Coord, destination: Coord) -> Piece | None:
        """Передвинуть фигуру; вернуть взятую фигуру или ``None``.

        Проверка правил хода — задача ``pieces``. Здесь только изменение
        словаря. Один и тот же объект ``Piece`` остаётся на доске.
        """
        piece = self.pieces.pop(origin)
        captured = self.pieces.pop(destination, None)
        self.pieces[destination] = piece
        return captured

    def is_visible(self, x: int, y: int) -> bool:
        x_min, y_min, x_max, y_max = self.visible_bounds
        return x_min <= x <= x_max and y_min <= y <= y_max

    @property
    def visible_bounds(self) -> tuple[int, int, int, int]:
        """Прямоугольник видимости (включительно), зажатый границами мира."""
        return (
            max(WORLD_MIN, BOX_MIN - self.reveal),
            max(WORLD_MIN, BOX_MIN - self.reveal),
            min(WORLD_MAX, BOX_MAX + self.reveal),
            min(WORLD_MAX, BOX_MAX + self.reveal),
        )

    def on_move_completed(self) -> None:
        """Учесть завершённый ход: +1 клетка видимости со всех сторон."""
        self.reveal += 1

    # ── Совместимость с прежним названием ───────────────────────────────────
    expand_reveal = on_move_completed

    @property
    def moves_made(self) -> int:
        return self.reveal

    def __len__(self) -> int:
        return len(self.pieces)
