"""Fonts: Space Grotesk travels with the app; the rest come from Windows."""

from __future__ import annotations

from importlib import resources

from PySide6.QtGui import QFont, QFontDatabase

_loaded = False


def load_bundled() -> None:
    """Register the bundled fonts once per process (needs a QGuiApplication)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    folder = resources.files("lienzo.data") / "fonts"
    for entry in folder.iterdir():
        if entry.name.lower().endswith(".ttf"):
            QFontDatabase.addApplicationFontFromData(entry.read_bytes())


def make(families: tuple[str, ...], pixels: int, weight: QFont.Weight = QFont.Normal, *, spacing: float = 0.0) -> QFont:
    font = QFont()
    font.setFamilies(list(families))
    font.setPixelSize(pixels)
    font.setWeight(weight)
    if spacing:
        font.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return font
