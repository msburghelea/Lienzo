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
SKY = [(0.0, (22, 20, 48)), (0.45, (74, 42, 84)), (0.72, (196, 92, 74)), (0.86, (244, 160, 84)), (1.0, (250, 205, 130))]
HORIZON = 700


def sky_color(t: float) -> tuple[int, int, int]:
    for (t0, c0), (t1, c1) in zip(SKY, SKY[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0)
            return tuple(round(a + (b - a) * k) for a, b in zip(c0, c1))
    return SKY[-1][1]


def wallpaper() -> Image.Image:
    random.seed(4)
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    for y in range(H):
        draw.line([(0, y), (W, y)], fill=sky_color(min(1.0, y / HORIZON)))
    for _ in range(140):  # stars, only high in the sky
        x, y = random.randrange(W), random.randrange(int(HORIZON * 0.5))
        shade = random.randrange(120, 230)
        draw.point((x, y), fill=(shade, shade, min(255, shade + 20)))

    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse([1180, HORIZON - 250, 1680, HORIZON + 250], fill=(255, 170, 90))
    img = ImageChops.screen(img, glow.filter(ImageFilter.GaussianBlur(120)))
    draw = ImageDraw.Draw(img)
    draw.ellipse([1340, HORIZON - 90, 1520, HORIZON + 90], fill=(255, 236, 190))

    for layer, (base, color) in enumerate(((HORIZON - 20, (58, 34, 66)), (HORIZON + 70, (34, 22, 46)), (HORIZON + 170, (18, 13, 28)))):
        points = [(0, H)]
        phase = random.random() * 6
        for x in range(0, W + 20, 20):
            y = base + 46 * math.sin(x / (260 - layer * 50) + phase) + 22 * math.sin(x / 71 + phase * 2)
            points.append((x, y))
        points.append((W, H))
        draw.polygon(points, fill=color)
    return img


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
