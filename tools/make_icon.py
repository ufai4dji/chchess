"""Сгенерировать иконку ch∞ss для EXE и установщика.

Запуск (нужен Pillow, во время игры он не используется):

    python tools/make_icon.py

Скрипт создаёт ``assets/icon.ico`` (16–256 px) и ``assets/icon.png`` (256 px).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
CANVAS = 1024
ACCENT = (105, 215, 205)
BG_TOP = (25, 43, 68)
BG_BOTTOM = (8, 17, 31)
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _gradient() -> Image.Image:
    """Вертикальный градиент от сине-серого к почти чёрному."""
    strip = Image.new("RGB", (1, CANVAS))
    strip.putdata([_mix(BG_TOP, BG_BOTTOM, y / (CANVAS - 1)) for y in range(CANVAS)])
    return strip.resize((CANVAS, CANVAS), Image.Resampling.NEAREST).convert("RGBA")


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(x * (1.0 - t) + y * t) for x, y in zip(a, b))


def build_icon() -> Image.Image:
    margin, radius = 54, 218
    bounds = (margin, margin, CANVAS - margin, CANVAS - margin)

    mask = Image.new("L", (CANVAS, CANVAS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(bounds, radius=radius, fill=255)

    icon = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    icon.paste(_gradient(), (0, 0), mask)

    # Мягкое бирюзовое свечение в верхней части — в тон интерфейсу игры.
    glow = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((120, -260, 900, 520), fill=(*ACCENT, 45))
    glow = glow.filter(ImageFilter.GaussianBlur(150))
    icon = Image.alpha_composite(icon, Image.composite(glow, Image.new("RGBA", icon.size), mask))

    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle(bounds, radius=radius, outline=(*ACCENT, 235), width=22)

    font = ImageFont.truetype(str(Path("C:/Windows/Fonts/segoeuib.ttf")), 750)
    text = "∞"
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    x = (CANVAS - (right - left)) / 2 - left
    y = (CANVAS - (bottom - top)) / 2 - top - 6

    shadow = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((x + 12, y + 18), text, font=font, fill=(0, 0, 0, 170))
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    icon = Image.alpha_composite(icon, Image.composite(shadow, Image.new("RGBA", icon.size), mask))
    ImageDraw.Draw(icon).text((x, y), text, font=font, fill=(238, 242, 249, 255))
    return icon


def main() -> None:
    icon = build_icon()
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon.resize((256, 256), Image.Resampling.LANCZOS).save(ASSETS / "icon.png")
    icon.save(ASSETS / "icon.ico", format="ICO", sizes=ICO_SIZES)
    print("saved", ASSETS / "icon.ico")
    print("saved", ASSETS / "icon.png")


if __name__ == "__main__":
    main()
