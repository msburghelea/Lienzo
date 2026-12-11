"""What the user has set up: which widgets, where, and with which colours.

Stored as JSON in ``%APPDATA%\\Lienzo``. Loading never raises: a broken file is
set aside (``config.json.roto``) and Lienzo starts with the defaults.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .navigation import CORNERS, DEFAULT_NAV, NAV_STYLES, NO_CORNER
from .palette import Palette
from .peek import DEFAULT_GESTURE, valid_gesture
from .style import (
    CUSTOM_PREFIX,
    DEFAULT_STYLE,
    ICON_MODES,
    STYLES,
    Style,
    style_from_dict,
    style_to_dict,
)

VERSION = 1
COLORS_FROM_WALLPAPER = "fondo"
COLORS_MANUAL = "manual"
BACKDROP_BLUR = "captura"  # blurred snapshot of the desktop behind each widget
BACKDROP_TINT = "tinte"  # plain translucent colour


def config_dir() -> Path:
    override = os.environ.get("LIENZO_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Lienzo"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "lienzo"


def _package_family() -> str | None:
    """The package of a Microsoft Store Python, whose files Windows keeps somewhere else."""
    try:
        import ctypes

        length = ctypes.c_uint32(0)
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        if kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), None) == 122:  # ERROR_INSUFFICIENT_BUFFER
            buffer = ctypes.create_unicode_buffer(length.value)
            if kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), buffer) == 0:
                return buffer.value
    except (AttributeError, OSError):
        pass
    for path in (sys.base_prefix, sys.executable):
        for part in Path(path).parts:
            if part.startswith("PythonSoftwareFoundation.Python.") and "_" in part:
                return part
    return None


def real_config_dir() -> Path:
    """Where the config really is on disk, to open it in Explorer.

    With the Python of the Microsoft Store, Windows silently moves what a program
    writes in AppData to the package's own folder, so the usual path does not
    exist for Explorer.
    """
    folder = config_dir()
    if sys.platform != "win32" or os.environ.get("LIENZO_CONFIG_DIR"):
        return folder
    family = _package_family()
    if family:
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        moved = local / "Packages" / family / "LocalCache" / "Roaming" / "Lienzo"
        if moved.exists():
            return moved
    return folder


def config_path() -> Path:
    return config_dir() / "config.json"


def notes_path() -> Path:
    return config_dir() / "notas.txt"


@dataclass
class WidgetConfig:
    id: str
    kind: str
    x: int = 0
    y: int = 0
    visible: bool = True
    options: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "x": self.x, "y": self.y, "visible": self.visible, "options": self.options}

    @classmethod
    def from_dict(cls, data: object) -> "WidgetConfig | None":
        if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
            return None
        options = data.get("options")
        try:
            return cls(
                id=str(data.get("id") or data["kind"]),
                kind=data["kind"],
                x=int(data.get("x", 0)),
                y=int(data.get("y", 0)),
                visible=bool(data.get("visible", True)),
                options=dict(options) if isinstance(options, dict) else {},
            )
        except (TypeError, ValueError):
            return None


@dataclass
class Config:
    style: str = DEFAULT_STYLE
    colors_mode: str = COLORS_FROM_WALLPAPER
    palette: Palette = field(default_factory=Palette)
    backdrop: str = BACKDROP_BLUR
    hide_icons: bool = True  # hide the icons of the Windows desktop while Lienzo runs
    replace_taskbar: bool = True  # hide the Windows taskbar and put Lienzo's bar in its place
    opacity: float | None = None  # glass opacity chosen in the control panel; None = the style's
    radius: int | None = None  # corner rounding chosen in the control panel; None = the style's
    tray_icons: bool = True  # the notification area icons in Lienzo's bar (while it replaces the Windows one)
    weather: bool = True  # the weather at the left of the bar
    weather_city: str = ""  # "" = worked out from the internet connection
    quick_search: bool = True  # a shortcut opens the quick search
    search_hotkey: str = "alt+espacio"
    wheel: bool = True  # Lienzo's menu (it started as the app wheel)
    wheel_hotkey: str = "ctrl+alt+espacio"
    nav_style: str = DEFAULT_NAV  # how the menu looks: rueda, sao, cuadricula, paleta, lateral
    hot_corner: str = NO_CORNER  # a screen corner that opens the menu
    dim_with_apps: bool = False  # widgets fade while an app is in use (like macOS)
    icon_mode: str = "estilo"  # "estilo": icons as each style says; otherwise one look for all (style.ICON_MODES)
    peek: bool = True  # the folder preview gesture
    peek_gesture: str = DEFAULT_GESTURE  # which one: "ctrl", "alt" or "medio"
    custom_styles: list[Style] = field(default_factory=list)  # the styles the user made
    user_templates: list[dict] = field(default_factory=list)  # desktops the user saved (core/templates.py)
    widgets: list[WidgetConfig] = field(default_factory=list)

    def custom(self) -> dict[str, Style]:
        return {style.id: style for style in self.custom_styles}

    def style_exists(self, style_id: str) -> bool:
        return style_id in STYLES or style_id in self.custom()

    def widget(self, widget_id: str) -> WidgetConfig | None:
        return next((w for w in self.widgets if w.id == widget_id), None)

    def to_dict(self) -> dict:
        return {
            "version": VERSION,
            "style": self.style,
            "colors": {"mode": self.colors_mode, **self.palette.to_dict()},
            "backdrop": self.backdrop,
            "hide_icons": self.hide_icons,
            "replace_taskbar": self.replace_taskbar,
            "opacity": self.opacity,
            "radius": self.radius,
            "tray_icons": self.tray_icons,
            "weather": self.weather,
            "weather_city": self.weather_city,
            "quick_search": self.quick_search,
            "search_hotkey": self.search_hotkey,
            "wheel": self.wheel,
            "wheel_hotkey": self.wheel_hotkey,
            "nav_style": self.nav_style,
            "hot_corner": self.hot_corner,
            "dim_with_apps": self.dim_with_apps,
            "icon_mode": self.icon_mode,
            "peek": self.peek,
            "peek_gesture": self.peek_gesture,
            "custom_styles": [style_to_dict(style) for style in self.custom_styles],
            "user_templates": list(self.user_templates),
            "widgets": [w.to_dict() for w in self.widgets],
        }

    @classmethod
    def from_dict(cls, data: object) -> "Config":
        if not isinstance(data, dict):
            return cls()
        colors = data.get("colors") if isinstance(data.get("colors"), dict) else {}
        mode = colors.get("mode")
        backdrop = data.get("backdrop")
        style = data.get("style")
        custom: list[Style] = []
        raw_styles = data.get("custom_styles")
        for raw in raw_styles if isinstance(raw_styles, list) else []:
            made = style_from_dict(raw)
            if made is not None and made.id.startswith(CUSTOM_PREFIX) and all(made.id != c.id for c in custom):
                custom.append(made)
        known_styles = set(STYLES) | {c.id for c in custom}
        widgets: list[WidgetConfig] = []
        seen: set[str] = set()
        raw_widgets = data.get("widgets")
        for raw in raw_widgets if isinstance(raw_widgets, list) else []:
            widget = WidgetConfig.from_dict(raw)
            if widget and widget.id not in seen:
                seen.add(widget.id)
                widgets.append(widget)
        return cls(
            style=style if style in known_styles else DEFAULT_STYLE,
            colors_mode=mode if mode in (COLORS_FROM_WALLPAPER, COLORS_MANUAL) else COLORS_FROM_WALLPAPER,
            palette=Palette.from_dict(colors),
            backdrop=backdrop if backdrop in (BACKDROP_BLUR, BACKDROP_TINT) else BACKDROP_BLUR,
            hide_icons=data.get("hide_icons") is not False,
            replace_taskbar=data.get("replace_taskbar") is not False,
            opacity=_number(data.get("opacity"), float, 0.1, 0.95),
            radius=_number(data.get("radius"), int, 0, 40),
            tray_icons=data.get("tray_icons") is not False,
            weather=data.get("weather") is not False,
            weather_city=str(data["weather_city"])[:80] if isinstance(data.get("weather_city"), str) else "",
            custom_styles=custom,
            user_templates=_user_templates(data.get("user_templates")),
            quick_search=data.get("quick_search") is not False,
            search_hotkey=_hotkey(data.get("search_hotkey"), "alt+espacio"),
            wheel=data.get("wheel") is not False,
            wheel_hotkey=_hotkey(data.get("wheel_hotkey"), "ctrl+alt+espacio"),
            nav_style=data.get("nav_style") if data.get("nav_style") in NAV_STYLES else DEFAULT_NAV,
            hot_corner=data.get("hot_corner") if data.get("hot_corner") in CORNERS else NO_CORNER,
            dim_with_apps=data.get("dim_with_apps") is True,
            icon_mode=data.get("icon_mode") if data.get("icon_mode") in (*ICON_MODES, "estilo") else "estilo",
            peek=data.get("peek") is not False,
            peek_gesture=valid_gesture(data.get("peek_gesture")),
            widgets=widgets,
        )


HOTKEY_KEYS = ("alt+espacio", "ctrl+espacio", "ctrl+alt+espacio", "win+alt+espacio", "alt+q", "ctrl+alt+r", "ctrl+shift+espacio", "ninguno")


def _hotkey(value: object, default: str) -> str:
    return value if isinstance(value, str) and value in HOTKEY_KEYS else default


def _user_templates(raw: object) -> list[dict]:
    from .templates import (  # here: templates needs the layouts, which need this module
        from_dict,
        to_dict,
    )

    if not isinstance(raw, list):
        return []
    return [to_dict(t) for t in (from_dict(item) for item in raw[:20]) if t is not None]


def _number(value: object, kind: type, low: float, high: float):  # noqa: ANN202
    """``value`` as ``kind`` if it is a number within ``[low, high]``, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not low <= value <= high:
        return None
    return kind(value)


def load_config(path: Path | None = None) -> Config:
    path = path or config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return Config()
    try:
        return Config.from_dict(json.loads(text))
    except ValueError:
        try:  # keep the broken file so nothing the user had is lost
            path.replace(path.with_name(path.name + ".roto"))
        except OSError:
            pass
        return Config()


def save_config(config: Config, path: Path | None = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(config.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)  # atomic: a crash never leaves half a file
