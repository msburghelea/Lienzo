"""The app wheel: a ring of your apps around the mouse, opened with a shortcut.

Point at one and click (or use the arrows and Enter, or a number). The apps
are the ones pinned in the bar, plus a few useful places.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from ..core.style import Theme
from . import fonts
from .icons import pixmap_for
from .painting import qcolor
from .surface import paint_panel

SIZE = 440
RING = 150  # radius of the circle of icons
CENTER = 62  # radius of the hole in the middle
ICON = 40
SEARCH = "::buscar"


@dataclass(frozen=True)
class WheelItem:
    name: str
    target: str  # a path to open, or an action (SEARCH)


def sector_at(point: QPointF, center: QPointF, count: int) -> int | None:
    """Which item a point is pointing at (the first one is at the top, clockwise)."""
    dx, dy = point.x() - center.x(), point.y() - center.y()
    if count == 0 or math.hypot(dx, dy) < CENTER:
        return None
    angle = (math.degrees(math.atan2(dx, -dy)) + 360 + 180 / count) % 360
    return int(angle // (360 / count)) % count


class AppWheel(QWidget):
    chosen = Signal(object)  # WheelItem

    def __init__(self, theme: Theme, items: Callable[[], list[WheelItem]]) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(SIZE, SIZE)
        self.setMouseTracking(True)
        self.theme = theme
        self.source = items
        self.items: list[WheelItem] = []
        self.icons: list[QPixmap] = []
        self.hovered: int | None = None

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.update()

    def center(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2)

    def item_point(self, index: int) -> QPointF:
        angle = math.radians(index * 360 / max(1, len(self.items)))
        return QPointF(self.center().x() + RING * math.sin(angle), self.center().y() - RING * math.cos(angle))

    # ------------------------------------------------------------------ show
    def popup_at(self, point: QPoint | None = None) -> None:
        self.items = self.source()[:12]
        ratio = self.devicePixelRatioF()
        self.icons = [pixmap_for(item.target, self.theme, ICON, ratio) if item.target != SEARCH else QPixmap() for item in self.items]
        self.hovered = 0 if self.items else None
        point = point or QCursor.pos()
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = max(area.left(), min(point.x() - SIZE // 2, area.right() - SIZE))
        y = max(area.top(), min(point.y() - SIZE // 2, area.bottom() - SIZE))
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self.update()

    def toggle(self) -> None:
        self.close() if self.isVisible() else self.popup_at()

    def choose(self, index: int | None) -> None:
        if index is None or not 0 <= index < len(self.items):
            self.close()
            return
        item = self.items[index]
        self.close()
        self.chosen.emit(item)

    # ---------------------------------------------------------------- input
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = sector_at(event.position(), self.center(), len(self.items))
        if index != self.hovered and index is not None:
            self.hovered = index
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        distance = math.hypot(event.position().x() - self.center().x(), event.position().y() - self.center().y())
        if distance > SIZE / 2:
            self.close()  # outside the ring
            return
        self.choose(sector_at(event.position(), self.center(), len(self.items)))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        count = len(self.items)
        if key == Qt.Key_Escape:
            self.close()
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.choose(self.hovered)
        elif key in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Tab) and count:
            self.hovered = ((self.hovered or 0) + 1) % count
            self.update()
        elif key in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Backtab) and count:
            self.hovered = ((self.hovered or 0) - 1) % count
            self.update()
        elif Qt.Key_1 <= key <= Qt.Key_9:
            self.choose(key - Qt.Key_1)
        else:
            super().keyPressEvent(event)

    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate:
            self.close()
        return super().event(event)

    # ----------------------------------------------------------------- paint
    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        from dataclasses import replace

        solid = replace(theme, panel_alpha=max(theme.panel_alpha, 0.9))
        ring = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        paint_panel(painter, ring, solid, ring.width() / 2)
        center = self.center()
        count = len(self.items)
        if self.hovered is not None and count:
            span = 360 / count
            start = 90 - self.hovered * span - span / 2  # Qt angles: counter-clockwise from 3 o'clock
            outer = QRectF(center.x() - SIZE / 2 + 20, center.y() - SIZE / 2 + 20, SIZE - 40, SIZE - 40)
            inner = QRectF(center.x() - CENTER, center.y() - CENTER, CENTER * 2, CENTER * 2)
            path = QPainterPath()
            path.arcMoveTo(outer, start)
            path.arcTo(outer, start, span)
            path.arcTo(inner, start + span, -span)
            path.closeSubpath()
            painter.fillPath(path, qcolor(theme.accent, 0.28))
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.text, 0.06))
        painter.drawEllipse(center, CENTER, CENTER)
        for index, item in enumerate(self.items):
            point = self.item_point(index)
            box = QRectF(point.x() - ICON / 2, point.y() - ICON / 2, ICON, ICON)
            if item.target == SEARCH:
                painter.setPen(qcolor(theme.text))
                painter.setFont(fonts.make(theme.style.ui_fonts, 24, QFont.DemiBold))
                painter.drawText(box, Qt.AlignCenter, "⌕")
            elif index < len(self.icons) and not self.icons[index].isNull():
                painter.drawPixmap(box.toRect(), self.icons[index])
            painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
            painter.setFont(fonts.make(theme.style.ui_fonts, 10, QFont.DemiBold))
            if index < 9:
                painter.drawText(QRectF(point.x() + ICON / 2 - 4, point.y() - ICON / 2 - 8, 14, 14), Qt.AlignCenter, str(index + 1))
        if self.hovered is not None and count:
            painter.setPen(qcolor(theme.text))
            painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.DemiBold))
            name = self.items[self.hovered].name
            text = painter.fontMetrics().elidedText(name, Qt.ElideRight, CENTER * 2 - 12)
            painter.drawText(QRectF(center.x() - CENTER, center.y() - CENTER, CENTER * 2, CENTER * 2), Qt.AlignCenter, text)
        elif not count:
            painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
            painter.setFont(fonts.make(theme.style.ui_fonts, 12))
            painter.drawText(QRect(0, 0, SIZE, SIZE), Qt.AlignCenter | Qt.TextWordWrap, "Ancla apps\nen la barra")
