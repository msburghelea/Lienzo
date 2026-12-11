"""The icons of the notification area, in a panel over the bar (like the ^ of Windows)."""

from __future__ import annotations

import sys
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QLabel, QVBoxLayout, QWidget

from ..core.geometry import Rect, keep_inside
from ..core.style import Theme
from ..core.tray import DOUBLE, LEFT, RIGHT, TrayIcon
from . import fonts
from .backdrop import Backdrop
from .painting import css, qcolor
from .icons import stylize
from .panel import paint_glass

ICON = 20
CELL = 42
COLUMNS = 6
MIN_WIDTH = 220  # room for the title even with one icon
GAP = 10


def hicon_image(hicon: int, size: int = 32) -> QImage | None:
    """The picture of a Windows icon handle, with its transparency. ``None`` elsewhere or on failure."""
    if sys.platform != "win32" or not hicon:
        return None
    try:
        return _hicon_image(hicon, size)
    except Exception:  # noqa: BLE001  (a broken icon must not break the bar)
        return None


def _hicon_image(hicon: int, size: int) -> QImage | None:
    import ctypes
    from ctypes import wintypes

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32  # type: ignore[attr-defined]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]  # fmt: skip

    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    user32.DrawIconEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON, ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT]

    def draw(flags: int) -> bytes:
        header = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=size, biHeight=-size, biPlanes=1, biBitCount=32)
        dc = gdi32.CreateCompatibleDC(None)
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        old = gdi32.SelectObject(dc, bitmap)
        try:
            ctypes.memset(bits, 0, size * size * 4)
            user32.DrawIconEx(dc, 0, 0, hicon, size, size, 0, None, flags)
            return ctypes.string_at(bits, size * size * 4)
        finally:
            gdi32.SelectObject(dc, old)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(dc)

    DI_MASK, DI_IMAGE, DI_NORMAL = 1, 2, 3
    colour = bytearray(draw(DI_NORMAL))
    if not any(colour[3::4]):  # an old icon without alpha: transparency comes from its mask
        mask = draw(DI_MASK)
        colour = bytearray(draw(DI_IMAGE))
        for index in range(0, len(colour), 4):
            transparent = mask[index] > 127  # white in the mask = see-through
            colour[index + 3] = 0 if transparent else 255
            if transparent:
                colour[index : index + 3] = b"\0\0\0"
    image = QImage(bytes(colour), size, size, size * 4, QImage.Format_ARGB32_Premultiplied)
    return image.copy()


class TrayButton(QAbstractButton):
    """One icon. Left, right and double click reach its program."""

    activated = Signal(object, str, QPoint)  # icon, button, centre on screen

    def __init__(self, icon: TrayIcon, image: QImage | None, theme: Theme) -> None:
        super().__init__()
        self.icon, self.theme = icon, theme
        self.pixmap = QPixmap.fromImage(image) if image is not None and not image.isNull() else None
        self.setFixedSize(CELL, CELL)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(icon.tip or "Icono de la bandeja")
        self._pressed = None

    def _centre(self) -> QPoint:
        return self.mapToGlobal(self.rect().center())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = event.button()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != self._pressed or not self.rect().contains(event.position().toPoint()):
            self._pressed = None
            return
        self._pressed = None
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.icon, LEFT, self._centre())
        elif event.button() == Qt.RightButton:
            self.activated.emit(self.icon, RIGHT, self._centre())

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.icon, DOUBLE, self._centre())

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.underMouse():
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(self.theme.text, 0.12))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 8, 8)
        target = QRectF((self.width() - ICON) / 2, (self.height() - ICON) / 2, ICON, ICON)
        pixmap = self.pixmap
        if pixmap is not None and self.theme.icons not in ("original", "placa"):
            pixmap = stylize(pixmap, self.theme)  # status icons keep their shape; the colour follows the style (cached)
        if pixmap is not None:
            painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
        else:  # no picture: a dot, so the icon can still be clicked
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(self.theme.text, 0.6))
            painter.drawEllipse(target.adjusted(6, 6, -6, -6))


