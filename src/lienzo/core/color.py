"""Colour maths without Qt: conversions, mixing and WCAG contrast.

Colours travel as ``(r, g, b)`` tuples of 0-255 integers; hex strings are only
used at the edges (config file, style sheets).
"""

from __future__ import annotations

import colorsys

RGB = tuple[int, int, int]

WHITE: RGB = (255, 255, 255)
BLACK: RGB = (0, 0, 0)


def parse_hex(text: str) -> RGB:
    """``"#F2C56E"`` or ``"f2c56e"`` -> ``(242, 197, 110)``."""
    value = text.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        raise ValueError(f"Color no válido: {text!r}")
    try:
        return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    except ValueError as exc:
        raise ValueError(f"Color no válido: {text!r}") from exc


def to_hex(color: RGB) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(_clamp(c) for c in color))


def _clamp(value: float) -> int:
    return max(0, min(255, round(value)))


def mix(a: RGB, b: RGB, amount: float) -> RGB:
    """Blend ``a`` towards ``b``; ``amount`` 0 gives ``a`` and 1 gives ``b``."""
    amount = max(0.0, min(1.0, amount))
    return tuple(_clamp(x + (y - x) * amount) for x, y in zip(a, b))  # type: ignore[return-value]


def over(top: RGB, alpha: float, bottom: RGB) -> RGB:
    """What you see when ``top`` is painted with opacity ``alpha`` over ``bottom``."""
    return mix(bottom, top, alpha)


def luminance(color: RGB) -> float:
    """WCAG relative luminance, 0 (black) to 1 (white)."""

    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = color
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: RGB, b: RGB) -> float:
    """WCAG contrast ratio, from 1 (same colour) to 21 (black on white)."""
    la, lb = luminance(a), luminance(b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def to_hls(color: RGB) -> tuple[float, float, float]:
    r, g, b = color
    return colorsys.rgb_to_hls(r / 255, g / 255, b / 255)


def from_hls(h: float, l: float, s: float) -> RGB:  # noqa: E741  (l = lightness)
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return _clamp(r * 255), _clamp(g * 255), _clamp(b * 255)


def with_lightness(color: RGB, lightness: float, *, max_saturation: float = 1.0) -> RGB:
    """Same hue, a different lightness (and optionally a capped saturation)."""
    h, _, s = to_hls(color)
    return from_hls(h, lightness, min(s, max_saturation))


def readable_on(background: RGB) -> RGB:
    """Black or white, whichever reads better on ``background``."""
    return BLACK if contrast(BLACK, background) >= contrast(WHITE, background) else WHITE
