"""The symbols of the bar, drawn by hand so they look the same on every Windows.

Every symbol is designed on a 24 x 24 grid and scaled to the rectangle given.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

START, DESKTOP, SETTINGS, CHEVRON_UP, SHOW_DESKTOP = "inicio", "escritorio", "ajustes", "mostrar", "minimizar"
SEARCH, TASK_VIEW = "buscar", "vista-tareas"
WIFI, CABLE, OFFLINE, SPEAKER, BATTERY = "wifi", "cable", "sin-red", "altavoz", "bateria"
SUN, MOON, PARTLY_DAY, PARTLY_NIGHT, CLOUD, FOG, RAIN, SNOW, STORM = (
    "sol", "luna", "nubes-sol", "nubes-luna", "nubes", "niebla", "lluvia", "nieve", "tormenta",
)  # fmt: skip
SUN_COLOR = QColor(255, 196, 64)
MOON_COLOR = QColor(220, 226, 255)


def _cloud(painter: QPainter, x: float, y: float, scale: float, fill: QColor) -> None:
    """A cloud whose bottom-left corner is at (x, y)."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(x, y - 6 * scale, 16 * scale, 6 * scale), 3 * scale, 3 * scale)
    path.addEllipse(QPointF(x + 5.5 * scale, y - 6 * scale), 4 * scale, 4 * scale)
    path.addEllipse(QPointF(x + 10.5 * scale, y - 7.5 * scale), 5 * scale, 5 * scale)
    painter.setPen(Qt.NoPen)
    painter.setBrush(fill)
    painter.drawPath(path.simplified())


def _sun(painter: QPainter, centre: QPointF, radius: float) -> None:
    painter.setPen(QPen(SUN_COLOR, 1.6, Qt.SolidLine, Qt.RoundCap))
    for index in range(8):
        angle = index * math.pi / 4
        inner, outer = radius + 2.2, radius + 4.4
        painter.drawLine(
            QPointF(centre.x() + inner * math.cos(angle), centre.y() + inner * math.sin(angle)),
            QPointF(centre.x() + outer * math.cos(angle), centre.y() + outer * math.sin(angle)),
        )
    painter.setPen(Qt.NoPen)
    painter.setBrush(SUN_COLOR)
    painter.drawEllipse(centre, radius, radius)


def _moon(painter: QPainter, centre: QPointF, radius: float) -> None:
    disc = QPainterPath()
    disc.addEllipse(centre, radius, radius)
    bite = QPainterPath()
    bite.addEllipse(QPointF(centre.x() + radius * 0.75, centre.y() - radius * 0.45), radius * 0.95, radius * 0.95)
    painter.setPen(Qt.NoPen)
    painter.setBrush(MOON_COLOR)
    painter.drawPath(disc.subtracted(bite))


