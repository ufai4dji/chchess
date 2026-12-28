"""Мост между ch∞ss и Fairy Stockfish по протоколу UCI.

Движок получает FEN классической позиции 8×8 и возвращает ход в UCI-нотации
(например, ``e7e5``). Все правила ch∞ss — очередь хода, шах/мат, туман,
бродяги и таймер — остаются в :class:`chaos.Session`; движок лишь выбирает
лучший ход своей стороны. Если позицию нельзя выразить в FEN (например,
Король игрока ушёл в туман), вызывающий код использует запасной выбор хода.
"""
from __future__ import annotations

import hashlib
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from app_paths import bundle_dir
from board import Coord

ROOT = bundle_dir()
ENGINE_DIR = ROOT / "assets" / "engine"
WINDOWS_ENGINE = ENGINE_DIR / "fairy-stockfish_x86-64-modern.exe"


class EngineError(RuntimeError):
    """Базовая ошибка интеграции с Fairy Stockfish."""


class EngineUnavailable(EngineError):
    """Движок не найден, не запустился или не ответил вовремя."""


_UCI_MOVE_RE = re.compile(r"^([a-h][1-8])([a-h][1-8])[qrbn]?$", re.IGNORECASE)


def parse_uci_move(move: str) -> tuple[Coord, Coord] | None:
    """Перевести ``e2e4`` в координаты ch∞ss ``((4, 1), (4, 3))``."""
    if not isinstance(move, str):
        return None
    match = _UCI_MOVE_RE.fullmatch(move.strip())
    if match is None:
        return None
    origin_s, destination_s = match.groups()
    origin = (ord(origin_s[0].lower()) - ord("a"), int(origin_s[1]) - 1)
    destination = (
        ord(destination_s[0].lower()) - ord("a"),
        int(destination_s[1]) - 1,
    )
    return origin, destination


def _default_engine_path() -> Path | None:
    override = os.environ.get("FAIRY_STOCKFISH_PATH")
    if override:
        path = Path(override)
        return path if path.is_file() else None
    if os.name == "nt":
        return WINDOWS_ENGINE if WINDOWS_ENGINE.is_file() else None
    # На Linux/macOS пользователь может положить совместимый бинарник рядом
    # или указать переменную окружения FAIRY_STOCKFISH_PATH.
    for name in ("fairy-stockfish-largeboard_x86-64-modern", "fairy-stockfish_x86-64-modern", "fairy-stockfish"):
        candidate = ENGINE_DIR / name
        if candidate.is_file():
            return candidate
    located = shutil.which("fairy-stockfish")
    return Path(located) if located else None


