"""Правила движения фигур, шах/мат и власть Командующего.

Внутри коробки 0..7 действуют привычные шахматные ходы (без рокировки и
взятия на проходе). За пределами коробки направление движения сохраняется,
а границы мира ограничивают дальность. Слон, ладья и ферзь дополнительно
умеют «дальний ход»: координата назначения вводится с клавиатуры и может
лежать в тумане.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from board import Board, Coord, Piece, in_box, in_world

SLIDERS = frozenset("BRQ")

KNIGHT_STEPS = (
    (1, 2), (2, 1), (2, -1), (1, -2),
    (-1, -2), (-2, -1), (-2, 1), (-1, 2),
)
KING_STEPS = (
    (-1, -1), (0, -1), (1, -1),
    (-1, 0),            (1, 0),
    (-1, 1),  (0, 1),   (1, 1),
)
SLIDE_DIRS = {
    "B": ((-1, -1), (-1, 1), (1, -1), (1, 1)),
    "R": ((-1, 0), (1, 0), (0, -1), (0, 1)),
    "Q": ((-1, -1), (-1, 1), (1, -1), (1, 1), (-1, 0), (1, 0), (0, -1), (0, 1)),
}

PIECE_NOUNS = {
    "K": "Король",
    "Q": "Ферзь",
    "R": "Ладья",
    "B": "Слон",
    "N": "Конь",
    "P": "Пешка",
}
PIECE_ADJECTIVES = {"w": "Белый", "b": "Чёрный"}
FEMININE_KINDS = frozenset("RP")


def piece_name(piece: Piece) -> str:
    """«Белый Король», «Чёрная Ладья» — для логов и интерфейса."""
    adjective = PIECE_ADJECTIVES[piece.color]
    if piece.kind in FEMININE_KINDS:
        adjective = "Белая" if piece.color == "w" else "Чёрная"
    return f"{adjective} {PIECE_NOUNS[piece.kind]}"


def is_slider(piece: Piece) -> bool:
    return piece.kind in SLIDERS


def is_king(piece: Piece | None) -> bool:
    return piece is not None and piece.kind == "K"


def is_white_king(piece: Piece | None) -> bool:
    return piece is not None and piece.color == "w" and piece.kind == "K"


def find_king(board: Board, color: str) -> tuple[Coord, Piece] | None:
    """Вернуть клетку и объект короля указанного цвета."""
    return board.find(color, "K")


def is_square_attacked(
    board: Board,
    target: Coord,
    by_color: str,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
) -> bool:
    """Атакует ли хоть одна фигура ``by_color`` клетку ``target``.

    Учитываются все шахматные фигуры на доске, в том числе ушедшие за пределы
    коробки 0..7. Пешки бьют только по диагонали, а бродяги считаются
    препятствиями для скользящих фигур.
    """
    tx, ty = target
    for (ox, oy), piece in board.pieces.items():
        if piece.color != by_color:
            continue
        dx, dy = tx - ox, ty - oy
        if dx == 0 and dy == 0:
            continue

        if piece.kind == "P":
            if dy == (1 if piece.color == "w" else -1) and abs(dx) == 1:
                return True
            continue
        if piece.kind == "N":
            if (abs(dx), abs(dy)) in ((1, 2), (2, 1)):
                return True
            continue
        if piece.kind == "K":
            if max(abs(dx), abs(dy)) == 1:
                return True
            continue

        if piece.kind == "B":
            if abs(dx) != abs(dy):
                continue
        elif piece.kind == "R":
            if dx != 0 and dy != 0:
                continue
        elif piece.kind == "Q":
            if not (dx == 0 or dy == 0 or abs(dx) == abs(dy)):
                continue
        else:
            continue

        sx = (dx > 0) - (dx < 0)
        sy = (dy > 0) - (dy < 0)
        x, y = ox + sx, oy + sy
        blocked = False
        while (x, y) != target:
            if (x, y) in board.pieces or (x, y) in wanderer_cells:
                blocked = True
                break
            x += sx
            y += sy
        if not blocked:
            return True
    return False


def is_in_check(
    board: Board,
    color: str,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
) -> bool:
    """Находится ли король цвета ``color`` под шахом.

    Если короля на доске уже нет (например, он передал власть Ферзю), шах
    не определяется: проверять больше некого.
    """
    royal = find_king(board, color)
    if royal is None:
        return False
    enemy = "b" if color == "w" else "w"
    return is_square_attacked(board, royal[0], enemy, wanderer_cells)


def _board_after_move(board: Board, origin: Coord, destination: Coord) -> Board:
    """Дешёвая копия позиции после хода — без изменения исходной доски."""
    trial = Board()
    trial.pieces = dict(board.pieces)
    piece = trial.pieces.pop(origin)
    trial.pieces.pop(destination, None)
    trial.pieces[destination] = piece
    trial.reveal = board.reveal
    return trial


def chess_destinations(
    board: Board,
    origin: Coord,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
    *,
    visible_only: bool = False,
    in_box_only: bool = False,
    far: bool = False,
) -> set[Coord]:
    """Легальные шахматные ходы с учётом шаха и мата.

    Короля нельзя взять: клетка под боем для него недоступна. Любой ход,
    после которого собственный король остаётся под боем, отбрасывается.
    ``far`` разрешает слонам, ладьям и ферзям уходить в туман; ``visible_only``
    ограничивает ход уже открытыми клетками; ``in_box_only`` держит сторону
    Fairy Stockfish внутри классической доски 8×8.
    """
    piece = board.get(origin)
    if piece is None:
        return set()
    if far and not is_slider(piece):
        return set()

    candidates = raw_destinations(board, origin, wanderer_cells)
    enemy = "b" if piece.color == "w" else "w"
    result: set[Coord] = set()
    for dest in candidates:
        if in_box_only and not in_box(*dest):
            continue
        if visible_only and not board.is_visible(*dest):
            continue
        target = board.get(dest)
        if target is not None and target.kind == "K":
            # Шахматного короля не берут ходом: вместо этого объявляется мат.
            continue
        after = _board_after_move(board, origin, dest)
        own_king = find_king(after, piece.color)
        if own_king is not None and is_square_attacked(
            after, own_king[0], enemy, wanderer_cells
        ):
            continue
        result.add(dest)
    return result


def has_any_legal_move(
    board: Board,
    color: str,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
    *,
    in_box_only: bool = False,
) -> bool:
    """Есть ли у стороны хотя бы один легальный ход (для шаха/мата)."""
    for origin, piece in list(board.pieces.items()):
        if piece.color != color:
            continue
        if chess_destinations(
            board, origin, wanderer_cells, in_box_only=in_box_only
        ):
            return True
    return False


def _free_or_enemy(
    board: Board,
    piece: Piece,
    dest: Coord,
    wanderer_cells: set[Coord] | frozenset[Coord],
    protected: Piece | None,
) -> bool:
    """Можно ли поставить фигуру на клетку (не проверяя линию для слона/ладьи)."""
    if not in_world(*dest) or dest in wanderer_cells:
        return False
    target = board.pieces.get(dest)
    if target is None:
        return True
    if target is piece or target is protected:
        return False
    return target.color != piece.color


def raw_destinations(
    board: Board,
    origin: Coord,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
    protected: Piece | None = None,
) -> set[Coord]:
    """Все шахматные ходы фигуры без ограничения туманом.

    * ``wanderer_cells`` — занятые бродягами клетки: они блокируют путь,
      но съесть их обычным ходом нельзя.
    * ``protected`` — фигура Командующего: её нельзя взять даже фигурой
      противоположного цвета (все 32 фигуры управляются игроком).
    """
    piece = board.get(origin)
    if piece is None:
        return set()

    x0, y0 = origin
    result: set[Coord] = set()
    kind = piece.kind
    cells = board.pieces

    if kind == "P":
        step = 1 if piece.color == "w" else -1
        start_y = 1 if piece.color == "w" else 6

        forward = (x0, y0 + step)
        if (
            in_world(*forward)
            and forward not in wanderer_cells
            and forward not in cells
        ):
            result.add(forward)
            double = (x0, y0 + 2 * step)
            if (
                y0 == start_y
                and in_world(*double)
                and double not in wanderer_cells
                and double not in cells
            ):
                result.add(double)

        for dx in (-1, 1):
            diag = (x0 + dx, y0 + step)
            if not in_world(*diag) or diag in wanderer_cells:
                continue
            target = cells.get(diag)
            if target is not None and target.color != piece.color and target is not protected:
                result.add(diag)
        return result

    if kind == "N":
        for dx, dy in KNIGHT_STEPS:
            dest = (x0 + dx, y0 + dy)
            if _free_or_enemy(board, piece, dest, wanderer_cells, protected):
                result.add(dest)
        return result

    if kind == "K":
        for dx, dy in KING_STEPS:
            dest = (x0 + dx, y0 + dy)
            if _free_or_enemy(board, piece, dest, wanderer_cells, protected):
                result.add(dest)
        return result

    if kind in SLIDE_DIRS:
        for dx, dy in SLIDE_DIRS[kind]:
            x, y = x0 + dx, y0 + dy
            while in_world(x, y):
                dest = (x, y)
                if dest in wanderer_cells:
                    break
                target = cells.get(dest)
                if target is None:
                    result.add(dest)
                    x += dx
                    y += dy
                    continue
                if target is not piece and target is not protected and target.color != piece.color:
                    result.add(dest)
                break
        return result

    return result


def click_destinations(
    board: Board,
    origin: Coord,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
    protected: Piece | None = None,
) -> set[Coord]:
    """Ходы, доступные обычным кликом: только по уже видимым клеткам."""
    return {
        dest
        for dest in raw_destinations(board, origin, wanderer_cells, protected)
        if board.is_visible(*dest)
    }


def far_destinations(
    board: Board,
    origin: Coord,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
    protected: Piece | None = None,
) -> set[Coord]:
    """Ходы для ввода координат с клавиатуры: только слон, ладья и ферзь.

    Дальний ход не ограничен текущей видимостью; границы мира и открытость
    линии всё ещё проверяются.
    """
    piece = board.get(origin)
    if piece is None or not is_slider(piece):
        return set()
    return raw_destinations(board, origin, wanderer_cells, protected)


def legal_destinations(
    board: Board,
    origin: Coord,
    *,
    far: bool = False,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
    protected: Piece | None = None,
) -> set[Coord]:
    """Единая точка входа: обычный клик (far=False) или дальний ход."""
    if far:
        return far_destinations(board, origin, wanderer_cells, protected)
    return click_destinations(board, origin, wanderer_cells, protected)


def promote_if_needed(board: Board, pos: Coord) -> Piece | None:
    """Пешка, дошедшая до последней горизонтали внутри коробки, становится ферзём."""
    piece = board.get(pos)
    if piece is None or piece.kind != "P" or not in_box(*pos):
        return None
    if (piece.color == "w" and pos[1] == 7) or (piece.color == "b" and pos[1] == 0):
        piece.kind = "Q"
        return piece
    return None


# ── Координаты из строки ввода ──────────────────────────────────────────────
_COORD_RE = re.compile(
    r"^[\(\[]?\s*([+-]?\d+)\s*(?:[,;]\s*|\s+)\s*([+-]?\d+)\s*[\)\]]?$"
)


def parse_coordinates(text: str) -> Coord | None:
    """Разобрать «x, y» (запятая, точка с запятой или пробел).

    Примеры: ``12, -4``, ``-3 8``, ``(0; 7)``. Возвращает ``None``, если
    строка не является парой целых чисел.
    """
    if not isinstance(text, str):
        return None
    normalized = text.strip().replace("−", "-").replace("–", "-").replace("—", "-")
    if not normalized:
        return None
    match = _COORD_RE.fullmatch(normalized)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


# ── Власть Командующего ─────────────────────────────────────────────────────
@dataclass
class TransferResult:
    ok: bool
    message: str
    new_commander: Piece | None = None
    queen_pos: Coord | None = None


def transfer_command(
    board: Board,
    commander: Piece | None,
    king_retired: bool,
    *,
    color: str | None = None,
    wanderer_cells: set[Coord] | frozenset[Coord] = frozenset(),
) -> TransferResult:
    """Король-Командующий передаёт титул своему Ферзю и навсегда уходит с доски.

    Функция только меняет доску и возвращает результат; флаги сессии
    (``king_retired``, ссылку на Командующего, счётчик испытания) обновляет
    вызывающий код. Ферзь не обязан быть исходным — подойдёт и получившийся
    из пешки при превращении. По умолчанию, для совместимости, действует
    белая сторона; ``color`` позволяет передать власть и чёрному Королю.
    """
    if king_retired:
        return TransferResult(False, "Король уже в кругосветном путешествии.")

    expected = color if color in ("w", "b") else (commander.color if commander else "w")
    side_name = "Белый" if expected == "w" else "Чёрный"
    king_pos = board.position_of(commander) if commander is not None else None
    if (
        commander is None
        or king_pos is None
        or commander.color != expected
        or commander.kind != "K"
    ):
        return TransferResult(
            False, f"Передать власть может только {side_name.lower()} Король-Командующий."
        )

    queen_pos, queen = board.find(expected, "Q") or (None, None)
    if queen is None:
        return TransferResult(
            False, f"{side_name} Ферзь погиб — передать власть некому."
        )
    if is_in_check(board, expected, wanderer_cells):
        return TransferResult(
            False,
            "Нельзя передать власть Ферзю, пока Король под шахом. "
            "Сначала защити Короля.",
        )

    board.pieces.pop(king_pos)
    return TransferResult(
        True,
        f"{side_name} Король передал титул Командующего Ферзю и отправился "
        "в кругосветное путешествие.",
        queen,
        queen_pos,
    )
