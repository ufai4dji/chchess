"""Пути ресурсов и пользовательских данных для исходников и frozen-сборки."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import app_paths

ROOT = Path(__file__).resolve().parents[1]


class AppPathsTests(unittest.TestCase):
    def test_source_run_keeps_resources_and_data_next_to_main(self):
        self.assertFalse(app_paths.is_frozen())
        self.assertEqual(app_paths.bundle_dir(), ROOT)
        self.assertEqual(app_paths.user_data_dir(), ROOT)

    def test_frozen_run_reads_meipass_but_writes_to_localappdata(self):
        # Пути виртуальные: проверяем только вычисление, ничего не создаём.
        base = ROOT / "tests" / ".virtual-appdata"
        meipass = ROOT / "tests" / ".virtual-meipass"
        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "_MEIPASS", str(meipass), create=True),
            mock.patch.dict(os.environ, {"LOCALAPPDATA": str(base)}),
        ):
            self.assertTrue(app_paths.is_frozen())
            self.assertEqual(app_paths.bundle_dir(), meipass)
            self.assertEqual(app_paths.user_data_dir(), base / "ch∞ss")
            self.assertNotEqual(app_paths.bundle_dir(), app_paths.user_data_dir())

    def test_frozen_run_uses_roaming_appdata_as_fallback(self):
        base = ROOT / "tests" / ".virtual-roaming"
        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "_MEIPASS", str(base / "extracted"), create=True),
            mock.patch.dict(os.environ, {"LOCALAPPDATA": "", "APPDATA": str(base)}),
        ):
            self.assertEqual(app_paths.user_data_dir(), base / "ch∞ss")


if __name__ == "__main__":
    unittest.main()
