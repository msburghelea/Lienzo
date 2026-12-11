"""Styles and themes.

A *style* says how a piece looks (glass, solid tile or no panel at all; dark or
light; radius; fonts). A *palette* says which colours the wallpaper gave us.
Resolving both gives a *theme*: the exact values the widgets paint with.
Keeping them apart is what lets the user swap one without touching the other.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

from .color import RGB, contrast, from_hls, luminance, over, parse_hex, readable_on, to_hls, with_lightness
from .palette import Palette

TEXT_CONTRAST = 6.0  # main text; leaves the dimmed secondary text above WCAG AA (4.5)
ACCENT_CONTRAST = 3.0  # bars, marks and outlines (WCAG for graphics)
MAX_PANEL_ALPHA = 0.92
NO_BLUR_EXTRA_ALPHA = 0.16  # without blur behind, the glass needs to be denser

GLASS, SOLID, BARE = "cristal", "solido", "sin-panel"

# Beyond the panel itself: what goes around it and on it
NO_SHADOW, SOFT_SHADOW, HARD_SHADOW = "ninguna", "suave", "dura"
SHADOWS = (NO_SHADOW, SOFT_SHADOW, HARD_SHADOW)
NO_TEXTURE, GRAIN, SCANLINES, DOTS, PAPER, GRID = "ninguna", "grano", "lineas", "puntos", "papel", "cuadricula"
TEXTURES = (NO_TEXTURE, GRAIN, SCANLINES, DOTS, PAPER, GRID)
BORDER_LIGHT, BORDER_ACCENT, BORDER_TEXT = "luz", "acento", "texto"
BORDER_TINTS = (BORDER_LIGHT, BORDER_ACCENT, BORDER_TEXT)
TEXT_AUTO, TEXT_ACCENT = "auto", "acento"
TEXT_MODES = (TEXT_AUTO, TEXT_ACCENT)
# How app, file and folder icons are drawn so they match the style
ICONS_ORIGINAL, ICONS_PLATE, ICONS_MONO, ICONS_ACCENT, ICONS_NEON, ICONS_PIXEL = "original", "placa", "monocromo", "acento", "neon", "pixel"
ICON_MODES = (ICONS_ORIGINAL, ICONS_PLATE, ICONS_MONO, ICONS_ACCENT, ICONS_NEON, ICONS_PIXEL)
ICON_MODE_NAMES = {
    ICONS_ORIGINAL: "Originales", ICONS_PLATE: "Sobre una placa (macOS)", ICONS_MONO: "Monocromo",
    ICONS_ACCENT: "Del color de acento", ICONS_NEON: "Neón", ICONS_PIXEL: "Pixelados (retro)",
}  # fmt: skip

SF_DISPLAY = ("SF Pro Display", "Segoe UI Variable Display", "Segoe UI", "Inter")
SF_TEXT = ("SF Pro Text", "Segoe UI Variable Text", "Segoe UI", "Inter")
MONO = ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New")
SERIF = ("Georgia", "Cambria", "DejaVu Serif", "Times New Roman")
HAND = ("Ink Free", "Segoe Print", "Comic Sans MS", "DejaVu Sans")
TAHOMA = ("Tahoma", "MS Sans Serif", "Verdana", "DejaVu Sans")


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
    border_width: float = 1.0
    border_tint: str = BORDER_LIGHT  # the border in light, in the accent colour or in the text colour
    shadow: str = NO_SHADOW  # soft (macOS) or a hard offset block (brutalism)
    glow: float = 0.0  # a halo of the accent colour around the panel (neon)
    texture: str = NO_TEXTURE  # grain, scanlines, dots, paper, squared paper
    bevel: bool = False  # raised 3D edges (Windows 95)
    gloss: float = 0.0  # the shine across the top half (Windows 7 Aero)
    gradient: float = 0.0  # a wash of the accent colour from one corner (aurora)
    panel_color: str = ""  # a fixed panel colour ("#c0c0c0"); "" = from the wallpaper
    text_mode: str = TEXT_AUTO  # "acento": the text in the accent colour (terminal)
    icon_mode: str = ICONS_ORIGINAL  # how app and file icons are drawn (ICON_MODES)


CRISTAL = Style(id="cristal", name="Cristal oscuro")
CLARO = Style(id="claro", name="Cristal claro", light=True, panel_alpha=0.64, border_alpha=0.55, highlight_alpha=0.30, dim_alpha=0.70)
TIPOGRAFICO = Style(id="tipografico", name="Tipográfico (sin panel)", surface=BARE, panel_alpha=0.0, border_alpha=0.0, highlight_alpha=0.0, dim_alpha=0.80, display_bold=True, icon_mode=ICONS_MONO)
BENTO = Style(id="bento", name="Bento sólido", surface=SOLID, tiles=True, panel_alpha=1.0, radius=28, border_alpha=0.0, highlight_alpha=0.0, dim_alpha=0.66, display_bold=True, icon_mode=ICONS_PLATE)
MACOS = Style(id="macos", name="macOS", panel_alpha=0.42, radius=22, border_alpha=0.10, highlight_alpha=0.04, shadow=SOFT_SHADOW,
              display_fonts=SF_DISPLAY, ui_fonts=SF_TEXT, icon_mode=ICONS_PLATE)  # fmt: skip
MACOS_CLARO = Style(id="macos-claro", name="macOS claro", light=True, panel_alpha=0.62, radius=22, border_alpha=0.35, highlight_alpha=0.18,
                    dim_alpha=0.66, shadow=SOFT_SHADOW, display_fonts=SF_DISPLAY, ui_fonts=SF_TEXT, icon_mode=ICONS_PLATE)  # fmt: skip
MICA = Style(id="mica", name="Mica (Windows 11)", panel_alpha=0.78, radius=8, border_alpha=0.08, highlight_alpha=0.0, shadow=SOFT_SHADOW,
             display_fonts=("Segoe UI Variable Display", "Segoe UI"), ui_fonts=("Segoe UI Variable Text", "Segoe UI"))  # fmt: skip
AERO = Style(id="aero", name="Aero (Windows 7)", panel_alpha=0.34, radius=8, border_alpha=0.70, highlight_alpha=0.0, gloss=0.42,
             display_fonts=("Segoe UI Variable Display", "Segoe UI"), ui_fonts=("Segoe UI Variable Text", "Segoe UI"))  # fmt: skip
# "aurora" keeps its id (it is in people's settings), but it is now frosted glass: no gradient, no glow.
AURORA = Style(id="aurora", name="Escarcha", panel_alpha=0.55, radius=24, border_alpha=0.14, highlight_alpha=0.06, shadow=SOFT_SHADOW, texture=GRAIN)
NEON = Style(id="neon", name="Neón", surface=SOLID, panel_alpha=1.0, radius=14, border_alpha=1.0, border_width=1.5, border_tint=BORDER_ACCENT,
             highlight_alpha=0.0, glow=0.75, panel_color="#0a0a12", display_bold=True, icon_mode=ICONS_NEON)  # fmt: skip
TERMINAL = Style(id="terminal", name="Terminal", surface=SOLID, panel_alpha=1.0, radius=4, border_alpha=0.65, border_tint=BORDER_ACCENT,
                 highlight_alpha=0.0, dim_alpha=0.70, glow=0.25, texture=SCANLINES, panel_color="#050806", text_mode=TEXT_ACCENT,
                 display_fonts=MONO, ui_fonts=MONO, icon_mode=ICONS_ACCENT)  # fmt: skip
PAPEL = Style(id="papel", name="Papel", surface=SOLID, light=True, panel_alpha=1.0, radius=6, border_alpha=0.18, border_tint=BORDER_TEXT,
              highlight_alpha=0.0, dim_alpha=0.66, shadow=SOFT_SHADOW, texture=PAPER, panel_color="#f3ecdc", display_fonts=SERIF, ui_fonts=SERIF, icon_mode=ICONS_MONO)  # fmt: skip
CUADERNO = Style(id="cuaderno", name="Cuaderno", surface=SOLID, light=True, panel_alpha=1.0, radius=10, border_alpha=0.12, border_tint=BORDER_TEXT,
                 highlight_alpha=0.0, dim_alpha=0.66, shadow=SOFT_SHADOW, texture=GRID, panel_color="#fbfbf6", display_fonts=HAND, ui_fonts=HAND, icon_mode=ICONS_MONO)  # fmt: skip
BRUTALISTA = Style(id="brutalista", name="Brutalista", surface=SOLID, tiles=True, panel_alpha=1.0, radius=12, border_alpha=1.0, border_width=2.5,
                   border_tint=BORDER_TEXT, highlight_alpha=0.0, dim_alpha=0.70, shadow=HARD_SHADOW, panel_color="#fff6e5", display_bold=True, icon_mode=ICONS_PLATE)  # fmt: skip
RETRO = Style(id="retro", name="Retro 95", surface=SOLID, panel_alpha=1.0, radius=0, border_alpha=0.0, highlight_alpha=0.0, dim_alpha=0.72,
              bevel=True, panel_color="#c0c0c0", display_fonts=TAHOMA, ui_fonts=TAHOMA, display_bold=True, icon_mode=ICONS_PIXEL)  # fmt: skip
PUNTOS = Style(id="puntos", name="Matriz de puntos", surface=SOLID, panel_alpha=1.0, radius=26, border_alpha=0.0, highlight_alpha=0.0,
               texture=DOTS, panel_color="#111111", display_fonts=MONO, display_bold=True, icon_mode=ICONS_MONO)  # fmt: skip
GRAFITO = Style(id="grafito", name="Grafito", surface=SOLID, panel_alpha=1.0, radius=18, border_alpha=0.07, highlight_alpha=0.05,
                shadow=SOFT_SHADOW, texture=GRAIN, icon_mode=ICONS_MONO)  # fmt: skip
STYLES: dict[str, Style] = {
    style.id: style
    for style in (CRISTAL, CLARO, TIPOGRAFICO, BENTO, MACOS, MACOS_CLARO, MICA, AERO, AURORA, NEON, TERMINAL, PAPEL, CUADERNO, BRUTALISTA, RETRO, PUNTOS, GRAFITO)
}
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
    "Monoespaciada": MONO,
    "Con remates": SERIF,
    "SF Pro": SF_DISPLAY,
    "Escrita a mano": HAND,
    "Tahoma": TAHOMA,
}
# The fonts for the rest of the text
UI_FONTS: dict[str, tuple[str, ...]] = {
    "Inter": ("Inter", "Segoe UI Variable Text", "Segoe UI"),
    "Segoe UI": ("Segoe UI Variable Text", "Segoe UI"),
    "SF Pro": SF_TEXT,
    "Monoespaciada": MONO,
    "Con remates": SERIF,
    "Escrita a mano": HAND,
    "Tahoma": TAHOMA,
}
# What a style may set, with its limits (the rest of a Style is fixed).
_LIMITS: dict[str, tuple[float, float]] = {
    "panel_alpha": (0.0, 1.0),  # glass is kept below MAX_PANEL_ALPHA when resolved; solid tiles use 1
    "radius": (0, 40),
    "border_alpha": (0.0, 1.0),
    "highlight_alpha": (0.0, 0.5),
    "dim_alpha": (0.45, 0.9),
    "border_width": (0.0, 4.0),
    "glow": (0.0, 1.0),
    "gloss": (0.0, 0.6),
    "gradient": (0.0, 0.8),
}
_CHOICES: dict[str, tuple[str, ...]] = {"shadow": SHADOWS, "texture": TEXTURES, "border_tint": BORDER_TINTS, "text_mode": TEXT_MODES,
                                        "icon_mode": ICON_MODES}  # fmt: skip
FILE_FORMAT = "lienzo-estilo"


def display_font_name(style: Style) -> str:
    for name, families in DISPLAY_FONTS.items():
        if families == style.display_fonts:
            return name
    return "Space Grotesk"


def ui_font_name(style: Style) -> str:
    for name, families in UI_FONTS.items():
        if families == style.ui_fonts:
            return name
    return "Inter"


def _valid_color(value: object) -> str:
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            parse_hex(value)
            return value.lower()
        except ValueError:
            return ""
    return ""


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
        "ui_font": ui_font_name(style),
        "border_width": round(style.border_width, 2),
        "border_tint": style.border_tint,
        "shadow": style.shadow,
        "glow": round(style.glow, 2),
        "texture": style.texture,
        "bevel": style.bevel,
        "gloss": round(style.gloss, 2),
        "gradient": round(style.gradient, 2),
        "panel_color": style.panel_color,
        "text_mode": style.text_mode,
        "icon_mode": style.icon_mode,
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
    ui_font = data.get("ui_font") if data.get("ui_font") in UI_FONTS else "Inter"
    for key, options in _CHOICES.items():
        values[key] = data.get(key) if data.get(key) in options else getattr(base, key)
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
        ui_fonts=UI_FONTS[ui_font],
        bevel=data.get("bevel") is True,
        panel_color=_valid_color(data.get("panel_color")),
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
    icon_choice: str | None = None  # the user chose how icons look (None: as the style says)

    @property
    def icons(self) -> str:
        return self.icon_choice if self.icon_choice in ICON_MODES else self.style.icon_mode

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
    icons: str | None = None,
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
    if style.panel_color:
        panel = parse_hex(style.panel_color)
        light_panel = luminance(panel) > 0.35
        text = _tint(palette.panel, 0.12, 0.30) if light_panel else _tint(palette.panel, 0.95, 0.12)
        if style.text_mode == TEXT_ACCENT:
            text = visible_on(palette.accent, panel, target=7.0)
        colors = replace(palette, panel=panel, text=text, accent=visible_on(palette.accent, panel, target=4.5 if light_panel else ACCENT_CONTRAST))
        worst = palette.panel if light_panel else palette.bright
    elif style.light:
        panel = _tint(palette.panel, 0.95, 0.30)
        text = _tint(palette.panel, 0.11, 0.40)
        colors = replace(palette, panel=panel, text=text, accent=visible_on(palette.accent, panel, target=4.5))
        worst = palette.panel  # dark text suffers over the darkest zone of the wallpaper
    else:
        panel = _tint(palette.panel, 0.10, 0.30) if style.surface == SOLID else palette.panel
        colors = replace(palette, panel=panel, accent=visible_on(palette.accent, panel))
        if style.text_mode == TEXT_ACCENT:
            colors = replace(colors, text=visible_on(palette.accent, panel, target=7.0))
        worst = palette.bright  # light text suffers over the brightest zone

    if style.surface == SOLID:
        return Theme(style=style, palette=colors, panel_alpha=1.0, blurred=False, custom_radius=radius, icon_choice=icons)
    if style.surface == BARE:  # nothing behind the text... unless the wallpaper makes it unreadable
        alpha = legible_alpha(colors.text, colors.panel, worst, 0.0, target=4.5)
        return Theme(style=style, palette=colors, panel_alpha=alpha, blurred=False, custom_radius=radius, icon_choice=icons)
    base = style.panel_alpha
    if not blurred and opacity is None:  # without blur behind, the default glass needs to be denser
        base += NO_BLUR_EXTRA_ALPHA
    alpha = legible_alpha(colors.text, colors.panel, worst, base)
    return Theme(style=style, palette=colors, panel_alpha=alpha, blurred=blurred, custom_radius=radius, icon_choice=icons)

