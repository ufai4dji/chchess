"""Пути к ресурсам и пользовательским данным в исходниках и в EXE.

В обычном запуске из Python всё лежит рядом с ``main.py`` — это прежнее
поведение проекта. В onedir-сборке PyInstaller ресурсы находятся в папке
``_internal`` (``sys._MEIPASS``) только для чтения, поэтому настройки и
сохранение хранятся отдельно, в ``%LOCALAPPDATA%\\ch∞ss``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DATA_DIR_NAME = "ch∞ss"


def is_frozen() -> bool:
    """Запущен ли код из собранного исполняемого файла."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Папка только для чтения с ресурсами собранного приложения."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def user_data_dir() -> Path:
    """Папка для настроек и сохранений, доступная на запись."""
    if not is_frozen():
        return Path(__file__).resolve().parent
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        return Path(base) / APP_DATA_DIR_NAME
    return Path.home() / "AppData" / "Local" / APP_DATA_DIR_NAME