class FairyStockfish:
    """Один UCI-процесс Fairy Stockfish с ленивым запуском.

    ``choose_move`` можно вызывать на каждом ходу стороны движка. Процесс
    переиспользуется, а позиция каждый раз задаётся целиком через FEN, поэтому
    сохранение/загрузка партии не требует сохранять состояние движка.
    """

    def __init__(
        self,
        path: str | os.PathLike | None = None,
        *,
        movetime_ms: int = 240,
        multipv: int = 4,
        handshake_timeout: float = 10.0,
        move_timeout: float = 8.0,
    ) -> None:
        self.path = Path(path) if path is not None else _default_engine_path()
        self.movetime_ms = max(30, int(movetime_ms))
        self.multipv = max(1, int(multipv))
        self.handshake_timeout = handshake_timeout
        self.move_timeout = move_timeout
        self._process: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._lock = threading.Lock()
        self.last_error: str | None = None
        self.last_candidates: list[str] = []
        self.name: str | None = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _start(self) -> None:
        if self.running:
            return
        if self.path is None or not Path(self.path).is_file():
            raise EngineUnavailable(
                "Fairy Stockfish не найден. Положите бинарник в assets/engine "
                "или задайте FAIRY_STOCKFISH_PATH."
            )
        self.close()
        self._lines = queue.Queue()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            process = subprocess.Popen(
                [str(self.path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise EngineUnavailable(f"Не удалось запустить Fairy Stockfish: {exc}") from exc
        self._process = process
        self._reader = threading.Thread(
            target=self._read_output,
            args=(process, self._lines),
            name="fairy-stockfish-reader",
            daemon=True,
        )
        self._reader.start()
        try:
            self._send("uci")
            self._wait_for(lambda line: line.strip() == "uciok", self.handshake_timeout)
            self._send("setoption name UCI_Variant value chess")
            self._send(f"setoption name Threads value 1")
            self._send("setoption name Hash value 64")
            self._send(f"setoption name MultiPV value {self.multipv}")
            self._send("isready")
            self._wait_for(lambda line: line.strip() == "readyok", self.handshake_timeout)
        except Exception as exc:
            self.close()
            if isinstance(exc, EngineUnavailable):
                raise
            raise EngineUnavailable(f"Fairy Stockfish не прошёл UCI-инициализацию: {exc}") from exc

    @staticmethod
    def _read_output(process: subprocess.Popen[str], lines: "queue.Queue[str | None]") -> None:
        try:
            stream = process.stdout
            if stream is None:
                return
            for line in stream:
                lines.put(line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            lines.put(None)

    def _send(self, command: str) -> None:
        process = self._process
        if process is None or process.poll() is not None or process.stdin is None:
            raise EngineUnavailable("Процесс Fairy Stockfish завершился.")
        try:
            process.stdin.write(command + "\n")
            process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise EngineUnavailable(f"Не удалось отправить команду движку: {exc}") from exc

    def _wait_for(
        self,
        predicate,
        timeout: float,
        *,
        collected: list[str] | None = None,
    ) -> str:
        deadline = time.monotonic() + max(0.01, timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise EngineUnavailable("Fairy Stockfish не ответил вовремя.")
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                raise EngineUnavailable("Fairy Stockfish не ответил вовремя.") from None
            if line is None:
                raise EngineUnavailable("Fairy Stockfish неожиданно завершил работу.")
            if collected is not None:
                collected.append(line)
            if predicate(line):
                return line

    def best_moves(self, fen: str) -> list[str]:
        """Вернуть до ``multipv`` лучших UCI-ходов, сначала самый сильный.

        Несколько вариантов нужны, чтобы отбросить ход, который нелегален по
правилам ch∞ss (например, из-за фигуры игрока вне доски 8×8).
        """
        with self._lock:
            try:
                self._start()
                self._send(f"position fen {fen}")
                self._send(f"go movetime {self.movetime_ms}")
                collected: list[str] = []
                best_line = self._wait_for(
                    lambda line: line.startswith("bestmove"),
                    self.move_timeout,
                    collected=collected,
                )
            except EngineUnavailable as exc:
                self.last_error = str(exc)
                self._restart_after_failure()
                raise

        pv_by_rank: dict[int, str] = {}
        for line in collected:
            if not line.startswith("info ") or " pv " not in line:
                continue
            tokens = line.split()
            try:
                rank = int(tokens[tokens.index("multipv") + 1])
                move = tokens[tokens.index("pv") + 1]
            except (ValueError, IndexError):
                continue
            if _UCI_MOVE_RE.fullmatch(move):
                if 1 <= rank <= self.multipv:
                    pv_by_rank[rank] = move
        candidates = [pv_by_rank[rank] for rank in sorted(pv_by_rank)]
        parts = best_line.split()
        if len(parts) >= 2 and parts[1] != "(none)" and _UCI_MOVE_RE.fullmatch(parts[1]):
            if parts[1] not in candidates:
                candidates.insert(0, parts[1])
        self.last_candidates = candidates
        return candidates

    def _restart_after_failure(self) -> None:
        """Убить зависший/упавший процесс, чтобы следующий ход начал заново."""
        process = self._process
        self._process = None
        self._reader = None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=1.0)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            if process.stdout is not None:
                process.stdout.close()
        except OSError:
            pass

    def choose_move(self, session) -> tuple[Coord, Coord] | None:
        """Спросить движок о ходе стороны Fairy Stockfish."""
        if not getattr(session, "is_ai_turn", False):
            return None
        fen = session.engine_fen()
        if fen is None:
            return None
        candidates = self.best_moves(fen)
        for candidate in candidates:
            parsed = parse_uci_move(candidate)
            if parsed is None:
                continue
            origin, destination = parsed
            if session.is_ai_move_legal(origin, destination):
                return parsed
        return None

    def close(self) -> None:
        process = self._process
        self._process = None
        self._reader = None
        if process is None:
            return
        try:
            if process.poll() is None and process.stdin is not None:
                process.stdin.write("quit\n")
                process.stdin.flush()
                process.wait(timeout=1.5)
        except (OSError, ValueError, subprocess.SubprocessError):
            if process.poll() is None:
                try:
                    process.kill()
                    process.wait(timeout=1.0)
                except (OSError, subprocess.SubprocessError):
                    pass
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            if process.stdout is not None:
                process.stdout.close()
        except OSError:
            pass


def fallback_ai_move(session) -> tuple[Coord, Coord] | None:
    """Локальный запасной выбор хода, если Fairy Stockfish недоступна.

    Это не подмена движка «втихую»: Game показывает уведомление, а сам выбор
    остаётся детерминированным, легальным и только для клеток 0..7. Простые
    предпочтения — взять подороже, превратить пешку, занять центр.
    """
    moves = session.legal_ai_moves()
    if not moves:
        return None
    values = {"P": 100, "N": 320, "B": 330, "R": 500, "Q": 900, "K": 10000}

    def score(move: tuple[Coord, Coord]) -> tuple[float, str]:
        origin, destination = move
        piece = session.board.get(origin)
        target = session.board.get(destination)
        value = 0.0
        if target is not None:
            value += values.get(target.kind, 0) * 2
        if piece is not None and piece.kind == "P" and destination[1] in (0, 7):
            value += 850
        if piece is not None and piece.kind in "NBRQ":
            center = 7 - abs(destination[0] - 3.5) - abs(destination[1] - 3.5)
            value += center
        digest = hashlib.sha1(
            f"{session.plies}:{origin}:{destination}:{len(session.board.pieces)}".encode()
        ).digest()
        return value, digest.hex()

    return max(moves, key=score)
