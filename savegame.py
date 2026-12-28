"""Автосохранение незавершённой (или выигранной) партии ch∞ss.

Проигранная партия не сохраняется: при поражении файл удаляется. Сохранение
атомарное (временный файл + ``os.replace``), а любое повреждение читается как
отсутствие сохранения и не роняет игру.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from app_paths import user_data_dir
from chaos import Session

DEFAULT_SAVE_PATH = user_data_dir() / "savegame.json"
SAVE_VERSION = 1


def format_elapsed(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class SaveStore:
    """Файловое хранилище одной партии."""

    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else DEFAULT_SAVE_PATH

    def exists(self) -> bool:
        return self.path.is_file()

    def save(self, session: Session) -> bool:
        """Сохранить партию, кроме проигранной. При поражении файл удаляется."""
        if session.game_over == "defeat":
            self.delete()
            return False
        payload = session.to_dict()
        payload["version"] = SAVE_VERSION
        temp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temp, self.path)
            return True
        except OSError:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def load(self) -> Session | None:
        """Прочитать партию; ``None`` при отсутствии, поражении или поломке."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("version") != SAVE_VERSION:
                return None
            session = Session.from_dict(raw)
        except (OSError, ValueError, TypeError, KeyError):
            return None
        if session.game_over == "defeat":
            return None
        return session

    def summary(self) -> dict | None:
        """Короткое описание сохранения для экрана выбора стороны."""
        session = self.load()
        if session is None:
            return None
        return {
            "player_color": session.player_color,
            "opponent": session.opponent,
            # «Ходы» в интерфейсе — полные ходы (белые + чёрные), а не полуходы.
            "moves": session.moves,
            "plies": session.plies,
            "elapsed": session.elapsed,
            "game_over": session.game_over,
            "outcome_kind": session.outcome_kind,
        }

    def delete(self) -> bool:
        """Удалить файл сохранения; ``True`` — файла больше нет."""
        try:
            self.path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
