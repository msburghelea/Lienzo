"""The few symbols of the bar, drawn by hand so they look the same on every Windows."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

START, DESKTOP, SETTINGS, CHEVRON_UP, SHOW_DESKTOP = "inicio", "escritorio", "ajustes", "mostrar", "minimizar"


def paint_glyph(painter: QPainter, kind: str, rect: QRectF, color: QColor) -> None:
    """Draw ``kind`` inside the square ``rect``."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    side = min(rect.width(), rect.height())
    painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    painter.scale(side / 24, side / 24)  # every symbol is designed on a 24 x 24 grid
    stroke = QPen(color, 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    if kind == START:  # four tiles
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        for x, y in ((3, 3), (13, 3), (3, 13), (13, 13)):
            painter.drawRoundedRect(QRectF(x, y, 8, 8), 2, 2)
    elif kind == DESKTOP:  # a screen on its stand
        painter.setPen(stroke)
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(3, 4.5, 18, 12), 2.2, 2.2)
        painter.drawLine(QPointF(12, 16.5), QPointF(12, 20))
        painter.drawLine(QPointF(8, 20), QPointF(16, 20))
    elif kind == SETTINGS:  # two sliders
        painter.setPen(stroke)
        painter.setBrush(color)
        for y, knob in ((8, 15), (16, 9)):
            painter.drawLine(QPointF(4, y), QPointF(20, y))
            painter.drawEllipse(QPointF(knob, y), 2.4, 2.4)
    elif kind == CHEVRON_UP:
        painter.setPen(stroke)
        painter.drawPolyline([QPointF(6, 15), QPointF(12, 9), QPointF(18, 15)])
    elif kind == SHOW_DESKTOP:  # everything goes down to the floor
        painter.setPen(stroke)
        painter.drawPolyline([QPointF(7, 7.5), QPointF(12, 12.5), QPointF(17, 7.5)])
        painter.drawLine(QPointF(5, 18.5), QPointF(19, 18.5))
    painter.restore()
