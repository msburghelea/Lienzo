"""Five ways to show Lienzo's menu (``core/navigation.py`` says what is in it).

* ``RadialNav``: a wheel around the mouse; sections first, then their entries.
* ``SaoNav``: like the menu of Sword Art Online: a column of round buttons
  that falls into place, and the list of the chosen one beside it.
* ``GridNav``: full screen, like macOS Launchpad, with tabs and a search box.
* ``PaletteNav``: a command palette: type and pick.
* ``SideNav``: a panel that slides in from the right edge.

All of them: Esc or a click outside closes; Enter opens; arrows move; things
like «Apagar» need a second click.
"""

from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QLineEdit, QWidget

from ..core.navigation import (
    GRID,
    PALETTE,
    SAO,
    SIDE,
    WHEEL,
    NavEntry,
    NavSection,
    search,
)
from ..core.style import Theme
from . import fonts
from .foreground import GraceMixin, bring_to_front
from .icons import initials_pixmap, pixmap_for
from .painting import css, qcolor
from .surface import paint_panel

FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint


def entry_pixmap(entry: NavEntry, theme: Theme, size: int, ratio: float) -> QPixmap:
    return pixmap_for(entry.icon, theme, size, ratio) if entry.icon else initials_pixmap(entry.name, theme, size, ratio)


