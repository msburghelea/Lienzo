"""How a panel is painted: glass, solid or nothing, and everything around it.

The style decides; this file only draws. Order, from the back:
shadow → glow → blurred wallpaper → panel colour → accent wash → texture →
gloss and sheen → border → bevel.

Shadows and glows need room outside the panel, so with them the panel is drawn
a few pixels inside the window (``body_rect``).
"""

from __future__ import annotations

import random
from dataclasses import replace
from functools import lru_cache

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from ..core.style import (
    BORDER_ACCENT,
    BORDER_TEXT,
    DOTS,
    GRAIN,
    GRID,
    HARD_SHADOW,
    NO_SHADOW,
    NO_TEXTURE,
    PAPER,
    SCANLINES,
    SOFT_SHADOW,
    Theme,
)
from .backdrop import Backdrop
from .painting import qcolor

HARD_OFFSET = 6
SOFT_MARGIN = 6
GLOW_MARGIN = 6


def body_rect(area: QRectF, theme: Theme, scale: float = 1.0) -> QRectF:
    """Where the panel itself goes inside ``area`` (room left for shadow and glow)."""
    style = theme.style
    left = top = right = bottom = 0.0
    if style.shadow == HARD_SHADOW:
        right = bottom = HARD_OFFSET * scale
    elif style.shadow == SOFT_SHADOW:
        left = top = right = SOFT_MARGIN * scale * 0.6
        bottom = SOFT_MARGIN * scale
    if style.glow > 0:
        pad = GLOW_MARGIN * scale
        left, top, right, bottom = max(left, pad), max(top, pad), max(right, pad), max(bottom, pad)
    return QRectF(area).adjusted(left, top, -right, -bottom)


