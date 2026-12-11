"""The window every widget lives in: a frameless pane of glass on the desktop."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..core.config import WidgetConfig
from ..core.desktop import freeze_z_order
from ..core.geometry import Rect, keep_inside, snap_position
from ..core.layouts import NAMES, SIZES
from ..core.style import Theme
from . import fonts
from .backdrop import Backdrop
from .painting import qcolor
from .surface import paint_panel

WINDOW_FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnBottomHint | Qt.NoDropShadowWindowHint
CLOSE_SIZE = 22
DRAG_THRESHOLD = 4
WINDOWS_MESSAGE = b"windows_generic_MSG"  # how Qt labels the native events of a top-level window


class WidgetWindow(QWidget):
    """Base class: paints the glass, follows the theme and can be moved.

    A widget is dragged from any part that is not a control (its title, its
    background), with no mode to turn on. The pin that appears on hover fixes
    it where it is; edit mode can still move a pinned one, and hide any.
    """

    kind = ""
    extra_flags = Qt.WindowType(0)  # e.g. the bar must not take the keyboard focus
    room_for_effects = True  # False: no shadow or glow around it, the panel fills the whole window
    z_frozen = False  # set by DesktopLayer while Windows is showing the desktop
    moved = Signal()  # the user dropped it somewhere else (cfg.x / cfg.y already updated)
    pin_changed = Signal()  # pinned or unpinned (cfg.options already updated)
    options_changed = Signal()  # something kept in cfg.options changed: save it
    hide_requested = Signal(object)
    style_menu_requested = Signal(QPoint)  # right click in edit mode: the style of this widget
    message = Signal(str)

    def __init__(self, cfg: WidgetConfig, theme: Theme, backdrop: Backdrop | None = None, area: Rect | None = None) -> None:
        super().__init__(None, WINDOW_FLAGS | self.extra_flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)  # widgets are rarely the active window
        self.setWindowTitle(f"Lienzo · {NAMES.get(self.kind, self.kind)}")
        self.cfg = cfg
        self.theme = theme
        self.backdrop = backdrop
        self._area = area
        self._overlay = _EditOverlay(self)
        self._overlay.hide()
        self._press: QPoint | None = None  # direct drag: global position of the press
        self._origin = QPoint()
        self._dragging = False
        self.setFixedSize(*SIZES[self.kind])
        self.move(cfg.x, cfg.y)
        self.build()
        self.pin = PinButton(self)
        self.pin.clicked.connect(lambda: self.set_pinned(not self.pinned))
        self.pin.hide()
        self.apply_theme()

    # ------------------------------------------------------------ for subclasses
    def build(self) -> None:
        """Create the content. Called once."""

    def apply_theme(self) -> None:
        """Re-read colours and fonts from ``self.theme``. Called on every theme change."""

    def corner_radius(self) -> float:
        return float(self.theme.radius)

    # ------------------------------------------------------------------- theme
    def set_theme(self, theme: Theme, backdrop: Backdrop | None) -> None:
        self.theme = theme
        self.backdrop = backdrop
        self.apply_theme()
        self.update()

    def title_font(self) -> QFont:
        return fonts.make(self.theme.style.ui_fonts, 11, QFont.DemiBold, spacing=1.4)

    # ------------------------------------------------------------ direct move
    @property
    def pinned(self) -> bool:
        return bool(self.cfg.options.get("fijado"))

    def set_pinned(self, pinned: bool) -> None:
        if pinned:
            self.cfg.options["fijado"] = True
        else:
            self.cfg.options.pop("fijado", None)
        self.pin.update()
        self.pin_changed.emit()

    def can_move(self) -> bool:
        """Whether it can be dragged now (the bar, as a taskbar, cannot; an open portal neither)."""
        return True

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and not self.pinned and self.can_move():
            self._press = event.globalPosition().toPoint()
            self._origin = self.pos()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is not None:
            delta = event.globalPosition().toPoint() - self._press
            if self._dragging or delta.manhattanLength() >= DRAG_THRESHOLD:
                if not self._dragging:
                    self._dragging = True
                    self.setCursor(Qt.SizeAllCursor)
                x, y = keep_inside(self._origin.x() + delta.x(), self._origin.y() + delta.y(), self.width(), self.height(), self.area())
                self.move(x, y)
                return
        super().mouseMoveEvent(event)

    def finish_drag(self, event) -> bool:  # noqa: ANN001
        """End a direct drag on release. True if there was one (the release is used up)."""
        if event.button() != Qt.LeftButton or self._press is None:
            return False
        dragged = self._dragging
        self._press = None
        self._dragging = False
        if dragged:
            self.unsetCursor()
            self.drop_at(self.x(), self.y())
        return dragged

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if not self.finish_drag(event):
            super().mouseReleaseEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        if not self.edit_mode and self.can_pin():
            self.pin.place()
            self.pin.show()
            self.pin.raise_()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.pin.hide()
        super().leaveEvent(event)

    def can_pin(self) -> bool:
        return self.can_move() or self.pinned

    # --------------------------------------------------------------- edit mode
    @property
    def edit_mode(self) -> bool:
        return self._overlay.isVisible()

    def set_edit_mode(self, enabled: bool) -> None:
        if enabled:
            self.pin.hide()
        self._overlay.setGeometry(self.rect())
        self._overlay.setVisible(enabled)
        if enabled:
            self._overlay.raise_()

    def area(self) -> Rect:
        """The zone this widget may occupy: the screen it is on, minus the taskbar."""
        if self._area is not None:
            return self._area
        screen = self.screen()
        if screen is None:
            return (0, 0, 1920, 1080)
        rect = screen.availableGeometry()
        return rect.x(), rect.y(), rect.width(), rect.height()

    def drop_at(self, x: int, y: int) -> None:
        """Finish a move: snap, store and tell the app."""
        x, y = snap_position(x, y, self.width(), self.height(), self.area())
        self.move(x, y)
        self.cfg.x, self.cfg.y = x, y
        self.update()
        self.moved.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._overlay.setGeometry(self.rect())
        if hasattr(self, "pin"):
            self.pin.place()
        super().resizeEvent(event)

    def moveEvent(self, event) -> None:  # noqa: N802
        if self.backdrop is not None:
            self.update()  # the piece of desktop behind the glass has changed
        super().moveEvent(event)

    def nativeEvent(self, event_type, message):  # noqa: N802, ANN001, ANN201
        """While Windows is showing the desktop nobody restacks a widget, not even Qt."""
        if WidgetWindow.z_frozen and bytes(event_type) == WINDOWS_MESSAGE:
            try:
                freeze_z_order(int(message))
            except Exception:  # noqa: BLE001  (a Windows message must never break the widget)
                pass
        return False, 0

    # ------------------------------------------------------------------- paint
    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_glass(painter, self.rect(), self.theme, self.corner_radius(), self.backdrop, QRect(self.pos(), self.size()), outside=self.room_for_effects)


def paint_glass(painter: QPainter, area: QRect, theme: Theme, radius: float, backdrop: Backdrop | None, where: QRect, *, outside: bool = True) -> None:
    """A panel filling ``area`` as the style says. ``where`` is the same rectangle in screen coordinates."""
    paint_panel(painter, QRectF(area), theme, radius, backdrop, where, outside=outside)


class PinButton(QWidget):
    """The pin at the top of a widget (on hover): fixes it where it is, or frees it again."""

    SIZE = 22
    clicked = Signal()

    def __init__(self, window: WidgetWindow) -> None:
        super().__init__(window)
        self._window = window
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False

    def place(self) -> None:
        self.move((self._window.width() - self.SIZE) // 2, 3)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.setToolTip("Soltar: se podrá mover" if self._window.pinned else "Fijar aquí")
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()  # never starts a drag of the widget

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            self.setToolTip("Soltar: se podrá mover" if self._window.pinned else "Fijar aquí")

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self._window.theme
        pinned = self._window.pinned
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.accent) if pinned else qcolor(theme.text, 0.22 if self._hover else 0.12))
        painter.drawEllipse(QRectF(1, 1, self.SIZE - 2, self.SIZE - 2))
        paint_pin(painter, QRectF(0, 0, self.SIZE, self.SIZE), qcolor(theme.on_accent) if pinned else qcolor(theme.text, 0.9))


def paint_pin(painter: QPainter, rect: QRectF, color: QColor) -> None:
    """A push pin, drawn (no icon font needed)."""
    c = rect.center()
    unit = rect.width() / 22
    painter.save()
    painter.translate(c)
    painter.rotate(45)
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(QRectF(-3.2 * unit, -6.5 * unit, 6.4 * unit, 2.2 * unit), unit, unit)  # head
    painter.drawRect(QRectF(-2.0 * unit, -4.5 * unit, 4.0 * unit, 4.8 * unit))  # body
    painter.drawRoundedRect(QRectF(-4.4 * unit, 0.0, 8.8 * unit, 1.8 * unit), unit * 0.8, unit * 0.8)  # collar
    pen = QPen(color, 1.4 * unit, Qt.SolidLine, Qt.RoundCap)
    painter.setPen(pen)
    painter.drawLine(QPointF(0, 1.8 * unit), QPointF(0, 6.8 * unit))  # needle
    painter.restore()


class _EditOverlay(QWidget):
    """Covers a widget in edit mode: drag it to move, × to take it off the desktop."""

    def __init__(self, window: WidgetWindow) -> None:
        super().__init__(window)
        self._window = window
        self._press: QPoint | None = None  # global position of the press
        self._origin = QPoint()
        self._dragging = False
        self.setCursor(Qt.SizeAllCursor)
        self.setMouseTracking(True)
        self.setToolTip("Arrastra para mover · clic derecho: su estilo")

    def _close_rect(self) -> QRect:
        return QRect(self.width() - CLOSE_SIZE - 10, 10, CLOSE_SIZE, CLOSE_SIZE)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._origin = self._window.pos()
            self._dragging = False

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is None:
            over_close = self._close_rect().contains(event.position().toPoint())
            self.setCursor(Qt.PointingHandCursor if over_close else Qt.SizeAllCursor)
            return
        delta = event.globalPosition().toPoint() - self._press
        if not self._dragging and delta.manhattanLength() < DRAG_THRESHOLD:
            return
        self._dragging = True
        window = self._window
        x, y = keep_inside(self._origin.x() + delta.x(), self._origin.y() + delta.y(), window.width(), window.height(), window.area())
        window.move(x, y)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self._window.style_menu_requested.emit(event.globalPos())

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton or self._press is None:
            return
        self._press = None
        if self._dragging:
            self._dragging = False
            self._window.drop_at(self._window.x(), self._window.y())
        elif self._close_rect().contains(event.position().toPoint()):
            self._window.hide_requested.emit(self._window)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self._window.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        radius = min(self._window.corner_radius(), rect.height() / 2)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(path, qcolor(theme.panel, 0.35))
        pen = QPen(qcolor(theme.accent), 2, Qt.DashLine)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.drawPath(path)

        close = QRectF(self._close_rect())
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.accent))
        painter.drawEllipse(close)
        painter.setPen(QPen(qcolor(theme.on_accent), 1.8, Qt.SolidLine, Qt.RoundCap))
        inset = 7.0
        painter.drawLine(close.topLeft() + QPointF(inset, inset), close.bottomRight() - QPointF(inset, inset))
        painter.drawLine(close.topRight() + QPointF(-inset, inset), close.bottomLeft() - QPointF(-inset, inset))
