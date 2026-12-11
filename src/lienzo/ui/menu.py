"""Menus and tooltips in the colours of the current theme."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QPen
from PySide6.QtWidgets import QMenu

from ..core.color import RGB, mix, to_hex
from ..core.style import Theme
from .painting import css, qcolor


def check_image(color: RGB) -> str:
    """Path of a tick drawn in ``color`` (style sheets can only take images from files)."""
    path = Path(tempfile.gettempdir()) / f"lienzo-check-{to_hex(color)[1:]}.png"
    if not path.exists():
        image = QImage(28, 28, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(qcolor(color), 3.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolyline([QPointF(6, 15), QPointF(12, 21), QPointF(22, 8)])
        painter.end()
        image.save(str(path))
    return path.as_posix()


def stylesheet(theme: Theme) -> str:
    surface = mix(theme.panel, theme.text, 0.06)  # light styles get light menus
    return f"""
    QToolTip {{
        background: {css(surface)}; color: {css(theme.text)};
        border: 1px solid {css(theme.text, 0.16)}; padding: 4px 8px; font-size: 12px;
    }}
    QMenu {{
        background: {css(surface)}; color: {css(theme.text)};
        border: 1px solid {css(theme.text, 0.14)}; border-radius: 10px; padding: 6px; font-size: 13px;
    }}
    QMenu::item {{ padding: 6px 28px 6px 10px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {css(theme.accent)}; color: {css(theme.on_accent)}; }}
    QMenu::item:disabled {{ color: {css(theme.text, 0.45)}; background: transparent; }}
    QMenu::separator {{ height: 1px; background: {css(theme.text, 0.12)}; margin: 5px 8px; }}
    QMenu::indicator {{ width: 14px; height: 14px; margin-left: 6px; }}
    QMenu::indicator:checked {{ image: url({check_image(theme.text)}); }}
    QMenu::indicator:checked:selected {{ image: url({check_image(theme.on_accent)}); }}
    QMenu::right-arrow {{ width: 8px; height: 8px; margin-right: 8px; }}
    """


def round_corners(menu: QMenu) -> None:
    """Without this a styled menu shows black squares behind its rounded corners."""
    menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WA_TranslucentBackground)
