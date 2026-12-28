# -*- mode: python ; coding: utf-8 -*-
"""Сборка переносимой папки ch∞ss с автономными зависимостями (Windows x64).

Запускать из корня проекта:

    .venv-build\\Scripts\\pyinstaller.exe --noconfirm --clean ^
        --distpath dist --workpath build\\pyinstaller packaging\\chchess.spec

PyInstaller создаёт папку dist\\ch∞ss: ch∞ss.exe, _internal с SDL2.dll,
python315.dll и остальными зависимостями, а также ресурсы из assets/.
Установщик упаковывает эту папку целиком, поэтому игре не нужны Python или
отдельно установленные библиотеки. В отличие от onefile-сборки, при запуске
ничего не распаковывается в TEMP. Настройки и сохранения пишутся в
%LOCALAPPDATA%\\ch∞ss (см. app_paths.py).
"""
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "assets"), "assets")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PIL", "tkinter", "unittest", "pytest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ch∞ss",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icon.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ch∞ss",
)
