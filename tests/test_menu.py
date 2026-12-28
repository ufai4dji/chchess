"""Headless-тесты главного меню ch∞ss (SDL dummy).

Запуск из корня проекта:
    python -m unittest tests.test_menu -v
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import main as game_main  # noqa: E402
from menu import PREFERENCE_OPTIONS, Preferences  # noqa: E402
from settings import DEFAULT_MUSIC_VOLUME, DEFAULT_SFX_VOLUME, VOLUME_STEP  # noqa: E402


def key_event(key, mod=0):
    return pygame.event.Event(pygame.KEYDOWN, key=key, unicode="", mod=mod)


def down(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=(int(pos[0]), int(pos[1])))


def up(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, button=button, pos=(int(pos[0]), int(pos[1])))


def motion(pos):
    return pygame.event.Event(
        pygame.MOUSEMOTION, pos=(int(pos[0]), int(pos[1])), rel=(0, 0), buttons=(0, 0, 0)
    )


def click(game, pos):
    game.handle_event(down(pos))
    game.handle_event(up(pos))


def quiet_mouse():
    try:
        pygame.mouse.set_pos((900, 300))
    except pygame.error:
        pass


@contextmanager
def workspace_temp_dir():
    """Обычная временная папка внутри проекта.

    Не используем ``TemporaryDirectory``: на Windows он меняет ACL каталога
    на 0o700, что в ограниченном окружении может запретить запись файлов.
    """
    path = ROOT / "tests" / f".tmp-menu-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class MenuUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_manager = workspace_temp_dir()
        cls.tmp_path = cls.tmp_manager.__enter__()
        cls.pref_path = cls.tmp_path / "preferences.json"
        cls.save_path = cls.tmp_path / "savegame.json"
        cls.game = game_main.Game(
            seed=2, preferences_path=cls.pref_path, save_path=cls.save_path
        )

    @classmethod
    def tearDownClass(cls):
        pygame.quit()
        cls.tmp_manager.__exit__(None, None, None)

    def setUp(self):
        g = self.game
        g.running = True
        g.seed = 2
        g.preferences.show_hints = True
        g.preferences.animations = True
        g.preferences.show_fps = False
        g.preferences.music_volume = DEFAULT_MUSIC_VOLUME
        g.preferences.sfx_volume = DEFAULT_SFX_VOLUME
        if self.pref_path.exists():
            self.pref_path.unlink()
        if self.save_path.exists():
            self.save_path.unlink()
        g.anim_time = 0.0
        g.new_game()
        g.show_menu()
        quiet_mouse()
        pygame.event.clear()
        g.render()

    def button(self, key):
        return self.game.menu._buttons_by_key[key]

    # ── Композиция и исходное состояние ─────────────────────────────────────
    def test_menu_uses_background_and_all_three_supplied_button_images(self):
        g = self.game
        self.assertEqual(g.scene, "menu")
        self.assertFalse(g.menu.settings_open)
        self.assertEqual(g.menu.background.get_size(), (1100, 800))
        self.assertEqual([b.key for b in g.menu.buttons], ["start", "settings", "exit"])
        # Места взяты из самих PNG: прозрачные поля не сдвигают интерактивные зоны.
        self.assertEqual(self.button("start").rect, pygame.Rect(17, 294, 377, 97))
        self.assertEqual(self.button("settings").rect, pygame.Rect(0, 423, 403, 121))
        self.assertEqual(self.button("exit").rect, pygame.Rect(9, 595, 353, 102))
        for button in g.menu.buttons:
            self.assertGreater(button.image.get_bounding_rect(min_alpha=1).w, 300)
            self.assertGreater(button.image.get_bounding_rect(min_alpha=1).h, 80)
            self.assertTrue(button.hit_rect.collidepoint(button.rect.center))
        # Кнопки не перехватывают клики друг друга.
        self.assertFalse(self.button("start").rect.colliderect(self.button("settings").rect))
        self.assertFalse(self.button("settings").rect.colliderect(self.button("exit").rect))

    def test_start_screen_renders_without_game_timer_running(self):
        g = self.game
        g.render()
        # START выбран по умолчанию — это видимая точка входа для клавиатуры.
        self.assertEqual(g.menu.focus_key, "start")
        before = g.session.elapsed
        g._advance(0.2)
        self.assertEqual(g.session.elapsed, before)
        self.assertEqual(g.scene, "menu")

    # ── Мышь ────────────────────────────────────────────────────────────────
    def test_start_click_presses_then_starts_new_game(self):
        g = self.game
        center = self.button("start").rect.center
        g.handle_event(down(center))
        self.assertEqual(g.scene, "menu")
        self.assertEqual(g.menu.pressed_key, "start")
        g.render()
        pressed_frame = pygame.image.tobytes(g.screen, "RGB")
        g.handle_event(up(center))
        self.assertEqual(g.scene, "side_select")
        self.assertIsNone(g.menu.pressed_key)
        g.render()
        self.assertNotEqual(pressed_frame, pygame.image.tobytes(g.screen, "RGB"))
        # START открывает выбор стороны; Enter на белых начинает дуэль.
        self.assertEqual(g.side_select.focus_key, "w")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.opponent, "stockfish")
        self.assertEqual(g.session.player_color, "w")
        self.assertFalse(g.paused)
        self.assertEqual(g.session.plies, 0)
        self.assertEqual(len(g.session.board.pieces), 32)
        self.assertTrue(self.save_path.exists())
        g.render()

    def test_click_is_cancelled_when_release_moves_to_another_button(self):
        g = self.game
        g.handle_event(down(self.button("settings").rect.center))
        g.handle_event(motion(self.button("exit").rect.center))
        g.handle_event(up(self.button("exit").rect.center))
        self.assertEqual(g.scene, "menu")
        self.assertFalse(g.menu.settings_open)
        self.assertTrue(g.running)
        self.assertEqual(g.menu.focus_key, "exit")
        self.assertIsNone(g.menu.pressed_key)

    def test_exit_button_stops_the_game(self):
        g = self.game
        g.running = True
        click(g, self.button("exit").rect.center)
        self.assertFalse(g.running)
        self.assertEqual(g.scene, "menu")

    def test_hover_moves_focus_and_changes_the_rendered_button(self):
        g = self.game
        g.menu.update(0.15)
        g.render()
        start_focused = pygame.image.tobytes(g.screen, "RGB")
        g.handle_event(motion(self.button("exit").rect.center))
        self.assertEqual(g.menu.focus_key, "exit")
        g.render()
        self.assertNotEqual(start_focused, pygame.image.tobytes(g.screen, "RGB"))
        # Уход курсора за пределы кнопок не сбрасывает выбор пользователя.
        g.handle_event(motion((600, 100)))
        self.assertEqual(g.menu.focus_key, "exit")

    # ── Клавиатура главного меню ────────────────────────────────────────────
    def test_keyboard_navigation_wraps_and_activates_start(self):
        g = self.game
        self.assertEqual(g.menu.focus_key, "start")
        g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.focus_key, "settings")
        g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.focus_key, "exit")
        g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.focus_key, "start")
        g.handle_event(key_event(pygame.K_UP))
        self.assertEqual(g.menu.focus_key, "exit")
        g.handle_event(key_event(pygame.K_HOME))
        self.assertEqual(g.menu.focus_key, "start")
        g.handle_event(key_event(pygame.K_END))
        self.assertEqual(g.menu.focus_key, "exit")
        g.handle_event(key_event(pygame.K_TAB))
        self.assertEqual(g.menu.focus_key, "start")
        g.handle_event(key_event(pygame.K_TAB, pygame.KMOD_SHIFT))
        self.assertEqual(g.menu.focus_key, "exit")
        g.handle_event(key_event(pygame.K_HOME))
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "side_select")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertEqual(g.session.plies, 0)

    def test_keyboard_can_exit(self):
        g = self.game
        g.handle_event(key_event(pygame.K_END))
        g.handle_event(key_event(pygame.K_SPACE))
        self.assertFalse(g.running)

    # ── Окно настроек: открытие, закрытие, переключатели ────────────────────
    def test_settings_button_opens_modal_and_escape_returns_to_menu(self):
        g = self.game
        click(g, self.button("settings").rect.center)
        self.assertEqual(g.scene, "menu")
        self.assertTrue(g.menu.settings_open)
        self.assertEqual(g.menu.panel_focus, 0)
        g.render()
        g.handle_event(key_event(pygame.K_ESCAPE))
        self.assertFalse(g.menu.settings_open)
        self.assertEqual(g.menu.focus_key, "settings")
        self.assertEqual(g.scene, "menu")
        # Enter на той же кнопке снова открывает настройки, а не начинает партию.
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertTrue(g.menu.settings_open)
        self.assertEqual(g.scene, "menu")

    def test_settings_back_button_closes_modal(self):
        g = self.game
        g.menu.open_settings()
        click(g, g.menu.back_rect.center)
        self.assertFalse(g.menu.settings_open)
        self.assertEqual(g.menu.focus_key, "settings")
        self.assertEqual(g.scene, "menu")
        g.render()

    def test_keyboard_toggles_preferences_and_persists_them(self):
        g = self.game
        g.handle_event(key_event(pygame.K_DOWN))
        g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.focus_key, "exit")
        # Настройки открываем с клавиатуры: вверх до settings и Enter.
        g.handle_event(key_event(pygame.K_UP))
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertTrue(g.menu.settings_open)
        self.assertTrue(g.preferences.show_hints)

        g.handle_event(key_event(pygame.K_RETURN))
        self.assertFalse(g.preferences.show_hints)
        self.assertTrue(self.pref_path.exists())
        saved = json.loads(self.pref_path.read_text(encoding="utf-8"))
        self.assertFalse(saved["show_hints"])

        g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.panel_focus, 1)
        g.handle_event(key_event(pygame.K_LEFT))
        self.assertFalse(g.preferences.animations)
        g.handle_event(key_event(pygame.K_RIGHT))
        self.assertTrue(g.preferences.animations)
        g.handle_event(key_event(pygame.K_DOWN))
        g.handle_event(key_event(pygame.K_SPACE))
        self.assertTrue(g.preferences.show_fps)

        loaded = Preferences.load(self.pref_path)
        self.assertFalse(loaded.show_hints)
        self.assertTrue(loaded.animations)
        self.assertTrue(loaded.show_fps)
        g.render()
        g.handle_event(key_event(pygame.K_ESCAPE))
        self.assertFalse(g.menu.settings_open)

    def test_mouse_toggles_rows_and_back_returns_focus_to_settings_button(self):
        g = self.game
        click(g, self.button("settings").rect.center)
        g.handle_event(motion(g.menu.row_rects[2].center))
        self.assertEqual(g.menu.panel_focus, 2)
        click(g, g.menu.row_rects[2].center)
        self.assertTrue(g.preferences.show_fps)
        click(g, g.menu.row_rects[2].center)
        self.assertFalse(g.preferences.show_fps)
        g.handle_event(motion(g.menu.reset_rect.center))
        self.assertEqual(g.menu.panel_focus, len(PREFERENCE_OPTIONS))
        g.handle_event(motion(g.menu.back_rect.center))
        self.assertEqual(g.menu.panel_focus, len(PREFERENCE_OPTIONS) + 1)
        click(g, g.menu.back_rect.center)
        self.assertFalse(g.menu.settings_open)
        self.assertEqual(g.menu.focus_key, "settings")

    def test_reset_button_restores_defaults_and_keeps_settings_open(self):
        g = self.game
        g.preferences.show_hints = False
        g.preferences.animations = False
        g.preferences.show_fps = True
        g.preferences.music_volume = 0.1
        g.preferences.sfx_volume = 0.2
        g.preferences.save()
        g.menu.open_settings()
        g.handle_event(key_event(pygame.K_END))
        self.assertEqual(g.menu.panel_focus, len(PREFERENCE_OPTIONS) + 1)
        g.handle_event(key_event(pygame.K_UP))
        self.assertEqual(g.menu.panel_focus, len(PREFERENCE_OPTIONS))
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertTrue(g.preferences.show_hints)
        self.assertTrue(g.preferences.animations)
        self.assertFalse(g.preferences.show_fps)
        self.assertEqual(g.preferences.music_volume, DEFAULT_MUSIC_VOLUME)
        self.assertEqual(g.preferences.sfx_volume, DEFAULT_SFX_VOLUME)
        self.assertEqual(g.audio.music_volume, DEFAULT_MUSIC_VOLUME)
        self.assertEqual(g.audio.sfx_volume, DEFAULT_SFX_VOLUME)
        self.assertTrue(g.menu.settings_open)
        loaded = Preferences.load(self.pref_path)
        self.assertFalse(loaded.show_fps)
        self.assertEqual(loaded.music_volume, DEFAULT_MUSIC_VOLUME)
        self.assertEqual(loaded.sfx_volume, DEFAULT_SFX_VOLUME)
        g.render()

    def test_settings_gameplay_hotkeys_are_not_handled_by_game(self):
        g = self.game
        g.menu.open_settings()
        g.handle_event(key_event(pygame.K_p))
        self.assertEqual(g.scene, "menu")
        self.assertFalse(g.paused)
        g.handle_event(key_event(pygame.K_m))
        self.assertEqual(g.scene, "menu")
        self.assertTrue(g.menu.settings_open)

    # ── Громкость: клавиатура, мышь и сохранение ────────────────────────────
    def test_volume_sliders_keyboard_steps_persist_and_update_audio(self):
        g = self.game
        g.menu.open_settings()
        for _ in range(3):
            g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.panel_focus, 3)
        self.assertAlmostEqual(g.preferences.music_volume, DEFAULT_MUSIC_VOLUME)

        g.handle_event(key_event(pygame.K_LEFT))
        self.assertAlmostEqual(g.preferences.music_volume, DEFAULT_MUSIC_VOLUME - VOLUME_STEP)
        self.assertAlmostEqual(g.audio.music_volume, DEFAULT_MUSIC_VOLUME - VOLUME_STEP)
        self.assertAlmostEqual(
            pygame.mixer.music.get_volume(), DEFAULT_MUSIC_VOLUME - VOLUME_STEP, delta=0.02
        )
        g.handle_event(key_event(pygame.K_RIGHT))
        g.handle_event(key_event(pygame.K_RIGHT))
        self.assertAlmostEqual(g.preferences.music_volume, DEFAULT_MUSIC_VOLUME + VOLUME_STEP)
        saved = json.loads(self.pref_path.read_text(encoding="utf-8"))
        self.assertAlmostEqual(saved["music_volume"], DEFAULT_MUSIC_VOLUME + VOLUME_STEP)

        # Второй ползунок не даёт выйти за 0..100 %.
        g.handle_event(key_event(pygame.K_DOWN))
        self.assertEqual(g.menu.panel_focus, 4)
        for _ in range(30):
            g.handle_event(key_event(pygame.K_RIGHT))
        self.assertEqual(g.preferences.sfx_volume, 1.0)
        self.assertEqual(g.audio.sfx_volume, 1.0)
        for _ in range(30):
            g.handle_event(key_event(pygame.K_LEFT))
        self.assertEqual(g.preferences.sfx_volume, 0.0)
        self.assertEqual(g.audio.sfx_volume, 0.0)
        self.assertFalse(g.audio.play_sfx("move"))
        saved = json.loads(self.pref_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["sfx_volume"], 0.0)
        g.render()

    def test_volume_sliders_mouse_click_drag_and_live_updates(self):
        g = self.game
        g.menu.open_settings()
        track = g.menu.volume_tracks["music_volume"]

        click(g, (track.x + round(track.w * 0.25), track.centery))
        self.assertAlmostEqual(g.preferences.music_volume, 0.25, delta=0.01)
        self.assertAlmostEqual(g.audio.music_volume, g.preferences.music_volume)
        self.assertAlmostEqual(pygame.mixer.music.get_volume(), g.preferences.music_volume, delta=0.02)

        # Нажали на 60 %, провели до 75 %, затем утащили за правый край — 100 %.
        start_x = track.x + round(track.w * 0.60)
        g.handle_event(down((start_x, track.centery)))
        self.assertEqual(g.menu._dragging_volume, "music_volume")
        self.assertAlmostEqual(g.preferences.music_volume, 0.60, delta=0.01)
        g.handle_event(motion((track.x + round(track.w * 0.75), track.centery + 5)))
        self.assertAlmostEqual(g.preferences.music_volume, 0.75, delta=0.01)
        self.assertAlmostEqual(g.audio.music_volume, g.preferences.music_volume)
        g.handle_event(motion((track.right + 50, track.centery)))
        self.assertEqual(g.preferences.music_volume, 1.0)
        g.handle_event(up((track.right + 50, track.centery)))
        self.assertIsNone(g.menu._dragging_volume)
        self.assertEqual(g.menu.panel_focus, 3)

        sfx_track = g.menu.volume_tracks["sfx_volume"]
        click(g, (sfx_track.x + round(sfx_track.w * 0.35), sfx_track.centery))
        self.assertAlmostEqual(g.preferences.sfx_volume, 0.35, delta=0.01)
        self.assertAlmostEqual(g.audio.sfx_volume, g.preferences.sfx_volume)
        self.assertAlmostEqual(
            g.audio._sounds["move"].get_volume(), g.preferences.sfx_volume, delta=0.02
        )
        self.assertEqual(g.menu.panel_focus, 4)
        self.assertIn("sfx_volume", json.loads(self.pref_path.read_text(encoding="utf-8")))
        g.render()

    # ── Влияние настроек на игру ────────────────────────────────────────────
    def test_show_hints_switch_changes_selected_piece_rendering(self):
        g = self.game
        g.new_game()
        quiet_mouse()
        g.selected = (4, 1)   # белая пешка e2: у неё есть безопасные клетки хода
        g.preferences.show_hints = True
        g.render()
        with_hints = pygame.image.tobytes(g.screen, "RGB")
        g.preferences.show_hints = False
        g.render()
        without_hints = pygame.image.tobytes(g.screen, "RGB")
        self.assertNotEqual(with_hints, without_hints)
        g.preferences.show_hints = True
        g.render()
        self.assertEqual(with_hints, pygame.image.tobytes(g.screen, "RGB"))

    def test_fps_switch_renders_counter_in_top_pill(self):
        g = self.game
        g.new_game()
        quiet_mouse()
        g.preferences.show_fps = False
        g.render()
        without_fps = pygame.image.tobytes(g.screen, "RGB")
        g.preferences.show_fps = True
        real_clock = g.clock
        g.clock = SimpleNamespace(get_fps=lambda: 59.8)
        try:
            g.render()
        finally:
            g.clock = real_clock
        with_fps = pygame.image.tobytes(g.screen, "RGB")
        self.assertNotEqual(without_fps, with_fps)

    def test_reduced_animations_freezes_decorative_clock_but_not_game_time(self):
        g = self.game
        g.preferences.animations = False
        g.new_game()
        before_tick = g.session.tick_remaining
        g.anim_time = 0.0
        g._advance(0.25)
        self.assertEqual(g.anim_time, 0.0)
        self.assertNotEqual(g.session.tick_remaining, before_tick)

        g.show_menu()
        g._advance(0.25)
        self.assertEqual(g.menu.time, 0.0)
        g.preferences.animations = True
        g._advance(0.25)   # декоративные часы защищены от больших скачков dt
        self.assertAlmostEqual(g.menu.time, 0.1)
        g._advance(0.1)
        self.assertAlmostEqual(g.menu.time, 0.2)

    # ── Возврат в меню из партии ────────────────────────────────────────────
    def test_pause_m_returns_to_menu_and_start_begins_fresh_game(self):
        g = self.game
        g.new_game()
        click(g, g._cell_center((4, 1)))
        click(g, g._cell_center((4, 3)))   # e2-e4: настоящий ход в партии
        self.assertEqual(g.session.plies, 1)
        g.handle_event(key_event(pygame.K_p))
        self.assertTrue(g.paused)
        g.handle_event(key_event(pygame.K_m))
        self.assertEqual(g.scene, "menu")
        self.assertFalse(g.paused)
        old_session = g.session
        g.render()
        click(g, self.button("start").rect.center)
        self.assertEqual(g.scene, "side_select")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertIsNot(g.session, old_session)
        self.assertEqual(g.session.opponent, "stockfish")
        self.assertEqual(g.session.plies, 0)

    def test_gameover_m_returns_to_menu(self):
        g = self.game
        g.new_game()
        g.session._win()
        g.render()
        g.handle_event(key_event(pygame.K_m))
        self.assertEqual(g.scene, "menu")
        self.assertFalse(g.menu.settings_open)
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "side_select")
        g.handle_event(key_event(pygame.K_RETURN))
        self.assertEqual(g.scene, "game")
        self.assertIsNone(g.session.game_over)
        self.assertEqual(g.session.plies, 0)


class PreferencesTests(unittest.TestCase):
    def test_defaults_round_trip_and_reset(self):
        with workspace_temp_dir() as tmp:
            path = Path(tmp) / "nested" / "preferences.json"
            prefs = Preferences.load(path)
            self.assertTrue(prefs.show_hints)
            self.assertTrue(prefs.animations)
            self.assertFalse(prefs.show_fps)
            self.assertEqual(prefs.music_volume, DEFAULT_MUSIC_VOLUME)
            self.assertEqual(prefs.sfx_volume, DEFAULT_SFX_VOLUME)
            self.assertFalse(path.exists())   # чтение не создаёт файл

            prefs.toggle("show_hints")
            prefs.set_value("show_fps", True)
            prefs.set_value("music_volume", 0.3)
            prefs.set_value("sfx_volume", 1.7)   # обрезается до 1.0
            self.assertTrue(path.exists())
            loaded = Preferences.load(path)
            self.assertFalse(loaded.show_hints)
            self.assertTrue(loaded.animations)
            self.assertTrue(loaded.show_fps)
            self.assertEqual(loaded.music_volume, 0.3)
            self.assertEqual(loaded.sfx_volume, 1.0)

            loaded.reset()
            again = Preferences.load(path)
            self.assertTrue(again.show_hints)
            self.assertTrue(again.animations)
            self.assertFalse(again.show_fps)
            self.assertEqual(again.music_volume, DEFAULT_MUSIC_VOLUME)
            self.assertEqual(again.sfx_volume, DEFAULT_SFX_VOLUME)

    def test_bad_values_are_ignored_and_broken_json_falls_back_to_defaults(self):
        with workspace_temp_dir() as tmp:
            path = Path(tmp) / "preferences.json"
            path.write_text(
                json.dumps({
                    "show_hints": "да",
                    "animations": False,
                    "show_fps": 1,
                    "music_volume": "громко",
                    "sfx_volume": -3,
                }),
                encoding="utf-8",
            )
            prefs = Preferences.load(path)
            self.assertTrue(prefs.show_hints)
            self.assertFalse(prefs.animations)
            self.assertFalse(prefs.show_fps)
            self.assertEqual(prefs.music_volume, DEFAULT_MUSIC_VOLUME)
            self.assertEqual(prefs.sfx_volume, 0.0)
            path.write_text(json.dumps({"music_volume": True, "sfx_volume": 0.42}), encoding="utf-8")
            numeric = Preferences.load(path)
            self.assertEqual(numeric.music_volume, DEFAULT_MUSIC_VOLUME)
            self.assertEqual(numeric.sfx_volume, 0.42)
            path.write_text("{это не json", encoding="utf-8")
            broken = Preferences.load(path)
            self.assertTrue(broken.show_hints)
            self.assertTrue(broken.animations)
            self.assertEqual(broken.music_volume, DEFAULT_MUSIC_VOLUME)
            self.assertEqual(broken.sfx_volume, DEFAULT_SFX_VOLUME)

    def test_save_failure_does_not_crash(self):
        with workspace_temp_dir() as tmp:
            prefs = Preferences(show_fps=True, storage_path=Path(tmp))
            self.assertFalse(prefs.save())   # путь указывает на каталог
            prefs.toggle("animations")
            self.assertFalse(prefs.animations)
            self.assertFalse(Preferences(show_fps=True, storage_path=None).save())
            with self.assertRaises(KeyError):
                prefs.toggle("music_volume")


if __name__ == "__main__":
    unittest.main(verbosity=2)
