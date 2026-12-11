"""Build a colour palette from the pixels of the desktop background.

Pure Python on purpose: it takes a list of ``(r, g, b)`` samples, so the same
code serves a wallpaper file, a screenshot (the only thing that works with
animated wallpapers such as Wallpaper Engine) and the tests.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from .color import RGB, contrast, from_hls, luminance, mix, parse_hex, to_hex, to_hls, with_lightness

DEFAULT_ACCENT: RGB = (214, 184, 138)  # sand: calm, goes with any wallpaper
DEFAULT_PANEL: RGB = (22, 18, 12)
DEFAULT_BRIGHT: RGB = (200, 200, 200)

HUE_BINS = 24
MIN_SATURATION = 0.28  # below this a pixel is "grey" and has no say in the accent
MIN_VALUE = 0.30
MIN_COLOURFUL_SHARE = 0.01  # at least 1 % of the picture must be colourful
ACCENT_CONTRAST = 4.5


@dataclass(frozen=True)
class Palette:
    accent: RGB = DEFAULT_ACCENT
    panel: RGB = DEFAULT_PANEL  # tint of the glass
    text: RGB = (250, 247, 240)
    bright: RGB = DEFAULT_BRIGHT  # the brightest zone of the background: worst case behind the glass

    def with_accent(self, accent: RGB) -> "Palette":
        return replace(self, accent=accent, text=_text_for(accent))

    def to_dict(self) -> dict[str, str]:
        return {name: to_hex(getattr(self, name)) for name in ("accent", "panel", "text", "bright")}

    @classmethod
    def from_dict(cls, data: object) -> "Palette":
        """Tolerant: anything missing or malformed falls back to the default."""
        base = cls()
        if not isinstance(data, dict):
            return base
        values = {}
        for name in ("accent", "panel", "text", "bright"):
            try:
                values[name] = parse_hex(str(data[name]))
            except (KeyError, ValueError):
                values[name] = getattr(base, name)
        return cls(**values)


def _text_for(accent: RGB) -> RGB:
    """Almost white, with a hint of the accent so it does not look cold."""
    return mix((255, 255, 255), accent, 0.06)


def normalise_accent(color: RGB) -> RGB:
    """Keep the hue, but force a lightness and a calm saturation that work on dark glass.

    The saturation is held low on purpose: colours taken from nature (sand,
    moss, slate, clay) instead of the neon a picture's brightest pixel suggests.

    Blues and violets look much darker than yellows at the same lightness, so
    after the first adjustment the colour is lightened until it stands out
    (contrast 4.5:1) against the darkest glass.
    """
    h, l, s = to_hls(color)  # noqa: E741
    l = min(max(l, 0.62), 0.72)  # noqa: E741
    s = min(max(s, 0.28), 0.48)
    accent = from_hls(h, l, s)
    while contrast(accent, DEFAULT_PANEL) < ACCENT_CONTRAST and l < 0.84:
        l += 0.02  # noqa: E741
        accent = from_hls(h, l, s)
    return accent


def _mean(colors: Sequence[RGB]) -> RGB:
    n = len(colors)
    return (
        round(sum(c[0] for c in colors) / n),
        round(sum(c[1] for c in colors) / n),
        round(sum(c[2] for c in colors) / n),
    )


def dominant_accent(samples: Sequence[RGB]) -> RGB | None:
    """The most present vivid colour, or ``None`` if the picture is basically grey."""
    weights = [0.0] * HUE_BINS
    sums = [[0.0, 0.0, 0.0] for _ in range(HUE_BINS)]
    colourful = 0
    for r, g, b in samples:
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < MIN_SATURATION or v < MIN_VALUE:
            continue
        colourful += 1
        weight = s * v
        index = int(h * HUE_BINS) % HUE_BINS
        weights[index] += weight
        acc = sums[index]
        acc[0] += r * weight
        acc[1] += g * weight
        acc[2] += b * weight
    if not samples or colourful < len(samples) * MIN_COLOURFUL_SHARE:
        return None

    # A hue usually spills over two bins: score each bin together with its neighbours.
    def score(i: int) -> float:
        return weights[i] + 0.5 * (weights[i - 1] + weights[(i + 1) % HUE_BINS])

    best = max(range(HUE_BINS), key=score)
    total = [0.0, 0.0, 0.0]
    weight_sum = 0.0
    for i in (best - 1, best, (best + 1) % HUE_BINS):
        weight_sum += weights[i]
        for channel in range(3):
            total[channel] += sums[i][channel]
    if weight_sum <= 0:
        return None
    return round(total[0] / weight_sum), round(total[1] / weight_sum), round(total[2] / weight_sum)


def extract_palette(samples: Iterable[RGB]) -> Palette:
    """Accent from the most vivid colour, glass tint from the shadows."""
    pixels = list(samples)
    if not pixels:
        return Palette()
    by_light = sorted(pixels, key=luminance)
    half = max(1, len(by_light) // 2)
    tenth = max(1, len(by_light) // 10)
    shadows = _mean(by_light[:half])
    bright = _mean(by_light[-tenth:])

    raw_accent = dominant_accent(pixels)
    accent = normalise_accent(raw_accent) if raw_accent else DEFAULT_ACCENT
    panel = with_lightness(shadows, 0.07, max_saturation=0.18)  # a hint of the picture, not a tinted cast
    return Palette(accent=accent, panel=panel, text=_text_for(accent), bright=bright)
