"""Styles and themes.

A *style* says how a piece looks (glass, solid tile or no panel at all; dark or
light; radius; fonts). A *palette* says which colours the wallpaper gave us.
Resolving both gives a *theme*: the exact values the widgets paint with.
Keeping them apart is what lets the user swap one without touching the other.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

from .color import RGB, contrast, from_hls, over, readable_on, to_hls, with_lightness
from .palette import Palette

TEXT_CONTRAST = 6.0  # main text; leaves the dimmed secondary text above WCAG AA (4.5)
ACCENT_CONTRAST = 3.0  # bars, marks and outlines (WCAG for graphics)
MAX_PANEL_ALPHA = 0.92
NO_BLUR_EXTRA_ALPHA = 0.16  # without blur behind, the glass needs to be denser

GLASS, SOLID, BARE = "cristal", "solido", "sin-panel"


@dataclass(frozen=True)
class Style:
    id: str
    name: str
    surface: str = GLASS  # translucent glass, an opaque tile, or nothing behind the text
    light: bool = False  # light panel with dark text
    tiles: bool = False  # every widget gets its own tile colour (bento)
    panel_alpha: float = 0.50
    radius: int = 22
    border_alpha: float = 0.16
    highlight_alpha: float = 0.07
    dim_alpha: float = 0.62  # secondary text
    display_bold: bool = False
    display_fonts: tuple[str, ...] = ("Space Grotesk", "Segoe UI Variable Display", "Segoe UI")
    ui_fonts: tuple[str, ...] = ("Inter", "Segoe UI Variable Text", "Segoe UI")


CRISTAL = Style(id="cristal", name="Cristal oscuro")
CLARO = Style(id="claro", name="Cristal claro", light=True, panel_alpha=0.64, border_alpha=0.55, highlight_alpha=0.30, dim_alpha=0.70)
TIPOGRAFICO = Style(id="tipografico", name="Tipográfico (sin panel)", surface=BARE, panel_alpha=0.0, border_alpha=0.0, highlight_alpha=0.0, dim_alpha=0.80, display_bold=True)
BENTO = Style(id="bento", name="Bento sólido", surface=SOLID, tiles=True, panel_alpha=1.0, radius=28, border_alpha=0.0, highlight_alpha=0.0, dim_alpha=0.66, display_bold=True)
STYLES: dict[str, Style] = {style.id: style for style in (CRISTAL, CLARO, TIPOGRAFICO, BENTO)}
DEFAULT_STYLE = CRISTAL.id

# Bento: which tile each widget gets (by ``kind``); anything else gets the dark one.
TILE_ACCENT, TILE_LIGHT, TILE_DARK = "acento", "claro", "oscuro"
BENTO_TILES = {"reloj": TILE_ACCENT, "notas": TILE_LIGHT}


def get_style(style_id: str, custom: dict[str, Style] | None = None) -> Style:
    """A built-in style, or one of the user's (``custom``); the dark glass if it does not exist."""
    if custom and style_id in custom:
        return custom[style_id]
    return STYLES.get(style_id, CRISTAL)


# ------------------------------------------------------------ your own styles
CUSTOM_PREFIX = "propio-"
SURFACES = (GLASS, SOLID, BARE)
# The fonts a style can use for the big numbers, by the name shown to the user.
DISPLAY_FONTS: dict[str, tuple[str, ...]] = {
    "Space Grotesk": ("Space Grotesk", "Segoe UI Variable Display", "Segoe UI"),
    "Segoe UI": ("Segoe UI Variable Display", "Segoe UI"),
    "Bahnschrift": ("Bahnschrift", "Segoe UI"),
    "Monoespaciada": ("Cascadia Mono", "Consolas", "Courier New"),
    "Con remates": ("Georgia", "Cambria", "Times New Roman"),
}
# What a style may set, with its limits (the rest of a Style is fixed).
_LIMITS: dict[str, tuple[float, float]] = {
    "panel_alpha": (0.0, 1.0),  # glass is kept below MAX_PANEL_ALPHA when resolved; solid tiles use 1
    "radius": (0, 40),
    "border_alpha": (0.0, 0.8),
    "highlight_alpha": (0.0, 0.5),
    "dim_alpha": (0.45, 0.9),
}
FILE_FORMAT = "lienzo-estilo"


