"""The window every widget lives in: a frameless pane of glass on the desktop."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..core.config import WidgetConfig
from ..core.desktop import freeze_z_order
from ..core.geometry import Rect, keep_inside, snap_position
from ..core.layouts import NAMES, SIZES
from ..core.style import Theme
from . import fonts
from .backdrop import Backdrop
from .painting import qcolor

WINDOW_FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnBottomHint | Qt.NoDropShadowWindowHint
CLOSE_SIZE = 22
DRAG_THRESHOLD = 4
WINDOWS_MESSAGE = b"windows_generic_MSG"  # how Qt labels the native events of a top-level window


class WidgetWindow(QWidget):
    """Base class: paints the glass, follows the theme and can be moved in edit mode."""

    kind = ""
    extra_flags = Qt.WindowType(0)  # e.g. the bar must not take the keyboard focus
    z_frozen = False  # set by DesktopLayer while Windows is showing the desktop
    moved = Signal()  # the user dropped it somewhere else (cfg.x / cfg.y already updated)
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
        self.setFixedSize(*SIZES[self.kind])
        self.move(cfg.x, cfg.y)
        self.build()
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

    # --------------------------------------------------------------- edit mode
    @property
    def edit_mode(self) -> bool:
        return self._overlay.isVisible()

    def set_edit_mode(self, enabled: bool) -> None:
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
        paint_glass(painter, self.rect(), self.theme, self.corner_radius(), self.backdrop, QRect(self.pos(), self.size()))


def paint_glass(painter: QPainter, area: QRect, theme: Theme, radius: float, backdrop: Backdrop | None, where: QRect) -> None:
    """A pane of glass filling ``area``. ``where`` is the same rectangle in screen coordinates."""
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    rect = QRectF(area).adjusted(0.5, 0.5, -0.5, -0.5)
    radius = min(radius, rect.height() / 2)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)

    painter.setClipPath(path)
    if theme.blurred and backdrop is not None and backdrop.covers(where):
        backdrop.paint(painter, QRectF(area), where)
    painter.fillPath(path, qcolor(theme.panel, theme.panel_alpha))

    sheen = QLinearGradient(QPointF(0, 0), QPointF(0, rect.height() * 0.6))
    sheen.setColorAt(0.0, QColor(255, 255, 255, round(255 * theme.style.highlight_alpha)))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillPath(path, sheen)

    painter.setClipping(False)
    painter.setPen(QPen(QColor(255, 255, 255, round(255 * theme.style.border_alpha)), 1))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)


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
