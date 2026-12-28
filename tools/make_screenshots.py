"""Пересобрать скриншоты для README (headless SDL, реальные кадры игры).

Запуск из корня проекта:
    python tools/make_screenshots.py

Случайность в демо-кадрах зафиксирована, чтобы картинки были воспроизводимы.
Кадры испытания/победы/поражения используют настоящую последовательность
легальных ходов; броски снайперов подменены предсказуемым генератором.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from main import Game  # noqa: E402

OUT = ROOT / "screenshots"
# Отдельный путь для кадров: не читаем и не трогаем пользовательские настройки.
PREVIEW_PREFERENCES = OUT / ".screenshot-preferences.json"
PREVIEW_SAVE = OUT / ".screenshot-save.json"
TRIAL_MOVES = [
    ((4, 1), (4, 3)),   # e2-e4
    ((6, 0), (5, 2)),   # конь g1-f3
    ((6, 1), (6, 3)),   # g2-g3
    ((5, 0), (6, 1)),   # Bf1-g2
    ((4, 0), (4, -1)),  # Король выходит из коробки вниз
]


class FixedRandom:
    def __init__(self, values):
        self.values = list(values)

    def random(self):
        return self.values.pop(0)


def quiet_mouse() -> None:
    try:
        pygame.mouse.set_pos((900, 300))   # вне поля, чтобы не рисовать hover-подсказку
    except pygame.error:
        pass


def save(game: Game, filename: str) -> None:
    OUT.mkdir(exist_ok=True)
    quiet_mouse()
    game.render()
    pygame.image.save(game.screen, str(OUT / filename))
    print("saved", filename)


def wait_for_ai(game: Game, timeout: float = 5.0) -> None:
    """Дать Fairy Stockfish «подумать» в фоне и дождаться её хода."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        worker = getattr(game, "_ai_worker", None)
        game._advance(0.05)
        if worker is not None and worker.is_alive():
            worker.join(timeout=0.01)
        if not game.session.is_ai_turn or game.session.game_over is not None:
            return
        time.sleep(0.003)
    raise AssertionError("Fairy Stockfish не завершила ход")


def new_game(seed: int) -> Game:
    """Создать игру и сразу войти в партию, минуя главное меню."""
    game = Game(seed=seed, preferences_path=PREVIEW_PREFERENCES, save_path=PREVIEW_SAVE)
    game.new_game()
    return game


def make_trial(seed: int = 7) -> Game:
    game = new_game(seed)
    # Пять выживаний подряд: 0.95 >= 0.90 — королевский бросок на 90% смерти пройден.
    game.session.rng = FixedRandom([0.95] * 5)
    for origin, destination in TRIAL_MOVES:
        assert game.session.move(origin, destination), (origin, destination)
    return game


def main() -> None:
    if PREVIEW_PREFERENCES.exists():
        PREVIEW_PREFERENCES.unlink()
    if PREVIEW_SAVE.exists():
        PREVIEW_SAVE.unlink()

    # 00 — главное меню: фон menu.png и три PNG-кнопки в состоянии фокуса.
    menu = Game(seed=0, preferences_path=PREVIEW_PREFERENCES, save_path=PREVIEW_SAVE)
    menu.menu.update(0.55)
    save(menu, "00-menu.png")
    menu.menu.open_settings()
    save(menu, "07-settings.png")
    # 08 — выбор стороны перед новой партией против Fairy Stockfish.
    menu.show_side_select()
    menu.side_select.update(0.55)
    save(menu, "08-side-selection.png")

    # 09 — настоящая дуэль: игрок сделал e2-e4, Fairy Stockfish ответила.
    duel = Game(seed=0, preferences_path=PREVIEW_PREFERENCES, save_path=PREVIEW_SAVE)
    duel.new_game(player_color="w", opponent="stockfish")
    assert duel.session.move((4, 1), (4, 3))
    wait_for_ai(duel)
    assert duel.session.plies == 2 and duel.session.moves == 1 and duel.session.turn == "w"
    save(duel, "09-duel.png")
    duel.engine.close()

    # 10 — партия за чёрных: перевёрнутая доска и счёт полных ходов.
    black_duel = Game(seed=0, preferences_path=PREVIEW_PREFERENCES, save_path=PREVIEW_SAVE)
    black_duel.new_game(player_color="b", opponent="stockfish")
    wait_for_ai(black_duel)   # Fairy Stockfish открывает партию белыми
    assert black_duel.session.is_player_turn
    assert black_duel.session.move((4, 6), (4, 4))   # чёрные отвечают e7-e5
    wait_for_ai(black_duel)   # второй ход белых от Fairy Stockfish
    assert black_duel.session.plies == 3
    assert black_duel.session.completed_moves == 1
    assert black_duel.session.moves == 1
    assert black_duel.flipped
    save(black_duel, "10-duel-black.png")
    black_duel.engine.close()

    # 01 — стартовая коробка, туман и панель.
    game = Game(seed=0, preferences_path=PREVIEW_PREFERENCES, save_path=PREVIEW_SAVE)
    game.new_game(player_color="w", opponent="stockfish")
    save(game, "01-start.png")
    game.engine.close()

    # 02 — испытание Короля: 3/5, открытая пустошь, видимые бродяги и выбранный слон.
    game = make_trial()
    for _ in range(3):
        game.session.advance(5.0)
    game.session.advance(1.8)
    assert game.session.trial_survived == 3 and game.session.game_over is None
    game.zoom = 0.78
    game.cam_x = game.cam_y = 4.0
    game.selected = (6, 1)
    save(game, "02-trial.png")

    # 03 — строка ввода координат для дальнего хода ладьи.
    game = new_game(0)
    assert game.session.move((4, 1), (4, 3))
    game.selected = (0, 0)
    game.input_active = True
    game.input_text = "-6, 0"
    game.input_error = None
    save(game, "03-far-move.png")

    # 04 — пауза с правилами.
    game = new_game(0)
    assert game.session.move((4, 1), (4, 3))
    game.paused = True
    save(game, "04-pause.png")

    # 05 — автопобеда после пяти пережитых проверок.
    game = make_trial()
    for _ in range(5):
        game.session.advance(5.0)
    assert game.session.game_over == "victory"
    game.anim_time = 2.4
    save(game, "05-victory.png")

    # 06 — поражение на третьей проверке (2/5 -> 90%-й бросок не пройден).
    game = make_trial(seed=7)
    game.session.rng = FixedRandom([0.95, 0.95, 0.05])
    for _ in range(3):
        game.session.advance(5.0)
    assert game.session.game_over == "defeat" and game.session.trial_survived == 2
    save(game, "06-defeat.png")

    assert not PREVIEW_PREFERENCES.exists(), "просмотр кадров не должен менять настройки"
    assert not PREVIEW_SAVE.exists(), "просмотр кадров не должен создавать сохранение"
    pygame.quit()


if __name__ == "__main__":
    main()