def display_font_name(style: Style) -> str:
    for name, families in DISPLAY_FONTS.items():
        if families == style.display_fonts:
            return name
    return "Space Grotesk"


def style_to_dict(style: Style) -> dict:
    """A style as plain JSON data (for the config file and for sharing it)."""
    return {
        "id": style.id,
        "name": style.name,
        "surface": style.surface,
        "light": style.light,
        "tiles": style.tiles,
        "panel_alpha": round(style.panel_alpha, 2),
        "radius": style.radius,
        "border_alpha": round(style.border_alpha, 2),
        "highlight_alpha": round(style.highlight_alpha, 2),
        "dim_alpha": round(style.dim_alpha, 2),
        "display_bold": style.display_bold,
        "display_font": display_font_name(style),
    }


def style_from_dict(data: object, *, style_id: str | None = None) -> Style | None:
    """Read a style written by ``style_to_dict``. Odd values are corrected; ``None`` if it is not a style."""
    if not isinstance(data, dict):
        return None
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    base = CRISTAL
    values: dict = {}
    for key, (low, high) in _LIMITS.items():
        raw = data.get(key, getattr(base, key))
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raw = getattr(base, key)
        value = min(high, max(low, raw))
        values[key] = int(round(value)) if key == "radius" else round(float(value), 2)
    surface = data.get("surface") if data.get("surface") in SURFACES else GLASS
    font = data.get("display_font") if data.get("display_font") in DISPLAY_FONTS else "Space Grotesk"
    identifier = style_id or data.get("id")
    if not isinstance(identifier, str) or not identifier.startswith(CUSTOM_PREFIX):
        identifier = CUSTOM_PREFIX + "1"
    return Style(
        id=identifier,
        name=name.strip()[:40],
        surface=surface,
        light=data.get("light") is True,
        tiles=data.get("tiles") is True and surface == SOLID,
        display_bold=data.get("display_bold") is True,
        display_fonts=DISPLAY_FONTS[font],
        **values,
    )


def derive_style(base: Style, style_id: str, name: str) -> Style:
    """A new style of the user's, starting from ``base``."""
    return replace(base, id=style_id, name=name)


def edit_style(style: Style, **changes) -> Style:
    """``style`` with some fields changed, through the same checks as a file from outside."""
    data = style_to_dict(style)
    data.update(changes)
    return style_from_dict(data, style_id=style.id) or style


STYLE_FIELDS = tuple(f.name for f in fields(Style))


@dataclass(frozen=True)
class Theme:
    """Everything a widget needs to paint itself."""

    style: Style
    palette: Palette  # already adapted to the style: these are the colours to paint with
    panel_alpha: float
    blurred: bool
    custom_radius: int | None = None  # the user chose the rounding in the control panel

    @property
    def accent(self) -> RGB:
        return self.palette.accent

    @property
    def panel(self) -> RGB:
        return self.palette.panel

    @property
    def text(self) -> RGB:
        return self.palette.text

    @property
    def on_accent(self) -> RGB:
        return readable_on(self.palette.accent)

    @property
    def radius(self) -> int:
        return self.style.radius

    def over(self, behind: RGB) -> "Theme":
        """For styles without a panel: decide the veil from what is really behind *this* widget.

        ``behind`` is the worst spot under the widget (the brightest for light
        text). Over a calm, dark zone the text stands alone; over a bright one a
        soft veil appears, just enough to read.
        """
        if self.style.surface != BARE:
            return self
        alpha = legible_alpha(self.text, self.panel, behind, 0.0, target=4.5)
        return replace(self, panel_alpha=alpha)

    def for_kind(self, kind: str) -> "Theme":
        """The theme one widget paints with. Only differs in styles made of tiles."""
        if not self.style.tiles:
            return self
        tile = BENTO_TILES.get(kind, TILE_DARK)
        base = self.palette
        if tile == TILE_ACCENT:
            panel = base.accent
            text = readable_on(panel)
            return replace(self, palette=replace(base, panel=panel, text=text, accent=visible_on(text, panel)))
        if tile == TILE_LIGHT:
            panel = _tint(base.accent, 0.92, 0.42)
            text = _tint(base.panel, 0.11, 0.35)
            return replace(self, palette=replace(base, panel=panel, text=text, accent=visible_on(base.accent, panel)))
        return self


