"""Хаос за пределами коробки 8×8.

Здесь живут серые бродяги, риски выхода в туман, пятисекундные снайперские
залпы, испытание Короля и вся пошаговая сессия игры. Модуль не зависит от
pygame — его можно тестировать без окна.
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass

from board import Board, Coord, Piece, in_box, in_world
from pieces import (
    SLIDERS,
    chess_destinations,
    click_destinations,
    far_destinations,
    find_king,
    has_any_legal_move,
    is_in_check,
    is_king,
    piece_name,
    promote_if_needed,
    transfer_command,
)
from settings import BOX_MAX

# ── Правила хаоса ───────────────────────────────────────────────────────────
WANDERER_VISION: dict[str, int] = {"P": 1, "N": 2, "B": 3, "R": 5, "Q": 8}
SNIPER_KINDS = frozenset("BRQ")
SPAWN_COUNTS: dict[str, int] = {"P": 4, "N": 4, "B": 3, "R": 3, "Q": 2}
WANDERER_NAMES = {
    "P": "Бродяга-пешка",
    "N": "Бродяга-конь",
    "B": "Бродяга-слон",
    "R": "Бродяга-ладья",
    "Q": "Бродяга-ферзь",
}

VOID_SURVIVAL = 0.25           # выход из коробки в уже видимую клетку
FAR_SURVIVAL = 0.10            # слон/ладья/ферзь прыгают за видимую область
SNIPER_KILL_CHANCE = 0.40      # обычная фигура снаружи раз в 5 секунд
KING_KILL_CHANCE = 0.90        # Король на каждой из пяти проверок
CHECK_INTERVAL = 5.0           # секунд реального времени
KING_TRIAL_TARGET = 5


@dataclass(eq=False)
class Wanderer:
    """Серый бродяга. Стоит на месте, но его зона и линия смертельны."""

    kind: str
    pos: Coord

    @property
    def radius(self) -> int:
        return WANDERER_VISION[self.kind]

    @property
    def is_sniper(self) -> bool:
        return self.kind in SNIPER_KINDS

    @property
    def name(self) -> str:
        return WANDERER_NAMES[self.kind]


@dataclass
class LogEntry:
    text: str
    tone: str = "info"       # info | system | move | good | bad | warn | gold
    time: float = 0.0


# ── Геометрия зрения бродяг ─────────────────────────────────────────────────
def _step(a: int, b: int) -> int:
    return (b > a) - (b < a)


def sniper_aligned(kind: str, origin: Coord, target: Coord) -> bool:
    """Стоит ли цель на линии хода бродяги-снайпера (без учёта препятствий)."""
    dx = target[0] - origin[0]
    dy = target[1] - origin[1]
    if dx == 0 and dy == 0:
        return False
    if kind == "R":
        return dx == 0 or dy == 0
    if kind == "B":
        return abs(dx) == abs(dy)
    if kind == "Q":
        return dx == 0 or dy == 0 or abs(dx) == abs(dy)
    return False


def _sniper_line_clear(
    board: Board,
    wanderers: dict[Coord, Wanderer],
    shooter: Wanderer,
    target: Coord,
) -> bool:
    """Свободна ли линия от бродяги до цели (цель не считается препятствием)."""
    sx = _step(shooter.pos[0], target[0])
    sy = _step(shooter.pos[1], target[1])
    x, y = shooter.pos
    while (x, y) != target:
        x += sx
        y += sy
        if (x, y) == target:
            return True
        if (x, y) in board.pieces or (x, y) in wanderers:
            return False
    return True


def attacker_for(
    board: Board,
    wanderers: dict[Coord, Wanderer],
    target: Coord,
    *,
    visible_only: bool = False,
) -> Wanderer | None:
    """Кто мгновенно съест фигуру, оказавшуюся в ``target``.

    Внутри коробки бродяги не атакуют вообще. Снаружи:

    1. любой бродяга в своём квадрате зрения (расстояние Чебышёва ≤ радиуса);
    2. бродяга-слон, -ладья или -ферзь на своей шахматной линии — даже если
       цель далеко за пределами обычного радиуса. Линию блокируют фигуры и
       другие бродяги.

    ``visible_only`` используется интерфейсом для подсказок: невидимые
    бродяги не должны выдавать себя цветом безопасного хода.
    """
    if in_box(*target):
        return None

    for wanderer in wanderers.values():
        if visible_only and not board.is_visible(*wanderer.pos):
            continue
        if max(abs(wanderer.pos[0] - target[0]), abs(wanderer.pos[1] - target[1])) <= wanderer.radius:
            return wanderer

    for wanderer in wanderers.values():
        if wanderer.kind not in SNIPER_KINDS:
            continue
        if visible_only and not board.is_visible(*wanderer.pos):
            continue
        if not sniper_aligned(wanderer.kind, wanderer.pos, target):
            continue
        if _sniper_line_clear(board, wanderers, wanderer, target):
            return wanderer
    return None


class Session:
    """Одна партия ch∞ss: доска, бродяги, таймер, испытание и итог.

    Интерфейс только вызывает методы сессии и рисует её состояние. Вся
    случайность идёт через ``self.rng``, поэтому партия воспроизводима по seed.
    """

    MAX_EVENTS = 80

    def __init__(
        self,
        seed: int | None = None,
        *,
        player_color: str = "w",
        opponent: str = "human",
        _skip_spawn: bool = False,
    ) -> None:
        if player_color not in ("w", "b"):
            raise ValueError("player_color должен быть 'w' или 'b'")
        if opponent not in ("human", "stockfish"):
            raise ValueError("opponent должен быть 'human' или 'stockfish'")
        self.seed = seed
        self.rng = random.Random(seed)
        self.player_color = player_color
        self.ai_color = (
            ("b" if player_color == "w" else "w") if opponent == "stockfish" else None
        )
        self.opponent = opponent
        # В свободной игре (opponent="human") ходить можно любой фигурой.
        # В дуэли очередь строгая: выбранная сторона ↔ Fairy Stockfish.
        # Классическая партия всегда начинается ходом белых. Если игрок выбрал
        # чёрных, первую очередь получает Fairy Stockfish (белая сторона).
        self.turn: str | None = "w" if opponent == "stockfish" else None

        self.board = Board.classic_setup()
        self.commander: Piece | None = self.board.find(player_color, "K")[1]  # type: ignore[index]
        self.king_retired = False
        self.trial_survived = 0

        self.wanderers: dict[Coord, Wanderer] = {}
        if not _skip_spawn:
            self._spawn_initial()

        self.elapsed = 0.0
        self.tick_elapsed = 0.0
        self.checks = 0
        self.last_move: tuple[Coord, Coord] | None = None

        self.game_over: str | None = None       # None | "victory" | "defeat"
        self.outcome_kind = ""                  # trial | checkmate | commander | stalemate ...
        self.outcome_reason = ""
        self.outcome_detail = ""

        self.events: deque[LogEntry] = deque(maxlen=self.MAX_EVENTS)
        if _skip_spawn:
            return
        if self.is_duel:
            side = "белыми" if player_color == "w" else "чёрными"
            self.emit(
                f"Ты играешь {side}. Соперник — Fairy Stockfish; ходы по очереди.",
                "system",
            )
            self.emit(
                f"{piece_name(self.commander)} — твой Командующий (золотая рамка). "
                "Мат сопернику — победа, мат тебе — поражение.",
                "gold",
            )
            self.emit(
                "Под шахом король обязан защититься, а [K] передать власть нельзя. "
                "Или выведи Короля наружу ради испытания.",
                "info",
            )
        else:
            self.emit(
                "Ты — голос всех фигур на доске: и белых, и чёрных. "
                "Бьют они друг друга по-шахматному.",
                "system",
            )
            self.emit(
                "Белый Король — Командующий (золотая рамка). Его гибель означает поражение.",
                "gold",
            )
            self.emit(
                "Выведи Короля за коробку и переживи 5 проверок. "
                "[K] — передать власть Ферзю.",
                "info",
            )

    @property
    def is_duel(self) -> bool:
        return self.opponent == "stockfish"

    @property
    def is_ai_turn(self) -> bool:
        return self.is_duel and self.turn == self.ai_color and self.game_over is None

    @property
    def is_player_turn(self) -> bool:
        return self.is_duel and self.turn == self.player_color and self.game_over is None

    def player_in_check(self) -> bool:
        """Находится ли Король игрока под шахом (в дуэли и в свободной игре)."""
        return is_in_check(self.board, self.player_color, self.wanderers)

    # ── Журнал и свойства ───────────────────────────────────────────────────
    def emit(self, text: str, tone: str = "info") -> None:
        self.events.append(LogEntry(text, tone, self.elapsed))

    @property
    def moves(self) -> int:
        """Число полных шахматных ходов: ход белых + ответ чёрных.

        Именно это значение показывают часы/счётчик ходов как на турнирах и
        в онлайн-шахматах. Для технического числа полуходов есть ``plies``.
        """
        return self.board.reveal // 2

    @property
    def plies(self) -> int:
        """Всего завершённых полуходов: каждый ход одной стороны — один ply."""
        return self.board.reveal

    @property
    def completed_moves(self) -> int:
        """Полные ходы: пара «ход белых + ответ чёрных» считается за один.

        Именно так ведётся счёт на турнирах и в онлайн-шахматах. Если после
        хода белых партия ещё продолжается, полный ход пока не завершён.
        """
        return self.moves

    @property
    def full_moves(self) -> int:
        """Синоним :attr:`completed_moves` для кода и тестов."""
        return self.completed_moves

    @property
    def fullmoves(self) -> int:
        return self.completed_moves

    @property
    def move_number(self) -> int:
        """Номер текущего хода в нотации: 1 после начала, 2 после пары и т. д."""
        return self.board.reveal // 2 + 1

    @property
    def tick_remaining(self) -> float:
        return max(0.0, CHECK_INTERVAL - self.tick_elapsed)

    @property
    def wanderer_cells(self) -> dict[Coord, Wanderer]:
        return self.wanderers

    def outside_pieces(self) -> list[tuple[Coord, Piece]]:
        return [
            (pos, piece)
            for pos, piece in self.board.pieces.items()
            if not in_box(*pos)
        ]

    @property
    def outside_count(self) -> int:
        return len(self.outside_pieces())

    def commander_pos(self) -> Coord | None:
        if self.commander is None:
            return None
        return self.board.position_of(self.commander)

    def is_player_king(self, piece: Piece | None) -> bool:
        """Текущий Король игрока, пока он не передал власть Ферзю.

        В свободной игре это, как и раньше, белый Король. В дуэли игрок мог
        выбрать чёрных, поэтому «королевские» механики принадлежат его цвету.
        """
        return (
            piece is not None
            and piece.color == self.player_color
            and piece.kind == "K"
            and not self.king_retired
        )

    def royal_king_pos(self) -> Coord | None:
        """Клетка Короля игрока, пока он не ушёл в путешествие."""
        if self.king_retired:
            return None
        for pos, piece in self.board.pieces.items():
            if self.is_player_king(piece):
                return pos
        return None

    @property
    def king_pos(self) -> Coord | None:
        return self.royal_king_pos()

    @property
    def king_outside(self) -> bool:
        pos = self.royal_king_pos()
        return pos is not None and not in_box(*pos)

    def _destinations_for(
        self, origin: Coord, *, far: bool = False, for_ai: bool = False
    ) -> set[Coord]:
        """Легальные клетки фигуры в текущем режиме партии."""
        piece = self.board.get(origin)
        if piece is None:
            return set()
        if not self.is_duel:
            if far:
                return far_destinations(self.board, origin, self.wanderers, self.commander)
            return click_destinations(self.board, origin, self.wanderers, self.commander)
        if for_ai or piece.color == self.ai_color:
            # Fairy Stockfish всегда играет только на доске 8×8 и видит всю
            # классическую позицию, поэтому туман и дальние прыжки ей не нужны.
            return chess_destinations(
                self.board,
                origin,
                self.wanderers,
                visible_only=False,
                in_box_only=True,
            )
        return chess_destinations(
            self.board,
            origin,
            self.wanderers,
            visible_only=not far,
            in_box_only=False,
            far=far,
        )

    def targets_for(self, origin: Coord, *, far: bool = False) -> set[Coord]:
        """Легальные клетки выбранной фигуры игрока (клик или дальний ввод).

        В дуэли чужие фигуры недоступны, а под шахом остаются только ходы,
        снимающие шах или уводящие Короля из-под боя.
        """
        piece = self.board.get(origin)
        if piece is None:
            return set()
        if self.is_duel:
            if self.game_over is not None or self.turn != self.player_color:
                return set()
            if piece.color != self.player_color:
                return set()
        return self._destinations_for(origin, far=far)

    def legal_ai_moves(self) -> list[tuple[Coord, Coord]]:
        """Все ходы Fairy Stockfish в её очереди (только клетки 0..7)."""
        if not self.is_ai_turn:
            return []
        moves: list[tuple[Coord, Coord]] = []
        for origin, piece in list(self.board.pieces.items()):
            if piece.color != self.ai_color:
                continue
            for dest in self._destinations_for(origin, for_ai=True):
                moves.append((origin, dest))
        return moves

    def is_ai_move_legal(self, origin: Coord, destination: Coord) -> bool:
        if not self.is_ai_turn:
            return False
        piece = self.board.get(origin)
        if piece is None or piece.color != self.ai_color:
            return False
        return destination in self._destinations_for(origin, for_ai=True)

    def known_attacker(self, target: Coord) -> Wanderer | None:
        """Видимый бродяга, который съел бы фигуру в этой клетке (для подсказок)."""
        return attacker_for(self.board, self.wanderers, target, visible_only=True)

    # ── Спавн бродяг ────────────────────────────────────────────────────────
    @staticmethod
    def _ring_cells(gap: int) -> list[Coord]:
        """Клетки квадратного кольца на расстоянии ``gap`` от коробки 0..7."""
        lo = -gap
        hi = BOX_MAX + gap
        cells: list[Coord] = []
        for x in range(lo, hi + 1):
            cells.append((x, hi))
            cells.append((x, lo))
        for y in range(lo + 1, hi):
            cells.append((lo, y))
            cells.append((hi, y))
        return [cell for cell in cells if in_world(*cell)]

    def _spawn_initial(self) -> None:
        """Разместить всех бродяг вне коробки.

        Каждый бродяга стоит так, чтобы его квадрат зрения не доставал до
        первого кольца вокруг коробки: выход из коробки не должен быть
        мгновенно смертельным из-за случайного спавна. Чем сильнее фигура,
        тем дальше от коробки она начинает путь.
        """
        for kind, count in SPAWN_COUNTS.items():
            radius = WANDERER_VISION[kind]
            placed = 0
            attempts = 0
            while placed < count and attempts < 6000:
                attempts += 1
                gap = self.rng.randint(radius + 2, radius + 7)
                spaced = attempts < 3000
                candidates: list[Coord] = []
                for cell in self._ring_cells(gap):
                    if cell in self.wanderers or cell in self.board.pieces:
                        continue
                    if spaced and any(
                        max(abs(cell[0] - w.pos[0]), abs(cell[1] - w.pos[1])) < 2
                        for w in self.wanderers.values()
                    ):
                        continue
                    candidates.append(cell)
                if not candidates:
                    continue
                pos = self.rng.choice(candidates)
                self.wanderers[pos] = Wanderer(kind, pos)
                placed += 1
            if placed < count:  # практически недостижимо; лучше не молчать
                raise RuntimeError(
                    f"Не удалось разместить бродяг вида {kind}: {placed}/{count} (seed={self.seed})."
                )

    # ── Власть Командующего ─────────────────────────────────────────────────
    def transfer_power(self) -> bool:
        """Нажатие K: Король исчезает, титул переходит Ферзю.

        В дуэли передача — действие игрока в его очередь. Под шахом она
        запрещена: сначала нужно защитить Короля. После передачи ход переходит
        Fairy Stockfish.
        """
        if self.game_over is not None:
            return False
        if self.is_duel:
            if self.turn != self.player_color:
                self.emit("Сейчас ход Fairy Stockfish — передать власть нельзя.", "warn")
                return False
        if self.player_in_check():
            self.emit(
                "Нельзя передать власть Ферзю, пока Король под шахом. "
                "Сначала защити Короля.",
                "warn",
            )
            return False
        result = transfer_command(
            self.board,
            self.commander,
            self.king_retired,
            color=self.player_color,
            wanderer_cells=self.wanderers,
        )
        if not result.ok:
            self.emit(result.message, "warn")
            return False
        self.king_retired = True
        self.commander = result.new_commander
        self.trial_survived = 0
        self.emit(result.message, "gold")
        if self.is_duel:
            self.turn = self.ai_color
            self._refresh_outcome()
        return True

    # ── Ходы ────────────────────────────────────────────────────────────────
    def exit_survival_chance(
        self,
        piece: Piece,
        origin: Coord,
        destination: Coord,
    ) -> float | None:
        """Шанс выжить при выходе/прыжке. ``None`` — броска нет.

        * Король-Командующий не бросает общий кубик: его испытывают только
          пять снайперских проверок (по 10 % выжить).
        * Слон/ладья/ферзь, попавшие за пределы уже видимой области, —
          10 % (в том числе при дальнем ходе из-за коробки).
        * Остальные выходы из коробки в видимую клетку — 25 %.
        * Перемещения внутри коробки и по уже открытой пустоши безопасны
          от «пустоты» (но не от бродяг и таймера).
        """
        if in_box(*destination):
            return None
        if self.is_player_king(piece):
            return None
        if piece.kind in SLIDERS and not self.board.is_visible(*destination):
            return FAR_SURVIVAL
        if in_box(*origin):
            return VOID_SURVIVAL
        return None

    def move(self, origin: Coord, destination: Coord, *, far: bool = False) -> bool:
        """Совершить ход, если он легален. Вернуть ``True``, если ход состоялся.

        Порядок: проверка → перемещение → +1 видимость → взятие/превращение →
        бросок пустоты → мгновенная атака бродяги → обновление испытания.
        Любой завершённый ход (даже если фигура погибла) расширяет видимость.
        """
        if self.game_over is not None:
            return False
        if not (isinstance(origin, tuple) and isinstance(destination, tuple)):
            return False
        if len(origin) != 2 or len(destination) != 2:
            return False
        piece = self.board.get(origin)
        if piece is None or origin == destination or not in_world(*destination):
            return False
        if self.is_duel and piece.color != self.turn:
            return False

        targets = self._destinations_for(
            origin,
            far=far,
            for_ai=self.is_duel and piece.color == self.ai_color,
        )
        if destination not in targets:
            return False

        # Важно: шанс зависит от видимости ДО расширения границы этим ходом.
        chance = self.exit_survival_chance(piece, origin, destination)

        captured = self.board.move_piece(origin, destination)
        self.board.on_move_completed()
        self.last_move = (origin, destination)

        record = (
            f"{piece_name(piece)}: ({origin[0]}, {origin[1]}) → "
            f"({destination[0]}, {destination[1]})"
        )
        if captured is not None:
            record += f"  ×  {piece_name(captured)}"
        self.emit(record + ".", "move")

        if promote_if_needed(self.board, destination) is not None:
            self.emit(
                f"{'Белая' if piece.color == 'w' else 'Чёрная'} Пешка дошла до края коробки и стала Ферзём!",
                "good",
            )

        # 1. Риск шага в неизвестность.
        if chance is not None:
            percent = round(chance * 100)
            if self.rng.random() < chance:
                self.emit(
                    f"Удача! {piece_name(piece)} остаётся в живых. Шанс выжить: {percent}%.",
                    "good",
                )
            else:
                self.board.remove(destination)
                self.emit(
                    f"Не повезло! {piece_name(piece)} исчезает в пустоте. Шанс выжить: {percent}%.",
                    "bad",
                )
                self._handle_piece_loss(
                    piece,
                    f"{piece_name(piece)} не пережил шаг в пустоту.",
                    "Без Командующего партия тотчас окончена.",
                )
                if self.game_over is None:
                    self._finish_turn()
                return True

        # 2. Мгновенная атака бродяги (только снаружи коробки).
        if not in_box(*destination):
            attacker = attacker_for(self.board, self.wanderers, destination)
            if attacker is not None:
                self.board.remove(destination)
                self.emit(
                    f"{attacker.name} мгновенно замечает цель: {piece_name(piece)} на "
                    f"({destination[0]}, {destination[1]}) — конец.",
                    "bad",
                )
                self._handle_piece_loss(
                    piece,
                    f"{piece_name(piece)} не пережил встречу с бродягой.",
                    "Бродяги не прощают неосторожности за пределами коробки.",
                )
                if self.game_over is None:
                    self._finish_turn()
                return True

        # 3. Испытание Короля: старт, продолжение или сброс при возврате.
        if self.is_player_king(piece):
            if in_box(*destination):
                if self.trial_survived:
                    self.trial_survived = 0
                    self.emit("Король вернулся в коробку — счётчик испытания сброшен до 0/5.", "info")
            elif in_box(*origin):
                self.trial_survived = 0
                self.emit(
                    "Король за коробкой. Начато испытание: 5 проверок, шанс выжить в каждой — 10%.",
                    "gold",
                )

        if self.is_duel:
            self._finish_turn()
        return True

    # ── Снайперский таймер ──────────────────────────────────────────────────
    def advance(self, dt: float) -> None:
        """Продвинуть реальное время партии; каждые 5 секунд — снайперский залп."""
        if self.game_over is not None or dt <= 0:
            return
        self.elapsed += dt
        self.tick_elapsed += dt
        while self.tick_elapsed + 1e-9 >= CHECK_INTERVAL and self.game_over is None:
            self.tick_elapsed -= CHECK_INTERVAL
            if self.tick_elapsed < 1e-9:
                self.tick_elapsed = 0.0
            self.sniper_check()
        if self.tick_elapsed < 0.0:
            self.tick_elapsed = 0.0

    def sniper_check(self) -> None:
        """Один снайперский залп.

        * Король снаружи: ровно 90 % погибнуть; выжил — счётчик +1.
        * Каждая обычная фигура снаружи (включая Ферзя-Командующего): 40 %.
        * Король не получает дополнительный бросок 40 %.
        """
        if self.game_over is not None:
            return
        self.checks += 1

        outside = self.outside_pieces()
        if not outside:
            self._refresh_outcome()
            return

        king_pos = self.royal_king_pos()
        king_shot = False
        if king_pos is not None and not in_box(*king_pos):
            king_shot = True
            king = self.board.get(king_pos)
            if self.rng.random() < KING_KILL_CHANCE:
                self.board.remove(king_pos)
                self.emit(
                    f"Снайперский залп: {piece_name(king)} на ({king_pos[0]}, {king_pos[1]}) — "
                    "мишень поражена.",
                    "bad",
                )
                self._handle_piece_loss(
                    king,
                    f"{piece_name(king)} не пережил удар снайпера.",
                    "Без Командующего партия тотчас окончена.",
                )
                self._refresh_outcome()
                return
            self.trial_survived += 1
            self.emit(
                f"Король пережил проверку {self.trial_survived}/{KING_TRIAL_TARGET}! "
                "Шанс выжить был 10%.",
                "gold",
            )
            if self.trial_survived >= KING_TRIAL_TARGET:
                self._win()
                return

        # Обычные фигуры снаружи. Король-Командующий сюда не входит.
        ordinary = [
            (pos, piece)
            for pos, piece in outside
            if not self.is_player_king(piece) and self.board.get(pos) is piece
        ]
        killed_any = False
        for pos, piece in ordinary:
            if self.rng.random() < SNIPER_KILL_CHANCE:
                self.board.remove(pos)
                killed_any = True
                self.emit(
                    f"Снайперский залп: {piece_name(piece)} на ({pos[0]}, {pos[1]}) — "
                    "мишень поражена.",
                    "bad",
                )
                self._handle_piece_loss(
                    piece,
                    f"{piece_name(piece)} не пережил удар снайпера.",
                    "Без Командующего партия тотчас окончена.",
                )
                if self.game_over is not None:
                    self._refresh_outcome()
                    return

        if not king_shot and not killed_any:
            self.emit("Снайперский залп: все фигуры снаружи уцелели.", "info")
        self._refresh_outcome()

    # ── Итоги партии ────────────────────────────────────────────────────────
    def _other_color(self, color: str) -> str:
        return "b" if color == "w" else "w"

    def _finish_turn(self) -> None:
        """Закончить ход в дуэли: передать очередь и проверить шах/мат."""
        if not self.is_duel or self.game_over is not None:
            return
        if self.turn is not None:
            self.turn = self._other_color(self.turn)
        self._refresh_outcome()

    def _has_any_legal_move(self, color: str) -> bool:
        """Есть ли у стороны ход по правилам её участия в партии.

        Игрок может использовать туман и дальние ходы, а Fairy Stockfish
        ограничена классической доской 8×8 — ровно та позиция, которую она
        получает в FEN.
        """
        if color == self.ai_color:
            return has_any_legal_move(
                self.board, color, self.wanderers, in_box_only=True
            )
        for origin, piece in list(self.board.pieces.items()):
            if piece.color != color:
                continue
            if chess_destinations(
                self.board, origin, self.wanderers, visible_only=True
            ):
                return True
            if is_king(piece) or piece.kind in SLIDERS:
                if chess_destinations(
                    self.board, origin, self.wanderers, visible_only=False, far=True
                ):
                    return True
        return False

    def _refresh_outcome(self) -> None:
        """Объявить мат, ничью или гибель короля после изменения позиции."""
        if self.game_over is not None or not self.is_duel:
            return
        ai_king = find_king(self.board, self.ai_color)
        if ai_king is None:
            self._win_king_fallen(
                None, "Король Fairy Stockfish исчез с доски."
            )
            return
        if self.commander is None or self.board.position_of(self.commander) is None:
            self._lose(
                "Командующий погиб: твой Командующий исчез с доски.",
                "Без Командующего партия тотчас окончена.",
            )
            return
        if not self.king_retired:
            player_king = find_king(self.board, self.player_color)
            if player_king is None:
                self._lose(
                    "Командующий погиб: твой Король исчез с доски.",
                    "Без Командующего партия тотчас окончена.",
                )
                return
        if self.turn is None:
            return
        if self._has_any_legal_move(self.turn):
            return
        in_check = is_in_check(self.board, self.turn, self.wanderers)
        if in_check:
            if self.turn == self.ai_color:
                self._win_checkmate()
            else:
                self._lose_checkmate()
        else:
            self._draw_stalemate()

    def _handle_piece_loss(self, piece: Piece, reason: str, detail: str) -> None:
        """Оформить гибель фигуры от хаоса (не от обычного взятия)."""
        if piece is self.commander:
            self._lose(f"Командующий погиб: {reason}", detail)
            return
        if self.is_duel and is_king(piece):
            if piece.color == self.ai_color:
                self._win_king_fallen(piece, reason)
            elif piece.color == self.player_color and not self.king_retired:
                self._lose(f"Командующий погиб: {reason}", detail)

    def _win(self) -> None:
        if self.game_over is not None:
            return
        self.trial_survived = KING_TRIAL_TARGET
        self.game_over = "victory"
        self.outcome_kind = "trial"
        royal = self.commander if self.commander is not None else (
            self.board.find(self.player_color, "K") or (None, None)
        )[1]
        royal_name = piece_name(royal) if royal is not None else "Король"
        self.outcome_reason = (
            f"{royal_name} пережил 5 из 5 проверок подряд за пределами коробки."
        )
        self.outcome_detail = "Испытание завершено. Хаос отпустил Командующего — автопобеда!"
        self.emit("АВТОПОБЕДА! Король пережил все 5 проверок подряд.", "gold")

    def _win_checkmate(self) -> None:
        if self.game_over is not None:
            return
        self.game_over = "victory"
        self.outcome_kind = "checkmate"
        rival = "Чёрный" if self.ai_color == "b" else "Белый"
        self.outcome_reason = (
            f"Мат! {rival} Король Fairy Stockfish не имеет легальных ходов "
            "и остаётся под шахом."
        )
        self.outcome_detail = "Противоположная сторона разбита на доске 8×8 — это победа."
        self.emit("МАТ! Королю Fairy Stockfish некуда уйти — победа!", "gold")

    def _win_king_fallen(self, piece: Piece | None, reason: str) -> None:
        if self.game_over is not None:
            return
        self.game_over = "victory"
        self.outcome_kind = "king_fallen"
        subject = piece_name(piece) if piece is not None else "Король Fairy Stockfish"
        self.outcome_reason = f"Король соперника погиб: {reason}"
        self.outcome_detail = f"{subject} Fairy Stockfish больше не защищает сторону — победа!"
        self.emit("ПОБЕДА! Король Fairy Stockfish погиб.", "gold")

    def _lose(self, reason: str, detail: str = "") -> None:
        if self.game_over is not None:
            return
        self.game_over = "defeat"
        self.outcome_kind = self.outcome_kind or "commander"
        self.outcome_reason = reason
        self.outcome_detail = detail or "Партия окончена."
        self.emit("Поражение. " + reason, "bad")

    def _lose_checkmate(self) -> None:
        if self.game_over is not None:
            return
        self.game_over = "defeat"
        self.outcome_kind = "checkmate_against"
        rival = "Чёрный" if self.ai_color == "b" else "Белый"
        self.outcome_reason = (
            f"Мат! Твой Король не имеет легальных ходов и остаётся под шахом. "
            f"{rival} сторону ведёт Fairy Stockfish."
        )
        self.outcome_detail = "Соперник объявил мат — партия проиграна."
        self.emit("МАТ! Твой Король разбит — поражение.", "bad")

    def _draw_stalemate(self) -> None:
        if self.game_over is not None:
            return
        self.game_over = "draw"
        self.outcome_kind = "stalemate"
        self.outcome_reason = "Ничья: у стороны нет легальных ходов, но её Король не под шахом."
        self.outcome_detail = "Пат — партия завершена вничью."
        self.emit("Ничья: пат. У стороны нет легальных ходов.", "warn")

    # ── FEN для Fairy Stockfish ─────────────────────────────────────────────
    def engine_fen(self) -> str | None:
        """Позиция на доске 8×8 для UCI-движка или ``None``, если она не шахматная.

        В FEN попадают только фигуры внутри коробки. Если Король игрока ушёл
        в туман или передал власть Ферзю, классическая позиция невозможна —
        тогда Game использует запасной локальный выбор хода. Права на рокировку
        и взятие на проходе не выдаются: это соответствует правилам ch∞ss.
        """
        if not self.is_duel or self.turn not in ("w", "b"):
            return None
        inside = {
            pos: piece for pos, piece in self.board.pieces.items() if in_box(*pos)
        }
        for color in ("w", "b"):
            if sum(1 for p in inside.values() if p.color == color and p.kind == "K") != 1:
                return None
        for (x, y), piece in inside.items():
            if piece.kind == "P" and y in (0, 7):
                return None
        kings = [pos for pos, p in inside.items() if p.kind == "K"]
        if len(kings) == 2 and max(
            abs(kings[0][0] - kings[1][0]), abs(kings[0][1] - kings[1][1])
        ) <= 1:
            return None

        rows: list[str] = []
        for y in range(7, -1, -1):
            empty = 0
            row = ""
            for x in range(8):
                piece = inside.get((x, y))
                if piece is None:
                    empty += 1
                    continue
                if empty:
                    row += str(empty)
                    empty = 0
                row += piece.kind.upper() if piece.color == "w" else piece.kind.lower()
            if empty:
                row += str(empty)
            rows.append(row)
        return "/".join(rows) + f" {self.turn} - - 0 1"

    # ── Сохранение и загрузка ───────────────────────────────────────────────
    def to_dict(self) -> dict:
        """Полный снимок партии, пригодный для JSON (без pygame и путей)."""
        rng_state = self.rng.getstate()
        commander = self.commander_pos()
        return {
            "version": 1,
            "player_color": self.player_color,
            "opponent": self.opponent,
            "turn": self.turn,
            "seed": self.seed,
            "rng_state": [rng_state[0], list(rng_state[1]), rng_state[2]],
            "board": {
                "reveal": self.board.reveal,
                "commander": list(commander) if commander is not None else None,
                "pieces": [
                    {
                        "x": pos[0],
                        "y": pos[1],
                        "kind": piece.kind,
                        "color": piece.color,
                    }
                    for pos, piece in self.board.pieces.items()
                ],
            },
            "wanderers": [
                {"x": pos[0], "y": pos[1], "kind": wanderer.kind}
                for pos, wanderer in self.wanderers.items()
            ],
            "king_retired": self.king_retired,
            "trial_survived": self.trial_survived,
            "elapsed": self.elapsed,
            "tick_elapsed": self.tick_elapsed,
            "checks": self.checks,
            "last_move": list(self.last_move) if self.last_move is not None else None,
            "game_over": self.game_over,
            "outcome_kind": self.outcome_kind,
            "outcome_reason": self.outcome_reason,
            "outcome_detail": self.outcome_detail,
            "events": [
                {"text": event.text, "tone": event.tone, "time": event.time}
                for event in self.events
            ],
        }

    @staticmethod
    def _plain_int(value: object, name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name}: ожидается целое число")
        return value

    @staticmethod
    def _finite_float(value: object, name: str, default: float = 0.0) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name}: ожидается число")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{name}: недопустимое число")
        return number

    @classmethod
    def from_dict(cls, raw: dict) -> "Session":
        """Восстановить партию из снимка :meth:`to_dict`.

        Повреждённые и чужие данные отклоняются через ``ValueError``; вызывающий
        код (SaveStore) трактует это как отсутствие сохранения.
        """
        if not isinstance(raw, dict) or raw.get("version") != 1:
            raise ValueError("Неизвестный формат сохранения")
        player_color = raw.get("player_color")
        opponent = raw.get("opponent")
        if player_color not in ("w", "b") or opponent not in ("human", "stockfish"):
            raise ValueError("Неизвестная сторона или соперник")
        seed = raw.get("seed")
        if isinstance(seed, bool) or (seed is not None and not isinstance(seed, int)):
            raise ValueError("Некорректный seed")

        session = cls(
            seed=seed,
            player_color=player_color,
            opponent=opponent,
            _skip_spawn=True,
        )
        turn = raw.get("turn")
        if opponent == "stockfish":
            if turn not in ("w", "b"):
                raise ValueError("Некорректная очередь хода")
            session.turn = turn
        else:
            session.turn = None

        board_raw = raw.get("board")
        if not isinstance(board_raw, dict):
            raise ValueError("Нет данных доски")
        pieces_raw = board_raw.get("pieces")
        if not isinstance(pieces_raw, list) or len(pieces_raw) > 4096:
            raise ValueError("Некорректный список фигур")
        session.board.pieces.clear()
        for index, entry in enumerate(pieces_raw):
            if not isinstance(entry, dict):
                raise ValueError("Некорректная фигура")
            x = cls._plain_int(entry.get("x"), f"pieces[{index}].x")
            y = cls._plain_int(entry.get("y"), f"pieces[{index}].y")
            kind = entry.get("kind")
            color = entry.get("color")
            if not in_world(x, y) or kind not in "KQRBNP" or color not in ("w", "b"):
                raise ValueError("Фигура вне мира или неизвестного вида")
            if (x, y) in session.board.pieces:
                raise ValueError("Две фигуры на одной клетке")
            session.board.place(x, y, Piece(kind, color))
        reveal = cls._plain_int(board_raw.get("reveal", 0), "board.reveal")
        if reveal < 0:
            raise ValueError("Отрицательная видимость")
        session.board.reveal = min(reveal, 10000)

        commander_raw = board_raw.get("commander")
        if commander_raw is None:
            session.commander = None
        else:
            if (
                not isinstance(commander_raw, (list, tuple))
                or len(commander_raw) != 2
            ):
                raise ValueError("Некорректная клетка Командующего")
            cx = cls._plain_int(commander_raw[0], "commander.x")
            cy = cls._plain_int(commander_raw[1], "commander.y")
            session.commander = session.board.get((cx, cy))

        wanderers_raw = raw.get("wanderers", [])
        if not isinstance(wanderers_raw, list) or len(wanderers_raw) > 1000:
            raise ValueError("Некорректный список бродяг")
        session.wanderers.clear()
        for index, entry in enumerate(wanderers_raw):
            if not isinstance(entry, dict):
                raise ValueError("Некорректный бродяга")
            x = cls._plain_int(entry.get("x"), f"wanderers[{index}].x")
            y = cls._plain_int(entry.get("y"), f"wanderers[{index}].y")
            kind = entry.get("kind")
            if (
                not in_world(x, y)
                or in_box(x, y)
                or kind not in WANDERER_VISION
                or (x, y) in session.wanderers
            ):
                raise ValueError("Бродяга вне мира или неизвестного вида")
            session.wanderers[(x, y)] = Wanderer(kind, (x, y))

        session.king_retired = bool(raw.get("king_retired", False))
        trial = cls._plain_int(raw.get("trial_survived", 0), "trial_survived")
        session.trial_survived = max(0, min(KING_TRIAL_TARGET, trial))
        session.elapsed = max(0.0, cls._finite_float(raw.get("elapsed", 0.0), "elapsed"))
        session.tick_elapsed = max(
            0.0, cls._finite_float(raw.get("tick_elapsed", 0.0), "tick_elapsed")
        )
        session.checks = max(0, cls._plain_int(raw.get("checks", 0), "checks"))

        last_move = raw.get("last_move")
        if last_move is None:
            session.last_move = None
        else:
            if not isinstance(last_move, (list, tuple)) or len(last_move) != 2:
                raise ValueError("Некорректный последний ход")
            cells: list[Coord] = []
            for cell in last_move:
                if not isinstance(cell, (list, tuple)) or len(cell) != 2:
                    raise ValueError("Некорректная клетка последнего хода")
                cells.append((
                    cls._plain_int(cell[0], "last_move.x"),
                    cls._plain_int(cell[1], "last_move.y"),
                ))
            session.last_move = (cells[0], cells[1])

        outcome = raw.get("game_over")
        if outcome not in (None, "victory", "defeat", "draw"):
            raise ValueError("Неизвестный итог партии")
        session.game_over = outcome
        session.outcome_kind = raw.get("outcome_kind", "") if isinstance(raw.get("outcome_kind", ""), str) else ""
        session.outcome_reason = raw.get("outcome_reason", "") if isinstance(raw.get("outcome_reason", ""), str) else ""
        session.outcome_detail = raw.get("outcome_detail", "") if isinstance(raw.get("outcome_detail", ""), str) else ""

        events_raw = raw.get("events", [])
        if not isinstance(events_raw, list):
            raise ValueError("Некорректный журнал")
        session.events.clear()
        for entry in events_raw[-session.MAX_EVENTS:]:
            if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
                continue
            tone = entry.get("tone") if isinstance(entry.get("tone"), str) else "info"
            timestamp = entry.get("time", 0.0)
            if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
                timestamp = 0.0
            session.events.append(LogEntry(entry["text"], tone, float(timestamp)))

        rng_raw = raw.get("rng_state")
        if rng_raw is not None:
            try:
                version, state_values, gauss_next = rng_raw
                if gauss_next is not None:
                    if isinstance(gauss_next, bool) or not isinstance(
                        gauss_next, (int, float)
                    ) or not math.isfinite(float(gauss_next)):
                        raise ValueError("rng.gauss_next")
                    gauss_next = float(gauss_next)
                state = (
                    cls._plain_int(version, "rng.version"),
                    tuple(cls._plain_int(v, "rng.state") for v in state_values),
                    gauss_next,
                )
                session.rng.setstate(state)
            except (TypeError, ValueError, OverflowError):
                raise ValueError("Повреждённое состояние генератора случайности") from None
        return session