def paint_section_icon(painter: QPainter, key: str, rect: QRectF, color: QColor) -> None:
    """Small drawn icons for the sections (no icon font needed)."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    s = min(rect.width(), rect.height())
    painter.translate(rect.center().x() - s / 2, rect.center().y() - s / 2)
    u = s / 24
    pen = QPen(color, 1.9 * u, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    if key == "apps":
        for x, y in ((4, 4), (13, 4), (4, 13), (13, 13)):
            painter.drawRoundedRect(QRectF(x * u, y * u, 7 * u, 7 * u), 2 * u, 2 * u)
    elif key == "carpetas":
        path = QPainterPath()
        path.moveTo(3 * u, 7 * u)
        path.lineTo(3 * u, 19 * u)
        path.lineTo(21 * u, 19 * u)
        path.lineTo(21 * u, 9 * u)
        path.lineTo(11 * u, 9 * u)
        path.lineTo(9 * u, 6 * u)
        path.lineTo(4 * u, 6 * u)
        path.closeSubpath()
        painter.drawPath(path)
    elif key == "widgets":
        painter.drawRoundedRect(QRectF(3 * u, 4 * u, 10 * u, 16 * u), 2.5 * u, 2.5 * u)
        painter.drawRoundedRect(QRectF(15 * u, 4 * u, 6 * u, 7 * u), 2 * u, 2 * u)
        painter.drawRoundedRect(QRectF(15 * u, 13 * u, 6 * u, 7 * u), 2 * u, 2 * u)
    elif key == "estilo":
        painter.drawEllipse(QPointF(12 * u, 12 * u), 9 * u, 9 * u)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        for x, y in ((8, 9), (12, 7), (16, 9), (15, 14)):
            painter.drawEllipse(QPointF(x * u, y * u), 1.5 * u, 1.5 * u)
    elif key == "lienzo":
        painter.drawEllipse(QPointF(12 * u, 12 * u), 3.5 * u, 3.5 * u)
        for index in range(8):
            angle = math.radians(index * 45)
            painter.drawLine(QPointF(12 * u + 6.5 * u * math.cos(angle), 12 * u + 6.5 * u * math.sin(angle)),
                             QPointF(12 * u + 9 * u * math.cos(angle), 12 * u + 9 * u * math.sin(angle)))  # fmt: skip
    elif key == "sistema":
        painter.drawArc(QRectF(4.5 * u, 5 * u, 15 * u, 15 * u), 125 * 16, 290 * 16)
        painter.drawLine(QPointF(12 * u, 3 * u), QPointF(12 * u, 11 * u))
    else:
        painter.drawEllipse(QPointF(12 * u, 12 * u), 8 * u, 8 * u)
    painter.restore()


class Navigator(GraceMixin, QWidget):
    """What all the shapes share: opening, closing, running an entry."""

    style_key = ""
    ran = Signal(str)  # the name of what was run (tests, messages)

    def __init__(self, theme: Theme) -> None:
        super().__init__(None, FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.theme = theme
        self.sections: list[NavSection] = []
        self.armed: NavEntry | None = None  # asked «¿Seguro?» about this one

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.update()

    def solid(self) -> Theme:
        return replace(self.theme, panel_alpha=max(self.theme.panel_alpha, 0.94))

    def open_menu(self, sections: list[NavSection], point: QPoint | None = None) -> None:
        self.sections = [s for s in sections if s.entries]
        self.armed = None
        self.prepare(QCursor.pos() if point is None else point)
        self.show()
        self.start_grace()
        bring_to_front(self)
        self.setFocus()
        self.update()

    def close_if_outside(self, point: QPoint) -> None:
        """A click anywhere else (seen by the mouse watcher, even if Windows never gave us the focus)."""
        if self.isVisible() and not self.in_grace() and not self.frameGeometry().contains(point):
            self.close()

    def prepare(self, point: QPoint) -> None:
        """Size and place the window, reset the selection."""

    def screen_area(self, point: QPoint) -> QRect:
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    def run(self, entry: NavEntry | None) -> None:
        if entry is None:
            return
        if entry.confirm and self.armed is not entry:
            self.armed = entry
            self.update()
            return
        self.armed = None
        self.close()
        self.ran.emit(entry.name)
        entry.run()

    def label(self, entry: NavEntry) -> str:
        return "¿Seguro? Otra vez" if entry is self.armed else entry.name

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate and not self.in_grace():
            self.close()
        return super().event(event)


# ===================================================================== wheel
class RadialNav(Navigator):
    style_key = WHEEL
    SIZE, RING, HOLE, ICON = 460, 160, 64, 40

    def __init__(self, theme: Theme) -> None:
        super().__init__(theme)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.section: NavSection | None = None  # None: the ring of sections
        self.hovered: int | None = 0
        self._icons: dict[int, QPixmap] = {}

    def items(self) -> list:
        return (self.section.entries if self.section else self.sections)[:12]

    def prepare(self, point: QPoint) -> None:
        self.section, self.hovered, self._icons = None, 0, {}
        area = self.screen_area(point)
        self.move(max(area.left(), min(point.x() - self.SIZE // 2, area.right() - self.SIZE)),
                  max(area.top(), min(point.y() - self.SIZE // 2, area.bottom() - self.SIZE)))  # fmt: skip

    def center(self) -> QPointF:
        return QPointF(self.SIZE / 2, self.SIZE / 2)

    def point_of(self, index: int) -> QPointF:
        angle = math.radians(index * 360 / max(1, len(self.items())))
        return QPointF(self.center().x() + self.RING * math.sin(angle), self.center().y() - self.RING * math.cos(angle))

    def sector_at(self, pos: QPointF) -> int | None:
        count = len(self.items())
        dx, dy = pos.x() - self.center().x(), pos.y() - self.center().y()
        if not count or math.hypot(dx, dy) < self.HOLE:
            return None
        angle = (math.degrees(math.atan2(dx, -dy)) + 360 + 180 / count) % 360
        return int(angle // (360 / count)) % count

    def choose(self, index: int | None) -> None:
        items = self.items()
        if index is None or not 0 <= index < len(items):
            return
        if self.section is None:
            self.section, self.hovered, self._icons = items[index], 0, {}
            self.update()
        else:
            self.run(items[index])

    def back(self) -> None:
        if self.section is None:
            self.close()
        else:
            index = self.sections.index(self.section)
            self.section, self.hovered, self._icons = None, index, {}
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = self.sector_at(event.position())
        if index is not None and index != self.hovered:
            self.hovered = index
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if event.button() == Qt.RightButton:
            self.back()
            return
        if math.hypot(pos.x() - self.center().x(), pos.y() - self.center().y()) > self.SIZE / 2:
            self.close()
        elif self.sector_at(pos) is None:
            self.back()  # the middle: one level up
        else:
            self.choose(self.sector_at(pos))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key, count = event.key(), len(self.items())
        if key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.choose(self.hovered)
        elif key in (Qt.Key_Backspace, Qt.Key_Left) and self.section is not None:
            self.back()
        elif key in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Tab) and count:
            self.hovered = ((self.hovered or 0) + 1) % count
            self.update()
        elif key in (Qt.Key_Up, Qt.Key_Backtab, Qt.Key_Left) and count:
            self.hovered = ((self.hovered or 0) - 1) % count
            self.update()
        elif Qt.Key_1 <= key <= Qt.Key_9:
            self.choose(key - Qt.Key_1)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        ring = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        paint_panel(painter, ring, self.solid(), ring.width() / 2)
        center, items = self.center(), self.items()
        count = len(items)
        if self.hovered is not None and count:
            span = 360 / count
            start = 90 - self.hovered * span - span / 2
            outer = QRectF(22, 22, self.SIZE - 44, self.SIZE - 44)
            inner = QRectF(center.x() - self.HOLE, center.y() - self.HOLE, self.HOLE * 2, self.HOLE * 2)
            path = QPainterPath()
            path.arcMoveTo(outer, start)
            path.arcTo(outer, start, span)
            path.arcTo(inner, start + span, -span)
            path.closeSubpath()
            painter.fillPath(path, qcolor(theme.accent, 0.30))
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.text, 0.07))
        painter.drawEllipse(center, self.HOLE, self.HOLE)
        ratio = self.devicePixelRatioF()
        for index, item in enumerate(items):
            point = self.point_of(index)
            box = QRectF(point.x() - self.ICON / 2, point.y() - self.ICON / 2, self.ICON, self.ICON)
            if self.section is None:
                paint_section_icon(painter, item.key, box.adjusted(4, 4, -4, -4), qcolor(theme.text))
            else:
                if index not in self._icons:
                    self._icons[index] = entry_pixmap(item, theme, self.ICON, ratio)
                painter.drawPixmap(box.toRect(), self._icons[index])
                if item.checked:
                    painter.setBrush(qcolor(theme.accent))
                    painter.setPen(QPen(qcolor(theme.panel), 2))
                    painter.drawEllipse(QPointF(box.right() - 2, box.bottom() - 2), 5, 5)
            if index < 9:
                painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
                painter.setFont(fonts.make(theme.style.ui_fonts, 10, QFont.DemiBold))
                painter.drawText(QRectF(box.right() - 4, box.top() - 10, 14, 14), Qt.AlignCenter, str(index + 1))
        painter.setPen(qcolor(theme.text))
        painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.DemiBold))
        hole = QRectF(center.x() - self.HOLE, center.y() - self.HOLE, self.HOLE * 2, self.HOLE * 2)
        if self.hovered is not None and count:
            item = items[self.hovered]
            name = item.name if self.section is None else self.label(item)
            painter.drawText(hole.adjusted(6, 0, -6, -10), Qt.AlignCenter | Qt.TextWordWrap, painter.fontMetrics().elidedText(name, Qt.ElideRight, 220))
        if self.section is not None:
            painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
            painter.setFont(fonts.make(theme.style.ui_fonts, 10))
            painter.drawText(hole.adjusted(0, 0, 0, -16), Qt.AlignHCenter | Qt.AlignBottom, "← " + self.section.name)


# ======================================================================= SAO
class SaoNav(Navigator):
    """A column of round buttons falling into place; the chosen one opens its list beside it."""

    style_key = SAO
    BUTTON, GAP, ROW, LIST_W = 52, 14, 40, 300

    def __init__(self, theme: Theme) -> None:
        super().__init__(theme)
        self.selected = 0
        self.row = -1  # -1: on the column; otherwise the row of the list
        self.hover_row = -1
        self.progress = 1.0
        self._drop = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=420)
        self._drop.setEasingCurve(QEasingCurve.OutCubic)
        self._drop.valueChanged.connect(self._step)
        self._icons: dict[tuple[int, int], QPixmap] = {}

    def _step(self, value) -> None:  # noqa: ANN001
        self.progress = float(value)
        self.update()

    def entries(self) -> list[NavEntry]:
        return self.sections[self.selected].entries[:14] if self.sections else []

    def column_height(self) -> int:
        return len(self.sections) * (self.BUTTON + self.GAP)

    def prepare(self, point: QPoint) -> None:
        self.selected, self.row, self.hover_row, self._icons = 0, -1, -1, {}
        rows = max((len(s.entries[:14]) for s in self.sections), default=1)
        height = max(self.column_height(), 48 + rows * self.ROW) + 40
        width = 40 + self.BUTTON + 28 + self.LIST_W + 20
        self.setFixedSize(width, height)
        area = self.screen_area(point)
        self.move(max(area.left(), min(point.x() - 20 - self.BUTTON // 2, area.right() - width)),
                  max(area.top(), min(point.y() - 30, area.bottom() - height)))  # fmt: skip
        self.progress = 0.0
        self._drop.stop()
        self._drop.start()

    def button_rect(self, index: int) -> QRectF:
        stagger = max(0.0, min(1.0, self.progress * 1.8 - index * 0.14))
        y = 20 + index * (self.BUTTON + self.GAP) - (1 - stagger) * 46
        return QRectF(20, y, self.BUTTON, self.BUTTON)

    def list_rect(self) -> QRectF:
        top = max(8.0, self.button_rect(self.selected).center().y() - 26)
        height = 44 + len(self.entries()) * self.ROW + 10
        top = min(top, self.height() - height - 8)
        return QRectF(20 + self.BUTTON + 26, max(8.0, top), self.LIST_W, height)

    def row_rect(self, row: int) -> QRectF:
        box = self.list_rect()
        return QRectF(box.x() + 8, box.y() + 40 + row * self.ROW, box.width() - 16, self.ROW - 4)

    def hit(self, pos: QPointF) -> tuple[str, int]:
        for index in range(len(self.sections)):
            if self.button_rect(index).adjusted(-4, -4, 4, 4).contains(pos):
                return "boton", index
        for row in range(len(self.entries())):
            if self.row_rect(row).contains(pos):
                return "fila", row
        return "", -1

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        kind, index = self.hit(event.position())
        hover = index if kind == "fila" else -1
        if hover != self.hover_row:
            self.hover_row = hover
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        kind, index = self.hit(event.position())
        if kind == "boton":
            self.selected, self.row, self._icons = index, -1, {}
            self.update()
        elif kind == "fila":
            self.run(self.entries()[index])
        elif not self.list_rect().contains(event.position()):
            self.close()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key_Up, Qt.Key_Down):
            step = -1 if key == Qt.Key_Up else 1
            if self.row < 0 and self.sections:
                self.selected = (self.selected + step) % len(self.sections)
                self._icons = {}
            elif self.entries():
                self.row = (self.row + step) % len(self.entries())
            self.update()
        elif key == Qt.Key_Right and self.entries():
            self.row = max(self.row, 0)
            self.update()
        elif key in (Qt.Key_Left, Qt.Key_Backspace) and self.row >= 0:
            self.row = -1
            self.update()
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if self.row >= 0:
                self.run(self.entries()[self.row])
            elif self.entries():
                self.row = 0
                self.update()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        accent = qcolor(theme.accent)
        white = QColor(250, 250, 252)
        grey = QColor(120, 122, 130)
        # the column of round buttons
        for index, section in enumerate(self.sections):
            rect = self.button_rect(index)
            stagger = max(0.0, min(1.0, self.progress * 1.8 - index * 0.14))
            painter.setOpacity(stagger)
            chosen = index == self.selected
            painter.setPen(QPen(QColor(0, 0, 0, 40), 1))
            painter.setBrush(accent if chosen else white)
            painter.drawEllipse(rect)
            if not chosen:
                painter.setPen(QPen(QColor(210, 212, 220), 1.2))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(rect.adjusted(3, 3, -3, -3))
            paint_section_icon(painter, section.key, rect.adjusted(13, 13, -13, -13), white if chosen else grey)
        painter.setOpacity(1.0)
        if not self.sections or self.progress < 0.55:
            return
        # the list beside it, with the little pointer
        box = self.list_rect()
        painter.setOpacity(min(1.0, (self.progress - 0.55) / 0.3))
        button = self.button_rect(self.selected)
        tip = QPainterPath()
        y = min(max(button.center().y(), box.top() + 16), box.bottom() - 16)
        tip.moveTo(box.left() - 10, y)
        tip.lineTo(box.left() + 1, y - 9)
        tip.lineTo(box.left() + 1, y + 9)
        tip.closeSubpath()
        painter.fillPath(tip, white)
        panel = QPainterPath()
        panel.addRoundedRect(box, 6, 6)
        painter.fillPath(panel, QColor(250, 250, 252, 238))
        painter.setPen(QPen(QColor(0, 0, 0, 30), 1))
        painter.drawPath(panel)
        painter.setPen(QColor(60, 62, 70))
        painter.setFont(fonts.make(theme.style.ui_fonts, 12, QFont.Bold))
        painter.drawText(QRectF(box.x() + 16, box.y() + 8, box.width() - 32, 26), Qt.AlignLeft | Qt.AlignVCenter,
                         self.sections[self.selected].name.upper())  # fmt: skip
        painter.setPen(QPen(QColor(0, 0, 0, 30), 1))
        painter.drawLine(QPointF(box.x() + 12, box.y() + 36), QPointF(box.right() - 12, box.y() + 36))
        ratio = self.devicePixelRatioF()
        for row, entry in enumerate(self.entries()):
            rect = self.row_rect(row)
            active = row in (self.row, self.hover_row)
            if active:
                path = QPainterPath()
                path.addRoundedRect(rect, 4, 4)
                painter.fillPath(path, accent)
            key = (self.selected, row)
            if key not in self._icons:
                self._icons[key] = entry_pixmap(entry, theme, 24, ratio)
            painter.drawPixmap(QRect(int(rect.x() + 8), int(rect.center().y() - 12), 24, 24), self._icons[key])
            painter.setPen(white if active else QColor(40, 42, 50))
            painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.DemiBold if active else QFont.Medium))
            painter.drawText(rect.adjusted(42, 0, -30, 0), Qt.AlignLeft | Qt.AlignVCenter,
                             painter.fontMetrics().elidedText(self.label(entry), Qt.ElideRight, int(rect.width() - 74)))  # fmt: skip
            if entry.checked is not None:
                painter.setPen(QPen(white if active else accent, 2))
                painter.setBrush(white if active and entry.checked else (accent if entry.checked else Qt.NoBrush))
                painter.drawEllipse(QPointF(rect.right() - 14, rect.center().y()), 5, 5)
        painter.setOpacity(1.0)


# ====================================================================== grid
class GridNav(Navigator):
    """Full screen: tabs at the top, a search box, big tiles."""

    style_key = GRID
    TILE_W, TILE_H, ICON = 128, 118, 56

    def __init__(self, theme: Theme) -> None:
        super().__init__(theme)
        self.tab = -1  # -1: everything
        self.hovered = -1
        self.offset = 0  # scrolled down by the mouse wheel
        self.field = QLineEdit(self)
        self.field.setPlaceholderText("Buscar en Lienzo…")
        self.field.textChanged.connect(self._filtered)
        self.field.installEventFilter(self)
        self._icons: dict[int, QPixmap] = {}

    def prepare(self, point: QPoint) -> None:
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        self.tab, self.hovered, self._icons, self.offset = -1, -1, {}, 0
        self.field.clear()
        self.field.setGeometry(self.width() // 2 - 220, 48, 440, 40)
        self.field.setStyleSheet(
            f"QLineEdit {{ background: rgba(255,255,255,0.14); color: white; border: 1px solid rgba(255,255,255,0.25);"
            f" border-radius: 12px; padding: 0 16px; font-size: 16px; selection-background-color: {css(self.theme.accent)}; }}"
        )
        self.field.setFont(fonts.make(self.theme.style.ui_fonts, 15))

    def open_menu(self, sections, point=None) -> None:  # noqa: ANN001
        super().open_menu(sections, point)
        self.field.setFocus()

    def _filtered(self, _text: str) -> None:
        self.hovered, self._icons, self.offset = 0 if self.field.text().strip() else -1, {}, 0
        self.update()

    def wheelEvent(self, event) -> None:  # noqa: N802
        rows = math.ceil(len(self.shown()) / self.columns())
        visible = max(1, int((self.height() - 230) // self.TILE_H))
        limit = max(0, (rows - visible) * self.TILE_H)
        self.offset = max(0, min(limit, self.offset - event.angleDelta().y()))
        self.update()

    def shown(self) -> list[NavEntry]:
        text = self.field.text().strip()
        if text:
            return [entry for _, entry in search(self.sections, text)]
        if self.tab >= 0:
            return self.sections[self.tab].entries
        return [entry for section in self.sections for entry in section.entries]

    def tab_rects(self) -> list[QRectF]:
        names = ["Todo", *[s.name for s in self.sections]]
        widths = [max(80, len(n) * 9 + 30) for n in names]
        x = self.width() / 2 - (sum(widths) + 8 * (len(widths) - 1)) / 2
        rects = []
        for width in widths:
            rects.append(QRectF(x, 104, width, 32))
            x += width + 8
        return rects

    def columns(self) -> int:
        return max(1, min(8, int((self.width() - 120) // self.TILE_W)))

    def tile_rect(self, index: int) -> QRectF:
        columns = self.columns()
        left = self.width() / 2 - columns * self.TILE_W / 2
        return QRectF(left + (index % columns) * self.TILE_W, 170 + (index // columns) * self.TILE_H - self.offset, self.TILE_W, self.TILE_H)

    def visible_tile(self, rect: QRectF) -> bool:
        return rect.top() >= 150 and rect.bottom() <= self.height() - 50

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hovered = next((i for i in range(len(self.shown())) if self.visible_tile(self.tile_rect(i)) and self.tile_rect(i).contains(event.position())), -1)
        if hovered != self.hovered:
            self.hovered = hovered
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        for index, rect in enumerate(self.tab_rects()):
            if rect.contains(pos):
                self.tab, self._icons = index - 1, {}
                self.field.clear()
                self.update()
                return
        for index, entry in enumerate(self.shown()):
            if self.visible_tile(self.tile_rect(index)) and self.tile_rect(index).contains(pos):
                self.run(entry)
                return
        self.close()  # a click on nothing

    def eventFilter(self, obj, event) -> bool:  # noqa: N802, ANN001
        if obj is self.field and event.type() == QEvent.KeyPress:
            key, shown = event.key(), self.shown()
            if key in (Qt.Key_Return, Qt.Key_Enter) and shown:
                self.run(shown[max(0, self.hovered)])
                return True
            moves = {Qt.Key_Right: 1, Qt.Key_Left: -1, Qt.Key_Down: self.columns(), Qt.Key_Up: -self.columns()}
            if key in moves and shown and (key in (Qt.Key_Down, Qt.Key_Up) or not self.field.text()):
                self.hovered = max(0, min(len(shown) - 1, max(0, self.hovered) + moves[key]))
                rect = self.tile_rect(self.hovered)
                if rect.bottom() > self.height() - 50:
                    self.offset += int(rect.bottom() - (self.height() - 50))
                elif rect.top() < 150:
                    self.offset = max(0, self.offset - int(150 - rect.top()))
                self.update()
                return True
            if key == Qt.Key_Tab:
                self.tab = (self.tab + 2) % (len(self.sections) + 1) - 1
                self._icons = {}
                self.update()
                return True
            if key == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(8, 8, 14, 200))
        painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.DemiBold))
        for index, rect in enumerate(self.tab_rects()):
            chosen = index - 1 == self.tab and not self.field.text().strip()
            path = QPainterPath()
            path.addRoundedRect(rect, 16, 16)
            painter.fillPath(path, qcolor(theme.accent) if chosen else QColor(255, 255, 255, 26))
            painter.setPen(qcolor(theme.on_accent) if chosen else QColor(255, 255, 255, 220))
            painter.drawText(rect, Qt.AlignCenter, "Todo" if index == 0 else self.sections[index - 1].name)
        ratio = self.devicePixelRatioF()
        for index, entry in enumerate(self.shown()):
            rect = self.tile_rect(index)
            if not self.visible_tile(rect):
                continue
            if index == self.hovered:
                path = QPainterPath()
                path.addRoundedRect(rect.adjusted(6, 4, -6, -4), 18, 18)
                painter.fillPath(path, QColor(255, 255, 255, 34))
            if index not in self._icons:
                self._icons[index] = entry_pixmap(entry, theme, self.ICON, ratio)
            painter.drawPixmap(QRect(int(rect.center().x() - self.ICON / 2), int(rect.y() + 12), self.ICON, self.ICON), self._icons[index])
            if entry.checked:
                painter.setPen(QPen(QColor(8, 8, 14), 2))
                painter.setBrush(qcolor(theme.accent))
                painter.drawEllipse(QPointF(rect.center().x() + self.ICON / 2 - 2, rect.y() + 14 + self.ICON - 2), 7, 7)
            painter.setPen(QColor(255, 255, 255, 235))
            painter.setFont(fonts.make(theme.style.ui_fonts, 12, QFont.Medium))
            painter.drawText(QRectF(rect.x() + 6, rect.y() + 74, rect.width() - 12, 36), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                             painter.fontMetrics().elidedText(self.label(entry), Qt.ElideRight, int(rect.width() * 1.8)))  # fmt: skip
        painter.setPen(QColor(255, 255, 255, 140))
        painter.setFont(fonts.make(theme.style.ui_fonts, 12))
        painter.drawText(QRectF(0, self.height() - 40, self.width(), 24), Qt.AlignCenter, "Escribe para buscar · Tab cambia de pestaña · la rueda del ratón baja · Esc cierra")


# =================================================================== palette
class PaletteNav(Navigator):
    """A box to type in: everything Lienzo can do, filtered as you type."""

    style_key = PALETTE
    WIDTH, ROW, ROWS = 620, 42, 9

    def __init__(self, theme: Theme) -> None:
        super().__init__(theme)
        self.setFixedWidth(self.WIDTH)
        self.field = QLineEdit(self)
        self.field.setPlaceholderText("¿Qué quieres hacer?  (apps, carpetas, widgets, estilos…)")
        self.field.textChanged.connect(self._filtered)
        self.field.installEventFilter(self)
        self.selected = 0
        self._icons: dict[int, QPixmap] = {}

    def results(self) -> list[tuple[NavSection, NavEntry]]:
        return search(self.sections, self.field.text())

    def prepare(self, point: QPoint) -> None:
        self.field.clear()
        self.selected, self._icons = 0, {}
        self.field.setGeometry(18, 16, self.WIDTH - 36, 44)
        theme = self.theme
        self.field.setFont(fonts.make(theme.style.ui_fonts, 16))
        self.field.setStyleSheet(f"QLineEdit {{ background: transparent; border: none; color: {css(theme.text)}; selection-background-color: {css(theme.accent)}; }}")
        self._fit()
        area = self.screen_area(point)
        self.move(area.x() + (area.width() - self.WIDTH) // 2, area.y() + area.height() // 6)

    def open_menu(self, sections, point=None) -> None:  # noqa: ANN001
        super().open_menu(sections, point)
        self.field.setFocus()

    def _fit(self) -> None:
        rows = min(self.ROWS, len(self.results()))
        self.setFixedHeight(76 + rows * self.ROW + (10 if rows else 0))

    def _filtered(self, _text: str) -> None:
        self.selected, self._icons = 0, {}
        self._fit()
        self.update()

    def row_rect(self, row: int) -> QRectF:
        return QRectF(12, 72 + row * self.ROW, self.WIDTH - 24, self.ROW - 4)

    def first_row(self) -> int:
        return max(0, self.selected - self.ROWS + 1)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802, ANN001
        if obj is self.field and event.type() == QEvent.KeyPress:
            key, results = event.key(), self.results()
            if key in (Qt.Key_Down, Qt.Key_Up) and results:
                self.selected = (self.selected + (1 if key == Qt.Key_Down else -1)) % len(results)
                self._icons = {}
                self.update()
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter) and results:
                self.run(results[self.selected][1])
                return True
            if key == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        for row in range(min(self.ROWS, len(self.results()))):
            if self.row_rect(row).contains(event.position()) and self.first_row() + row != self.selected:
                self.selected = self.first_row() + row
                self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        results = self.results()
        for row in range(min(self.ROWS, len(results))):
            if self.row_rect(row).contains(event.position()):
                self.run(results[self.first_row() + row][1])
                return

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        paint_panel(painter, QRectF(self.rect()), self.solid(), min(theme.radius, 18))
        painter.setPen(QPen(qcolor(theme.text, 0.12), 1))
        painter.drawLine(QPointF(16, 66), QPointF(self.width() - 16, 66))
        results = self.results()
        start = self.first_row()
        ratio = self.devicePixelRatioF()
        for row, (section, entry) in enumerate(results[start : start + self.ROWS]):
            rect = self.row_rect(row)
            index = start + row
            if index == self.selected:
                path = QPainterPath()
                path.addRoundedRect(rect, 9, 9)
                painter.fillPath(path, qcolor(theme.accent, 0.30))
            if index not in self._icons:
                self._icons[index] = entry_pixmap(entry, theme, 24, ratio)
            painter.drawPixmap(QRect(int(rect.x() + 10), int(rect.center().y() - 12), 24, 24), self._icons[index])
            painter.setPen(qcolor(theme.text))
            painter.setFont(fonts.make(theme.style.ui_fonts, 14, QFont.Medium))
            painter.drawText(rect.adjusted(46, 0, -150, 0), Qt.AlignLeft | Qt.AlignVCenter,
                             painter.fontMetrics().elidedText(self.label(entry), Qt.ElideRight, int(rect.width() - 200)))  # fmt: skip
            painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
            painter.setFont(fonts.make(theme.style.ui_fonts, 12))
            tag = section.name + (" · activo" if entry.checked else "")
            painter.drawText(rect.adjusted(0, 0, -12, 0), Qt.AlignRight | Qt.AlignVCenter, tag)


# ================================================================= side panel
class SideNav(Navigator):
    """A panel that slides in from the right edge, every section one under another."""

    style_key = SIDE
    WIDTH, ROW, HEADER = 360, 38, 40

    def __init__(self, theme: Theme) -> None:
        super().__init__(theme)
        self.setFixedWidth(self.WIDTH)
        self.scroll = 0
        self.hovered: tuple[int, int] | None = None
        self.collapsed: set[str] = set()
        self._slide = QVariantAnimation(self, duration=220)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._slide.valueChanged.connect(lambda x: self.move(int(x), self.y()))
        self._icons: dict[tuple[int, int], QPixmap] = {}

    def prepare(self, point: QPoint) -> None:
        area = self.screen_area(point)
        self.setFixedHeight(area.height())
        self.scroll, self.hovered = 0, None
        self.move(area.right() + 1, area.y())
        self._slide.setStartValue(float(area.right() + 1))
        self._slide.setEndValue(float(area.right() + 1 - self.WIDTH))
        self._slide.start()

    def layout_rows(self) -> list[tuple[QRectF, int, int]]:
        """(rect, section, entry or -1 for the header)."""
        rows, y = [], 70 - self.scroll
        for s_index, section in enumerate(self.sections):
            rows.append((QRectF(14, y, self.WIDTH - 28, self.HEADER), s_index, -1))
            y += self.HEADER
            if section.key not in self.collapsed:
                for e_index in range(len(section.entries)):
                    rows.append((QRectF(14, y, self.WIDTH - 28, self.ROW - 2), s_index, e_index))
                    y += self.ROW
            y += 6
        return rows

    def wheelEvent(self, event) -> None:  # noqa: N802
        total = self.layout_rows()[-1][0].bottom() + self.scroll if self.sections else 0
        self.scroll = max(0, min(int(total - self.height() + 40), self.scroll - event.angleDelta().y() // 2))
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hovered = next(((s, e) for rect, s, e in self.layout_rows() if rect.contains(event.position())), None)
        if hovered != self.hovered:
            self.hovered = hovered
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        for rect, s_index, e_index in self.layout_rows():
            if rect.contains(event.position()):
                section = self.sections[s_index]
                if e_index < 0:
                    self.collapsed.symmetric_difference_update({section.key})
                    self.update()
                else:
                    self.run(section.entries[e_index])
                return
        if QRectF(self.WIDTH - 44, 18, 30, 30).contains(event.position()):
            self.close()

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        body = replace(self.solid(), style=replace(self.theme.style, shadow="ninguna", glow=0.0))
        paint_panel(painter, QRectF(self.rect()).adjusted(0, 0, 30, 0), body, min(theme.radius, 20))
        painter.setPen(qcolor(theme.text))
        painter.setFont(fonts.make(theme.style.display_fonts, 22, QFont.Bold if theme.style.display_bold else QFont.DemiBold))
        painter.drawText(QRectF(22, 18, 240, 34), Qt.AlignLeft | Qt.AlignVCenter, "Lienzo")
        painter.setFont(fonts.make(theme.style.ui_fonts, 18))
        painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
        painter.drawText(QRectF(self.WIDTH - 44, 18, 30, 30), Qt.AlignCenter, "×")
        painter.setClipRect(QRectF(0, 62, self.WIDTH, self.height() - 62))
        ratio = self.devicePixelRatioF()
        for rect, s_index, e_index in self.layout_rows():
            if rect.bottom() < 62 or rect.top() > self.height():
                continue
            section = self.sections[s_index]
            hovered = self.hovered == (s_index, e_index)
            if e_index < 0:
                paint_section_icon(painter, section.key, QRectF(rect.x() + 4, rect.y() + 9, 22, 22), qcolor(theme.accent))
                painter.setPen(qcolor(theme.text))
                painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.Bold))
                painter.drawText(rect.adjusted(36, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, section.name)
                painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
                painter.drawText(rect.adjusted(0, 0, -6, 0), Qt.AlignRight | Qt.AlignVCenter, "▸" if section.key in self.collapsed else "▾")
                continue
            entry = section.entries[e_index]
            if hovered:
                path = QPainterPath()
                path.addRoundedRect(rect, 9, 9)
                painter.fillPath(path, qcolor(theme.accent, 0.28))
            key = (s_index, e_index)
            if key not in self._icons:
                self._icons[key] = entry_pixmap(entry, theme, 22, ratio)
            painter.drawPixmap(QRect(int(rect.x() + 10), int(rect.center().y() - 11), 22, 22), self._icons[key])
            painter.setPen(qcolor(theme.text))
            painter.setFont(fonts.make(theme.style.ui_fonts, 13))
            painter.drawText(rect.adjusted(42, 0, -34, 0), Qt.AlignLeft | Qt.AlignVCenter,
                             painter.fontMetrics().elidedText(self.label(entry), Qt.ElideRight, int(rect.width() - 80)))  # fmt: skip
            if entry.checked is not None:
                track = QRectF(rect.right() - 34, rect.center().y() - 7, 26, 14)
                painter.setPen(Qt.NoPen)
                painter.setBrush(qcolor(theme.accent) if entry.checked else qcolor(theme.text, 0.2))
                painter.drawRoundedRect(track, 7, 7)
                painter.setBrush(QColor(255, 255, 255))
                painter.drawEllipse(QPointF(track.right() - 7 if entry.checked else track.left() + 7, track.center().y()), 5, 5)


NAVIGATORS: dict[str, type[Navigator]] = {WHEEL: RadialNav, SAO: SaoNav, GRID: GridNav, PALETTE: PaletteNav, SIDE: SideNav}