def _tint(color: RGB, lightness: float, max_saturation: float) -> RGB:
    return with_lightness(color, lightness, max_saturation=max_saturation)


def visible_on(color: RGB, background: RGB, *, target: float = ACCENT_CONTRAST) -> RGB:
    """``color``, moved away from ``background`` in lightness until it stands out on it."""
    h, l, s = to_hls(color)  # noqa: E741
    step = -0.03 if to_hls(background)[1] > 0.5 else 0.03  # darker on light backgrounds, lighter on dark ones
    for _ in range(34):
        if contrast(color, background) >= target or not 0.0 < l < 1.0:
            break
        l = min(1.0, max(0.0, l + step))  # noqa: E741
        color = from_hls(h, l, s)
    return color


def legible_alpha(text: RGB, panel: RGB, backdrop: RGB, alpha: float, *, target: float = TEXT_CONTRAST) -> float:
    """Smallest opacity >= ``alpha`` at which ``text`` reads on the panel.

    The panel is translucent, so what the text really sits on is the panel
    colour mixed with whatever is behind. We check against the worst zone of
    the background and thicken the panel until the text passes.
    """
    # Whole hundredths, so the value returned is exactly the value that was checked.
    limit = round(MAX_PANEL_ALPHA * 100)
    hundredths = max(0, min(limit, round(alpha * 100)))
    while hundredths < limit and contrast(text, over(panel, hundredths / 100, backdrop)) < target:
        hundredths = min(limit, hundredths + 2)
    return hundredths / 100


MIN_OPACITY, MAX_OPACITY = 0.15, MAX_PANEL_ALPHA
MAX_RADIUS = 40


def resolve(
    style: Style,
    palette: Palette,
    *,
    blurred: bool = True,
    opacity: float | None = None,
    radius: int | None = None,
) -> Theme:
    """Adapt the wallpaper's palette to ``style`` and work out how opaque the panels must be.

    ``opacity`` and ``radius`` are what the user set in the control panel
    (``None`` = what the style says). Legibility still wins: if the chosen
    opacity makes text unreadable on this wallpaper, the glass gets denser.
    """
    if radius is not None:
        radius = max(0, min(MAX_RADIUS, int(radius)))
        style = replace(style, radius=radius)
    if opacity is not None and style.surface == GLASS:
        style = replace(style, panel_alpha=max(MIN_OPACITY, min(MAX_OPACITY, float(opacity))))
    if style.light:
        panel = _tint(palette.panel, 0.95, 0.30)
        text = _tint(palette.panel, 0.11, 0.40)
        colors = replace(palette, panel=panel, text=text, accent=visible_on(palette.accent, panel, target=4.5))
        worst = palette.panel  # dark text suffers over the darkest zone of the wallpaper
    else:
        panel = _tint(palette.panel, 0.10, 0.30) if style.surface == SOLID else palette.panel
        colors = replace(palette, panel=panel, accent=visible_on(palette.accent, panel))
        worst = palette.bright  # light text suffers over the brightest zone

    if style.surface == SOLID:
        return Theme(style=style, palette=colors, panel_alpha=1.0, blurred=False, custom_radius=radius)
    if style.surface == BARE:  # nothing behind the text... unless the wallpaper makes it unreadable
        alpha = legible_alpha(colors.text, colors.panel, worst, 0.0, target=4.5)
        return Theme(style=style, palette=colors, panel_alpha=alpha, blurred=False, custom_radius=radius)
    base = style.panel_alpha
    if not blurred and opacity is None:  # without blur behind, the default glass needs to be denser
        base += NO_BLUR_EXTRA_ALPHA
    alpha = legible_alpha(colors.text, colors.panel, worst, base)
    return Theme(style=style, palette=colors, panel_alpha=alpha, blurred=blurred, custom_radius=radius)