@lru_cache(maxsize=64)
def texture_tile(texture: str, rgb: tuple[int, int, int], light: bool) -> QPixmap | None:
    """A small repeating picture for a texture, in the colour that shows on this panel."""
    if texture == NO_TEXTURE:
        return None
    size = {GRAIN: 96, PAPER: 128, SCANLINES: 4, DOTS: 10, GRID: 18}.get(texture, 32)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    ink = QColor(*rgb)
    if texture in (GRAIN, PAPER):
        rng = random.Random(7)
        painter.setPen(Qt.NoPen)
        for _ in range(size * size // (5 if texture == GRAIN else 3)):
            ink.setAlpha(rng.randint(6, 22 if texture == GRAIN else 16))
            painter.setBrush(ink)
            painter.drawRect(QRectF(rng.random() * size, rng.random() * size, 1, 1))
        if texture == PAPER:  # a few fibres
            for _ in range(14):
                ink.setAlpha(rng.randint(8, 18))
                painter.setPen(QPen(ink, 0.6))
                x, y = rng.random() * size, rng.random() * size
                painter.drawLine(QPointF(x, y), QPointF(x + rng.uniform(-9, 9), y + rng.uniform(-3, 3)))
    elif texture == SCANLINES:
        ink.setAlpha(34 if not light else 18)
        painter.fillRect(QRectF(0, 0, size, 1), ink)
    elif texture == DOTS:
        ink.setAlpha(46 if not light else 36)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(ink)
        painter.drawEllipse(QPointF(size / 2, size / 2), 1.1, 1.1)
    elif texture == GRID:
        ink.setAlpha(26)
        painter.setPen(QPen(ink, 1))
        painter.drawLine(0, 0, size, 0)
        painter.drawLine(0, 0, 0, size)
    painter.end()
    return pixmap


def paint_panel(painter: QPainter, area: QRectF, theme: Theme, radius: float, backdrop: Backdrop | None = None,
                where: QRect | None = None, *, scale: float = 1.0, outside: bool = True) -> QRectF:  # fmt: skip
    """Paint a whole panel inside ``area``; returns the rectangle of the panel body.

    ``outside=False``: no shadow or glow, the panel fills ``area`` (the bar and the
    portals are too thin to give up room around them: their icons would stick out).
    """
    style = theme.style
    if not outside:
        theme = replace(theme, style=replace(style, shadow=NO_SHADOW, glow=0.0))
        style = theme.style
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    body = body_rect(QRectF(area), theme, scale).adjusted(0.5, 0.5, -0.5, -0.5)
    radius = min(radius, body.height() / 2, body.width() / 2)
    path = QPainterPath()
    path.addRoundedRect(body, radius, radius)
    solid_like = theme.panel_alpha > 0.0

    # ----------------------------------------------------------- around it
    if style.shadow == HARD_SHADOW and solid_like:
        shadow = QPainterPath()
        offset = HARD_OFFSET * scale
        shadow.addRoundedRect(body.translated(offset, offset), radius, radius)
        painter.fillPath(shadow, qcolor(theme.text, 0.95))
    elif style.shadow == SOFT_SHADOW and solid_like:
        for step in range(5, 0, -1):  # a cheap blur: wider and fainter rings
            grow = step * 1.2 * scale
            ring = QPainterPath()
            ring.addRoundedRect(body.adjusted(-grow * 0.6, -grow * 0.3, grow * 0.6, grow), radius + grow, radius + grow)
            painter.fillPath(ring, QColor(0, 0, 0, round(14 + (5 - step) * 7)))
    if style.glow > 0:
        for step in range(5, 0, -1):
            pen = QPen(qcolor(theme.accent, style.glow * 0.16 * (6 - step) / 5), step * 2.2 * scale)
            painter.strokePath(path, pen)

    # ------------------------------------------------------------- the panel
    painter.setClipPath(path)
    if theme.blurred and backdrop is not None and where is not None and backdrop.covers(where):
        backdrop.paint(painter, QRectF(area), where)
    painter.fillPath(path, qcolor(theme.panel, theme.panel_alpha))
    if style.gradient > 0 and solid_like:
        wash = QLinearGradient(body.topLeft(), body.bottomRight())
        wash.setColorAt(0.0, qcolor(theme.accent, style.gradient * 0.75))
        wash.setColorAt(0.55, qcolor(theme.accent, style.gradient * 0.18))
        wash.setColorAt(1.0, qcolor(theme.accent, 0.0))
        painter.fillPath(path, wash)
    tile = texture_tile(style.texture, theme.text, style.light or sum(theme.panel) > 384)
    if tile is not None and solid_like:
        brush = QBrush(tile)
        if scale != 1.0:
            brush.setTransform(brush.transform().scale(max(scale, 0.5), max(scale, 0.5)))
        painter.fillPath(path, brush)
    if style.gloss > 0 and solid_like:
        top = QRectF(body.x(), body.y(), body.width(), body.height() * 0.48)
        gloss = QLinearGradient(top.topLeft(), top.bottomLeft())
        gloss.setColorAt(0.0, QColor(255, 255, 255, round(255 * style.gloss * 0.85)))
        gloss.setColorAt(1.0, QColor(255, 255, 255, round(255 * style.gloss * 0.25)))
        painter.fillRect(top, gloss)
    if style.highlight_alpha > 0:
        sheen = QLinearGradient(QPointF(0, body.y()), QPointF(0, body.y() + body.height() * 0.6))
        sheen.setColorAt(0.0, QColor(255, 255, 255, round(255 * style.highlight_alpha)))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillPath(path, sheen)
    painter.setClipping(False)

    # ------------------------------------------------------------ the edges
    if style.border_alpha > 0 and style.border_width > 0:
        if style.border_tint == BORDER_ACCENT:
            color = qcolor(theme.accent, style.border_alpha)
        elif style.border_tint == BORDER_TEXT:
            color = qcolor(theme.text, style.border_alpha)
        else:
            color = QColor(255, 255, 255, round(255 * style.border_alpha))
        width = style.border_width * scale
        inner = body.adjusted(width / 2 - 0.5, width / 2 - 0.5, -width / 2 + 0.5, -width / 2 + 0.5)
        edge = QPainterPath()
        edge.addRoundedRect(inner, max(0.0, radius - width / 2), max(0.0, radius - width / 2))
        painter.setPen(QPen(color, width))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(edge)
    if style.bevel and radius <= 4:  # square edges only: on a round shape a bevel makes no sense
        width = max(1.0, 2 * scale)
        light, dark = QColor(255, 255, 255, 235), QColor(0, 0, 0, 150)
        r = body.adjusted(width / 2, width / 2, -width / 2, -width / 2)
        painter.setPen(QPen(light, width, Qt.SolidLine, Qt.FlatCap))
        painter.drawLine(r.topLeft(), r.topRight())
        painter.drawLine(r.topLeft(), r.bottomLeft())
        painter.setPen(QPen(dark, width, Qt.SolidLine, Qt.FlatCap))
        painter.drawLine(r.bottomLeft(), r.bottomRight())
        painter.drawLine(r.topRight(), r.bottomRight())
    painter.restore()
    return body
