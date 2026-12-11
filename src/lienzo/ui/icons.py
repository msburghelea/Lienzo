"""Icons for the dock: the real one from Windows, or a tile with initials."""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

from PySide6.QtCore import QFileInfo, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFileIconProvider

from ..core.color import from_hls, mix, to_hls
from ..core.shortcuts import display_name, icon_sources, initials
from ..core.style import Theme
from . import fonts
from .painting import qcolor


def system_icon(path: str) -> QIcon | None:
    """The icon Windows shows for ``path``. ``None`` elsewhere or if there is none."""
    if sys.platform != "win32":
        return None
    provider = QFileIconProvider()
    for source in icon_sources(path):
        if not Path(source).exists():
            continue
        icon = QIcon(source) if source.lower().endswith(".ico") else provider.icon(QFileInfo(source))
        if not icon.isNull() and not icon.pixmap(32, 32).isNull():
            return icon
    return None


def shortcut_icon(path: str, theme: Theme | None, size: int, ratio: float = 1.0) -> QIcon:
    """The picture of a shortcut in a folder view: its own icon, the program's, or a tile.

    Windows' generic picture for a shortcut it cannot resolve (a blank page with
    an arrow, typical of Steam games and other .url files) is never used: a tile
    with initials says much more.
    """
    if sys.platform == "win32":
        provider = QFileIconProvider()
        sources = icon_sources(path)
        if str(path).lower().endswith(".url"):
            sources = sources[:-1]  # the .url itself only gives the blank page
        for source in sources:
            if not Path(source).exists():
                continue
            icon = QIcon(source) if source.lower().endswith(".ico") else provider.icon(QFileInfo(source))
            if not icon.isNull() and not icon.pixmap(32, 32).isNull():
                return icon
    if theme is None:
        return QFileIconProvider().icon(QFileInfo(str(path)))
    return QIcon(initials_pixmap(display_name(path), theme, size, ratio))


def tile_color(name: str, theme: Theme):  # noqa: ANN201
    """A calm colour per app: the accent's lightness, a hue that depends on the name."""
    hue = (zlib.crc32(name.lower().encode("utf-8")) % 360) / 360
    _, lightness, _ = to_hls(theme.accent)
    return mix(from_hls(hue, min(lightness, 0.62), 0.45), theme.panel, 0.35)


def initials_pixmap(name: str, theme: Theme, size: int, ratio: float = 1.0) -> QPixmap:
    pixels = max(1, round(size * ratio))
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(ratio, ratio)
    rect = QRectF(0, 0, size, size)
    painter.setPen(Qt.NoPen)
    painter.setBrush(qcolor(tile_color(name, theme)))
    painter.drawRoundedRect(rect, size * 0.27, size * 0.27)
    painter.setPen(qcolor(theme.text))
    painter.setFont(fonts.make(theme.style.display_fonts, round(size * 0.40), QFont.Bold))
    painter.drawText(rect, Qt.AlignCenter, initials(name))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def pixmap_for(path: str, theme: Theme, size: int, ratio: float = 1.0) -> QPixmap:
    """Picture for a dock item at ``size`` logical pixels, sharp on scaled displays."""
    icon = system_icon(path)
    if icon is not None:
        pixels = max(1, round(size * ratio))
        pixmap = icon.pixmap(QSize(pixels, pixels))
        if not pixmap.isNull():
            pixmap.setDevicePixelRatio(ratio)
            return pixmap
    return initials_pixmap(display_name(path), theme, size, ratio)
