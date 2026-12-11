"""Create the pictures of the README (requires Pillow): python scripts/crear_capturas.py

Draws a demo wallpaper (so the repository does not depend on anybody's
artwork) and renders Lienzo over it with ``preview.py``.
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT / "scripts"))

W, H = 1920, 1080
# A misty valley at dusk, in colours you could find outside: no neon, no sunset gradient.
SKY = [(0.0, (124, 136, 142)), (0.55, (178, 180, 172)), (1.0, (214, 204, 184))]
HORIZON = 560
RIDGES = (  # base height, colour, roughness: far (pale) to near (dark)
    (HORIZON - 40, (138, 146, 146), 70),
    (HORIZON + 60, (104, 116, 110), 60),
    (HORIZON + 170, (74, 88, 76), 52),
    (HORIZON + 280, (48, 60, 48), 44),
    (HORIZON + 390, (28, 35, 29), 34),
)
FOG = (196, 196, 188)


def sky_color(t: float) -> tuple[int, int, int]:
    for (t0, c0), (t1, c1) in zip(SKY, SKY[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0)
            return tuple(round(a + (b - a) * k) for a, b in zip(c0, c1))
    return SKY[-1][1]


def _ridge(base: int, rough: int, phase: float) -> list[tuple[float, float]]:
    points = []
    for x in range(0, W + 8, 8):
        y = base + rough * (0.55 * math.sin(x / 310 + phase) + 0.30 * math.sin(x / 117 + phase * 1.7) + 0.15 * math.sin(x / 41 + phase * 3.1))
        points.append((x, y))
    return points


def wallpaper() -> Image.Image:
    random.seed(4)
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    for y in range(H):
        draw.line([(0, y), (W, y)], fill=sky_color(min(1.0, y / (HORIZON + 120))))
    for layer, (base, color, rough) in enumerate(RIDGES):
        ridge = _ridge(base, rough, random.random() * 6)
        shape = Image.new("L", (W, H), 0)
        ImageDraw.Draw(shape).polygon([(0, H), *ridge, (W, H)], fill=255)
        img.paste(Image.new("RGB", (W, H), color), (0, 0), shape)
        if layer >= 2:  # pines along the nearer ridges
            trees = ImageDraw.Draw(img)
            for x, y in ridge[:: 2 if layer == 4 else 3]:
                tall = random.uniform(14, 30) * (1 + 0.5 * (layer - 2))
                x += random.uniform(-4, 4)
                trees.polygon([(x - tall * 0.28, y + 6), (x, y - tall), (x + tall * 0.28, y + 6)], fill=color)
        if layer < len(RIDGES) - 1:  # mist settles in the valley in front of each ridge
            mist = Image.new("L", (W, H), 0)
            md = ImageDraw.Draw(mist)
            top = int(min(y for _, y in ridge)) + 40
            for y in range(top, min(H, top + 260)):
                md.line([(0, y), (W, y)], fill=int(120 * math.sin(math.pi * (y - top) / 260) ** 2))
            mist = mist.filter(ImageFilter.GaussianBlur(30))
            img = Image.composite(Image.new("RGB", (W, H), FOG), img, mist)
            draw = ImageDraw.Draw(img)
    grain = Image.effect_noise((W, H), 6).convert("RGB")
    return Image.blend(img, ImageChops.overlay(img, grain), 0.25)  # a little film grain


def main() -> None:
    from preview import render

    DOCS.mkdir(exist_ok=True)
    background = DOCS / "fondo-demo.jpg"
    wallpaper().save(background, quality=90)
    render(background, DOCS / "lienzo.png")
    render(background, DOCS / "modo-edicion.png", edit=True)

    # the four styles side by side: the right-hand column of each
    strip = Image.new("RGB", (W, H))
    for index, style in enumerate(("cristal", "claro", "tipografico", "bento")):
        shot = DOCS / f"_{style}.png"
        render(background, shot, style=style)
        strip.paste(Image.open(shot).crop((W - 480, 0, W, H)), (index * 480, 0))
        shot.unlink()
    strip.save(DOCS / "estilos.png")


if __name__ == "__main__":
    main()
