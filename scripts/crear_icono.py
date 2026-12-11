"""Draw the app icon (requires Pillow): python scripts/crear_icono.py"""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
OUT = Path(__file__).resolve().parents[1] / "src" / "lienzo" / "data"
AMBER = (242, 197, 110, 255)
GLASS = (255, 244, 224, 60)


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def draw() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gradient = Image.new("RGBA", (SIZE, SIZE))
    gd = ImageDraw.Draw(gradient)
    top, bottom = (64, 44, 30), (20, 16, 12)
    for y in range(SIZE):
        gd.line([(0, y), (SIZE, y)], fill=lerp(top, bottom, y / SIZE) + (255,))
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, SIZE - 40, SIZE - 40], radius=220, fill=255)
    img.paste(gradient, (0, 0), mask)

    # a desktop seen from afar: one amber widget, two glass ones and the dock
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle([190, 200, 560, 470], radius=70, fill=AMBER)
    d.rounded_rectangle([610, 200, 834, 470], radius=70, fill=GLASS)
    d.rounded_rectangle([190, 520, 834, 640], radius=60, fill=GLASS)
    d.rounded_rectangle([300, 720, 724, 830], radius=55, fill=GLASS)
    for i in range(3):
        cx = 400 + i * 112
        d.ellipse([cx - 28, 747, cx + 28, 803], fill=AMBER if i == 1 else (255, 244, 224, 150))
    return Image.alpha_composite(img, layer)


def main() -> None:
    big = draw()
    OUT.mkdir(parents=True, exist_ok=True)
    small = big.resize((256, 256), Image.LANCZOS)
    small.save(OUT / "icon.png")
    small.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"Iconos guardados en {OUT}")


if __name__ == "__main__":
    main()
