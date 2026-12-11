"""Icons for the dock: the real one from Windows, or a tile with initials."""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

from PySide6.QtCore import QFileInfo, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider

from ..core.color import mix
from ..core.shortcuts import display_name, icon_sources, initials
from ..core.style import ICONS_ACCENT, ICONS_MONO, ICONS_NEON, ICONS_ORIGINAL, ICONS_PIXEL, ICONS_PLATE, Theme
from . import fonts
from .painting import qcolor


def system_icon(path: str) -> QIcon | None:
    """The icon Windows shows for ``path``. ``None`` elsewhere or if there is none."""
    if str(path).lower().endswith(".ico") and Path(path).is_file():
        return QIcon(str(path))  # an icon file is its own picture (Lienzo's windows in the bar use one)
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
    icon = shortcut_system_icon(path)
    if icon is not None:
        return QIcon(styled_icon(icon, theme, size, ratio)) if theme is not None else icon
    if theme is None:
        return QFileIconProvider().icon(QFileInfo(str(path)))
    return QIcon(initials_pixmap(display_name(path), theme, size, ratio))


def shortcut_system_icon(path: str) -> QIcon | None:
    """The real icon of a shortcut (its own, or its program's), or None."""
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
    return None


def tile_color(name: str, theme: Theme):  # noqa: ANN201
    """A quiet tile for things without an icon: the panel's own colour, a step lighter or darker.

    The name only decides how big the step is, so neighbouring tiles differ a little without
    turning into a box of random crayons.
    """
    step = 0.10 + (zlib.crc32(name.lower().encode("utf-8")) % 5) * 0.025
    return mix(theme.panel, theme.text, step)


def initials_pixmap(name: str, theme: Theme, size: int, ratio: float = 1.0) -> QPixmap:
    """A tile with the initials, for things without an icon. It follows the icon look of the style."""
    pixels = max(1, round(size * ratio))
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(ratio, ratio)
    rect = QRectF(0, 0, size, size)
    mode = theme.icons
    tile, ink = qcolor(tile_color(name, theme)), qcolor(theme.text)
    if mode == ICONS_MONO:
        tile, ink = qcolor(theme.text, 0.14), qcolor(theme.text)
    elif mode in (ICONS_ACCENT, ICONS_NEON):
        tile, ink = qcolor(theme.accent, 0.20 if mode == ICONS_ACCENT else 0.0), qcolor(theme.accent)
    painter.setPen(QPen(qcolor(theme.accent), max(1.0, size * 0.05)) if mode == ICONS_NEON else Qt.NoPen)
    painter.setBrush(tile)
    radius = size * (0.06 if mode == ICONS_PIXEL else 0.27)
    painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1) if mode == ICONS_NEON else rect, radius, radius)
    painter.setPen(ink)
    painter.setFont(fonts.make(theme.style.display_fonts, round(size * 0.40), QFont.Bold))
    painter.drawText(rect, Qt.AlignCenter, initials(name))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


# ------------------------------------------------------------ icons in style
_STYLED: dict[tuple, QPixmap] = {}


def _luma(r: int, g: int, b: int) -> float:
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def _recolour(image: QImage, colour_at) -> QImage:  # noqa: ANN001 - (luma, alpha) -> (r, g, b, a)
    """Every pixel through ``colour_at``. Icons are small (≤ 128 px), so plain Python is fast enough, and results are cached."""
    image = image.convertToFormat(QImage.Format_ARGB32)
    width, height = image.width(), image.height()
    data = bytearray(image.constBits()[: width * height * 4])
    for i in range(0, len(data), 4):
        b, g, r, a = data[i], data[i + 1], data[i + 2], data[i + 3]
        if a:
            data[i + 2], data[i + 1], data[i], data[i + 3] = colour_at(_luma(r, g, b), a)
    out = QImage(bytes(data), width, height, width * 4, QImage.Format_ARGB32)
    return out.copy()


def stylize(pixmap: QPixmap, theme: Theme) -> QPixmap:
    """``pixmap`` drawn the way the style wants icons: original, on a plate, monochrome, accent, neon or pixelated."""
    mode = theme.icons
    if mode == ICONS_ORIGINAL or pixmap.isNull():
        return pixmap
    key = (pixmap.cacheKey(), mode, theme.text, theme.accent, theme.panel, theme.style.light, round(pixmap.devicePixelRatio(), 2))
    if key in _STYLED:
        return _STYLED[key]
    ratio = pixmap.devicePixelRatio()
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    w, h = image.width(), image.height()
    if mode == ICONS_MONO:
        tr, tg, tb = theme.text
        dark_text = sum(theme.text) < 384

        def ink(luma: float, a: int) -> tuple[int, int, int, int]:
            shade = (1 - luma) if dark_text else luma  # keep the drawing: light parts lighter on dark panels
            return tr, tg, tb, round(a * (0.30 + 0.70 * shade))

        image = _recolour(image, ink)
    elif mode in (ICONS_ACCENT, ICONS_NEON):
        ar, ag, ab = theme.accent

        def tint(luma: float, a: int) -> tuple[int, int, int, int]:
            k = 0.45 + 0.75 * luma
            return min(255, round(ar * k)), min(255, round(ag * k)), min(255, round(ab * k)), a

        image = _recolour(image, tint)
        if mode == ICONS_NEON:  # a soft halo around the shape
            glow = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            glow.fill(Qt.transparent)
            painter = QPainter(glow)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            halo = image.scaled(max(1, w // 5), max(1, h // 5), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            painter.setOpacity(0.55)
            painter.drawImage(QRectF(0, 0, w, h), halo)
            painter.setOpacity(1.0)
            painter.drawImage(QRectF(w * 0.08, h * 0.08, w * 0.84, h * 0.84), image)
            painter.end()
            image = glow
    elif mode == ICONS_PIXEL:
        cells = max(10, min(w, h) // 3)
        small = image.scaled(cells, cells, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        image = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    elif mode == ICONS_PLATE:
        plate = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        plate.fill(Qt.transparent)
        painter = QPainter(plate)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0.5, 0.5, w - 1, h - 1)
        light = theme.style.light or sum(theme.panel) > 384
        fill = QColor(255, 255, 255, 240) if light else QColor(*theme.text, 34)
        painter.setPen(QPen(QColor(0, 0, 0, 30) if light else QColor(255, 255, 255, 40), max(1.0, ratio)))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, w * 0.23, h * 0.23)
        inset = w * 0.17
        painter.drawImage(QRectF(inset, inset, w - 2 * inset, h - 2 * inset), image)
        painter.end()
        image = plate
    result = QPixmap.fromImage(image)
    result.setDevicePixelRatio(ratio)
    if len(_STYLED) > 600:
        _STYLED.clear()
    _STYLED[key] = result
    return result


def pixmap_for(path: str, theme: Theme, size: int, ratio: float = 1.0) -> QPixmap:
    """Picture for an app, file or folder at ``size`` logical pixels, sharp on scaled displays, in the style's look."""
    icon = system_icon(path)
    if icon is not None:
        return styled_icon(icon, theme, size, ratio)
    return initials_pixmap(display_name(path), theme, size, ratio)


def styled_icon(icon: QIcon, theme: Theme, size: int, ratio: float = 1.0) -> QPixmap:
    pixels = max(1, round(size * ratio))
    pixmap = icon.pixmap(QSize(pixels, pixels))
    if pixmap.width() != pixels:
        pixmap = pixmap.scaled(pixels, pixels, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pixmap.setDevicePixelRatio(ratio)
    return stylize(pixmap, theme)
