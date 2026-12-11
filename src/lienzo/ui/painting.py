"""Small helpers shared by everything that paints."""

from __future__ import annotations

from PySide6.QtGui import QColor

from ..core.color import RGB


def qcolor(color: RGB, alpha: float = 1.0) -> QColor:
    r, g, b = color
    return QColor(r, g, b, max(0, min(255, round(alpha * 255))))


def css(color: RGB, alpha: float = 1.0) -> str:
    r, g, b = color
    return f"rgba({r}, {g}, {b}, {max(0.0, min(1.0, alpha)):.3f})"
