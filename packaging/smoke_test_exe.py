"""Проверка переносимой сборки ch∞ss «как у пользователя» (только Windows).

Сначала соберите папку dist\\ch∞ss скриптом packaging\\build_exe.ps1, затем:

    .venv-build\\Scripts\\python.exe packaging\\smoke_test_exe.py ^
        --exe dist\\ch∞ss\\ch∞ss.exe

Скрипт копирует всю папку приложения (EXE и _internal) во временный каталог,
запускает его с отдельным LOCALAPPDATA и без доступа к исходникам, открывает
выбор стороны, выбирает чёрных и ждёт первый ход встроенной Fairy Stockfish.
Успех — окно игры работает, сохранение создано в пользовательской папке,
движок запущен из скопированной сборки.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE_NAME = "ch" + chr(0x221E) + "ss.exe"
TITLE = "ch" + chr(0x221E) + "ss"
ENGINE_NAME = "fairy-stockfish_x86-64-modern.exe"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_CLOSE = 0x0010
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
VK_RETURN = 0x0D
VK_HOME = 0x24
VK_TAB = 0x09
TH32CS_SNAPPROCESS = 0x00000002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]


def _processes() -> dict[int, tuple[int, str]]:
    """PID -> (родительский PID, имя EXE) для всех процессов."""
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    result: dict[int, tuple[int, str]] = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            result[int(entry.th32ProcessID)] = (int(entry.th32ParentProcessID), str(entry.szExeFile))
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return result


def _descendants(root_pid: int) -> list[tuple[int, str]]:
    table = _processes()
    known = {root_pid}
    found: list[tuple[int, str]] = []
    changed = True
    while changed:
        changed = False
        for pid, (parent, name) in table.items():
            if parent in known and pid not in known:
                known.add(pid)
                found.append((pid, name))
                changed = True
    return found


def _image_path(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _windows(pid: int) -> list[tuple[int, str, bool]]:
    found: list[tuple[int, str, bool]] = []

    def callback(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            length = user32.GetWindowTextLengthW(hwnd)
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            found.append((int(hwnd), title.value, bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found


def _find_game_window(process: subprocess.Popen, timeout: float) -> tuple[int, int]:
    deadline = time.monotonic() + timeout
    seen: list[tuple[int, str, bool]] = []
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError(f"EXE завершился до появления окна, код {process.returncode}")
        seen = []
        for pid, name in _descendants(process.pid) + [(process.pid, EXE_NAME)]:
            if name.lower() != EXE_NAME.lower():
                continue
            for hwnd, title, visible in _windows(pid):
                seen.append((pid, title, visible))
                if visible and title == TITLE:
                    return hwnd, pid
        time.sleep(0.2)
    raise AssertionError(f"Окно {TITLE!r} не появилось за {timeout} с; окна: {seen!r}")


def _press(hwnd: int, vk: int) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    down = 1 | (scan << 16)
    up = down | (1 << 30) | (1 << 31)
    if not user32.PostMessageW(hwnd, WM_KEYDOWN, vk, down):
        raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.08)
    if not user32.PostMessageW(hwnd, WM_KEYUP, vk, up):
        raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.18)


def _click(hwnd: int, x: int, y: int) -> None:
    """Клик в клиентских координатах окна через сообщения WinAPI."""
    position = (y << 16) | (x & 0xFFFF)
    user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, position)
    time.sleep(0.08)
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, position)
    time.sleep(0.08)
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, position)
    time.sleep(0.25)


def _screenshot(path: Path, hwnd: int) -> bool:
    try:
        from PIL import ImageGrab

        path.parent.mkdir(parents=True, exist_ok=True)
        image = ImageGrab.grab(window=hwnd)
        image.save(path)
        return True
    except Exception as exc:  # снимок — диагностика, а не обязательный шаг
        print(f"screenshot skipped: {type(exc).__name__}: {exc}")
        return False


def _wait_save(path: Path, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    last: dict | None = None
    while time.monotonic() < deadline:
        try:
            last = json.loads(path.read_text(encoding="utf-8"))
            if last.get("player_color") == "b" and last.get("board", {}).get("reveal", 0) >= 1:
                return last
        except (OSError, ValueError):
            pass
        time.sleep(0.15)
    brief = None
    if isinstance(last, dict):
        brief = {
            "player_color": last.get("player_color"),
            "turn": last.get("turn"),
            "reveal": last.get("board", {}).get("reveal"),
            "last_move": last.get("last_move"),
        }
    raise AssertionError(f"Ход Fairy Stockfish не появился в сохранении: {brief!r}")


def _terminate_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    subprocess.run(
        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def run(work_dir: Path, exe: Path, screenshots: Path | None, keep: bool) -> dict:
    if work_dir.exists():
        shutil.rmtree(work_dir)
    test_home = work_dir / "portable"
    test_home.mkdir(parents=True)
    local_appdata = work_dir / "appdata"
    local_appdata.mkdir()
    test_temp = work_dir / "temp"
    test_temp.mkdir()

    copied_exe = test_home / exe.name
    if (exe.parent / "_internal").is_dir():
        # Onedir-сборка: переносим EXE вместе со всеми зависимостями.
        shutil.copytree(exe.parent, test_home, dirs_exist_ok=True)
    else:
        raise AssertionError(
            "Ожидается onedir-сборка: рядом с EXE нет папки _internal. "
            "Соберите её через packaging\\build_exe.ps1."
        )
    env = os.environ.copy()
    for name in ("FAIRY_STOCKFISH_PATH", "PYTHONPATH", "PYTHONHOME"):
        env.pop(name, None)
    env.update(LOCALAPPDATA=str(local_appdata), TEMP=str(test_temp), TMP=str(test_temp))

    process = subprocess.Popen([str(copied_exe)], cwd=str(test_home), env=env)
    report: dict[str, object] = {}
    try:
        started = time.monotonic()
        hwnd, window_pid = _find_game_window(process, timeout=35)
        report["window_wait_s"] = round(time.monotonic() - started, 2)
        report["window_title"] = TITLE
        report["window_pid"] = window_pid
        time.sleep(1.0)
        if screenshots:
            _screenshot(screenshots / "exe-01-menu.png", hwnd)

        # Курсор мыши при появлении окна может навести фокус на другую кнопку,
        # поэтому сначала принудительно выбираем START (Home), затем Enter.
        _press(hwnd, VK_HOME)
        _press(hwnd, VK_RETURN)
        time.sleep(0.8)
        if screenshots:
            _screenshot(screenshots / "exe-02-side-select.png", hwnd)
        # На экране выбора стороны Home выбирает «БЕЛЫЕ», Tab переводит фокус
        # на «ЧЁРНЫЕ», Enter подтверждает. Это не зависит от позиции курсора.
        _press(hwnd, VK_HOME)
        _press(hwnd, VK_TAB)
        _press(hwnd, VK_RETURN)

        save_path = local_appdata / TITLE / "savegame.json"
        saved = _wait_save(save_path, timeout=15)
        report["savegame"] = str(save_path.relative_to(work_dir))
        report["saved_turn"] = saved.get("turn")
        report["saved_player_color"] = saved.get("player_color")
        report["saved_opponent"] = saved.get("opponent")
        report["saved_revealed_squares"] = saved["board"]["reveal"]
        report["last_move"] = saved.get("last_move")

        engine: tuple[int, str, str] | None = None
        for _ in range(20):
            for pid, name in _descendants(process.pid):
                if name.lower() == ENGINE_NAME:
                    engine = (pid, name, _image_path(pid))
                    break
            if engine:
                break
            time.sleep(0.1)
        if not engine:
            raise AssertionError("Процесс встроенной Fairy Stockfish не найден среди потомков EXE")
        report["engine_pid"] = engine[0]
        report["engine_path"] = engine[2]
        engine_path = Path(engine[2]).resolve()
        if not engine_path.is_relative_to(work_dir.resolve()):
            raise AssertionError(f"Движок запущен не из скопированной сборки: {engine[2]}")

        time.sleep(0.8)
        if screenshots:
            _screenshot(screenshots / "exe-03-game-black.png", hwnd)

        assert saved.get("opponent") == "stockfish", saved.get("opponent")
        assert saved.get("turn") == "b", saved.get("turn")
        assert saved.get("last_move") is not None

        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        process.wait(timeout=15)
        report["exit_code"] = process.returncode
        if process.returncode != 0:
            raise AssertionError(f"EXE завершился с кодом {process.returncode}")

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            alive = [pid for pid, name in _processes().items() if pid == engine[0]]
            if not alive:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("Движок не завершился вместе с игрой")
        report["passed"] = True
        return report
    finally:
        _terminate_tree(process)
        if not keep:
            shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "dist" / TITLE / EXE_NAME)
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build" / "smoke-exe")
    parser.add_argument("--screenshots", type=Path, default=None)
    parser.add_argument("--keep", action="store_true", help="не удалять временную папку")
    args = parser.parse_args()
    report = run(args.work_dir.resolve(), args.exe.resolve(), args.screenshots, args.keep)
    # ASCII-экранирование не зависит от кодовой страницы консоли Windows.
    print(json.dumps(report, ensure_ascii=True, indent=2))
    print("SMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