class TrayPopup(QWidget):
    """A small panel with every tray icon. ``host`` is the tray host (Windows or a test double)."""

    def __init__(self, host, theme: Theme, backdrop: Backdrop | None = None,  # noqa: ANN001
                 image_for: Callable[[TrayIcon], QImage | None] | None = None) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)
        self.host, self.theme, self.backdrop = host, theme, backdrop
        self.image_for = image_for or (lambda icon: hicon_image(icon.hicon))
        self._images: dict[tuple[object, int], QImage | None] = {}
        self.buttons: list[TrayButton] = []
        self.title = QLabel("BANDEJA")
        self.empty = QLabel("Ningún programa tiene icono en la bandeja")
        self.empty.setAlignment(Qt.AlignCenter)
        self.grid = QGridLayout()
        self.grid.setSpacing(2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addLayout(self.grid)
        layout.addWidget(self.empty)
        self.set_theme(theme, backdrop)

    def set_theme(self, theme: Theme, backdrop: Backdrop | None) -> None:
        self.theme, self.backdrop = theme, backdrop
        self.title.setFont(fonts.make(theme.style.ui_fonts, 11, QFont.DemiBold, spacing=1.4))
        self.title.setStyleSheet(f"color: {css(theme.text, theme.style.dim_alpha)};")
        self.empty.setFont(fonts.make(theme.style.ui_fonts, 13))
        self.empty.setStyleSheet(f"color: {css(theme.text, theme.style.dim_alpha)};")
        for button in self.buttons:
            button.theme = theme
        self.update()

    def _image(self, icon: TrayIcon) -> QImage | None:
        key = (icon.key, icon.revision)
        if key not in self._images:
            self._images[key] = self.image_for(icon)
        return self._images[key]

    def reload(self) -> None:
        for button in self.buttons:
            self.grid.removeWidget(button)
            button.deleteLater()
        icons = self.host.icons() if self.host is not None else []
        wanted = {(icon.key, icon.revision) for icon in icons}
        self._images = {key: image for key, image in self._images.items() if key in wanted}
        self.buttons = []
        for index, icon in enumerate(icons):
            button = TrayButton(icon, self._image(icon), self.theme)
            button.activated.connect(self._activate)
            self.grid.addWidget(button, index // COLUMNS, index % COLUMNS)
            self.buttons.append(button)
        self.empty.setVisible(not icons)
        columns = max(1, min(COLUMNS, len(icons)))
        rows = max(1, (len(icons) + COLUMNS - 1) // COLUMNS)
        width = max(28 + columns * (CELL + 2), MIN_WIDTH if icons else 280)
        height = 12 + 14 + 8 + (rows * (CELL + 2) if icons else 40) + 14
        self.setFixedSize(width, height)

    def _activate(self, icon: TrayIcon, button: str, centre: QPoint) -> None:
        ratio = self.devicePixelRatioF()
        self.close()  # like Windows: the panel goes away, the program's menu or window shows
        self.host.click(icon, button, round(centre.x() * ratio), round(centre.y() * ratio))

    def place_over(self, anchor: QRect, area: Rect) -> QPoint:
        x = anchor.center().x() - self.width() // 2
        y = anchor.top() - GAP - self.height()
        return QPoint(*keep_inside(x, y, self.width(), self.height(), area))

    def open_over(self, anchor: QRect, area: Rect) -> None:
        self.reload()
        self.move(self.place_over(anchor, area))
        self.show()
        self.raise_()
        self.activateWindow()

    def refresh_if_open(self) -> None:
        if self.isVisible():
            position = self.geometry().bottomLeft()
            centre = self.geometry().center().x()
            self.reload()
            self.move(centre - self.width() // 2, position.y() - self.height() + 1)

    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate:
            self.close()
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.size()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_glass(painter, self.rect(), self.theme, min(self.theme.radius, 18), self.backdrop, QRect(self.pos(), self.size()))