def paint_glyph(painter: QPainter, kind: str, rect: QRectF, color: QColor, level: float | None = None) -> None:
    """Draw ``kind`` inside the square ``rect``. ``level`` (0-1) is the charge of the battery."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    side = min(rect.width(), rect.height())
    painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    painter.scale(side / 24, side / 24)
    stroke = QPen(color, 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(stroke)
    painter.setBrush(Qt.NoBrush)
    if kind == START:  # four tiles
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        for x, y in ((3, 3), (13, 3), (3, 13), (13, 13)):
            painter.drawRoundedRect(QRectF(x, y, 8, 8), 2, 2)
    elif kind == DESKTOP:  # a screen on its stand
        painter.drawRoundedRect(QRectF(3, 4.5, 18, 12), 2.2, 2.2)
        painter.drawLine(QPointF(12, 16.5), QPointF(12, 20))
        painter.drawLine(QPointF(8, 20), QPointF(16, 20))
    elif kind == SETTINGS:  # two sliders
        painter.setBrush(color)
        for y, knob in ((8, 15), (16, 9)):
            painter.drawLine(QPointF(4, y), QPointF(20, y))
            painter.drawEllipse(QPointF(knob, y), 2.4, 2.4)
    elif kind == CHEVRON_UP:
        painter.drawPolyline([QPointF(6, 15), QPointF(12, 9), QPointF(18, 15)])
    elif kind == SHOW_DESKTOP:  # everything goes down to the floor
        painter.drawPolyline([QPointF(7, 7.5), QPointF(12, 12.5), QPointF(17, 7.5)])
        painter.drawLine(QPointF(5, 18.5), QPointF(19, 18.5))
    elif kind == SEARCH:
        painter.drawEllipse(QPointF(10.5, 10.5), 6, 6)
        painter.drawLine(QPointF(15, 15), QPointF(20, 20))
    elif kind == TASK_VIEW:  # two windows, one behind the other
        painter.drawRoundedRect(QRectF(3, 7, 13, 11), 2, 2)
        painter.drawPolyline([QPointF(8, 4), QPointF(19, 4), QPointF(21, 6), QPointF(21, 14)])
    elif kind == WIFI:
        for radius, start in ((15.0, 45), (10.0, 45), (5.0, 45)):
            painter.drawArc(QRectF(12 - radius, 19 - radius, 2 * radius, 2 * radius), start * 16, 90 * 16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(12, 18.5), 1.6, 1.6)
    elif kind == CABLE:  # a screen with its cable, as Windows shows a wired connection
        painter.drawRoundedRect(QRectF(3, 4, 18, 12), 2, 2)
        painter.drawLine(QPointF(12, 16), QPointF(12, 20))
        painter.drawLine(QPointF(7, 20), QPointF(17, 20))
    elif kind == OFFLINE:  # a globe crossed out
        painter.drawEllipse(QPointF(11, 12), 7.5, 7.5)
        painter.drawLine(QPointF(3.5, 12), QPointF(18.5, 12))
        painter.drawEllipse(QRectF(8, 4.5, 6, 15))
        painter.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(17, 17), QPointF(22, 22))
        painter.drawLine(QPointF(22, 17), QPointF(17, 22))
    elif kind == SPEAKER:
        body = QPainterPath()
        body.moveTo(3, 9.5)
        body.lineTo(7, 9.5)
        body.lineTo(12, 5)
        body.lineTo(12, 19)
        body.lineTo(7, 14.5)
        body.lineTo(3, 14.5)
        body.closeSubpath()
        painter.drawPath(body)
        painter.drawArc(QRectF(9, 8, 8, 8), -50 * 16, 100 * 16)
        painter.drawArc(QRectF(8, 4.5, 14, 15), -50 * 16, 100 * 16)
    elif kind == BATTERY:
        painter.drawRoundedRect(QRectF(2.5, 7, 17, 10), 2.2, 2.2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(20, 10, 2, 4), 0.8, 0.8)
        fill = max(0.0, min(1.0, level if level is not None else 1.0))
        if fill > 0:
            painter.drawRoundedRect(QRectF(4.5, 9, 13 * fill, 6), 1.2, 1.2)
    elif kind in (SUN, MOON):
        (_sun if kind == SUN else _moon)(painter, QPointF(12, 12), 5 if kind == SUN else 7)
    elif kind in (PARTLY_DAY, PARTLY_NIGHT):
        (_sun if kind == PARTLY_DAY else _moon)(painter, QPointF(15, 9), 4 if kind == PARTLY_DAY else 5)
        _cloud(painter, 2.5, 20, 1.05, QColor(235, 238, 245))
    elif kind in (CLOUD, FOG, RAIN, SNOW, STORM):
        cloud_color = QColor(235, 238, 245) if kind in (CLOUD, FOG) else QColor(190, 198, 214)
        _cloud(painter, 3, 15 if kind != CLOUD else 18, 1.1, cloud_color)
        if kind == RAIN:
            painter.setPen(QPen(QColor(110, 180, 240), 1.8, Qt.SolidLine, Qt.RoundCap))
            for x in (8, 12.5, 17):
                painter.drawLine(QPointF(x, 17.5), QPointF(x - 1.5, 21.5))
        elif kind == SNOW:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(240, 246, 255))
            for x, y in ((8, 18.5), (12.5, 21), (17, 18.5)):
                painter.drawEllipse(QPointF(x, y), 1.4, 1.4)
        elif kind == STORM:
            bolt = QPainterPath()
            bolt.moveTo(13, 15.5)
            bolt.lineTo(9.5, 20)
            bolt.lineTo(12.5, 20)
            bolt.lineTo(10.5, 23.5)
            bolt.lineTo(15.5, 18.5)
            bolt.lineTo(12.5, 18.5)
            bolt.lineTo(14.5, 15.5)
            bolt.closeSubpath()
            painter.setPen(Qt.NoPen)
            painter.setBrush(SUN_COLOR)
            painter.drawPath(bolt)
        elif kind == FOG:
            painter.setPen(QPen(QColor(200, 206, 220), 1.8, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(4, 18.5), QPointF(20, 18.5))
            painter.drawLine(QPointF(6, 21.5), QPointF(18, 21.5))
    painter.restore()
