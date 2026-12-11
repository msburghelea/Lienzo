"""Folder preview: a small glass window with what is inside a folder.

It opens with the preview gesture (Ctrl + click by default) on a folder in
Lienzo's own views (the desktop window, portals), in Explorer windows and on
the Windows desktop. Inside it works like a portal: open, enter subfolders,
drag files out or in; and the same gesture on a subfolder opens another
preview beside it. A preview is dragged from its header and the pin keeps it
open until its × is pressed.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.peek import popup_rect
from ..core.peek_win32 import FolderFinder, make_mouse_watcher
from ..core.style import Theme
from . import fonts
from .backdrop import Backdrop
from .folder_view import FolderView, open_folder
from .painting import css
from .foreground import GraceMixin, bring_to_front
from .panel import PinButton, paint_glass

log = logging.getLogger("lienzo")

SIZE = (460, 400)


class PeekPopup(GraceMixin, QWidget):
    """One preview. A folder inside it opens another preview beside it (the same gesture)."""

    message = Signal(str)
    focus_lost = Signal()
    closed = Signal(object)

    def __init__(self, theme: Theme, backdrop: Backdrop | None = None) -> None:
        # Like the desktop popup: a tool window, not a Qt popup (Windows only lets the program
        # in use grab the mouse, and when the preview comes from Explorer that is Explorer).
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(*SIZE)
        self.pinned = False
        self.folder: Path | None = None
        self._press: QPoint | None = None
        self._origin = QPoint()
        self.title = QLabel()
        self.pin = PinButton(self)
        self.pin.clicked.connect(self.toggle_pinned)
        self.open_button = QPushButton("Abrir")
        self.open_button.setCursor(Qt.PointingHandCursor)
        self.open_button.setToolTip("Abrir esta carpeta en el Explorador")
        self.open_button.clicked.connect(self.open_in_explorer)
        self.close_button = QPushButton("×")
        self.close_button.setCursor(Qt.PointingHandCursor)
        self.close_button.setToolTip("Cerrar")
        self.close_button.clicked.connect(self.close)
        self.view = FolderView(Path.home())
        self.view.navigated.connect(self._navigated)
        self.view.status.connect(self.message)
        header = QHBoxLayout()
        header.setContentsMargins(12, 0, 6, 0)
        header.setSpacing(6)
        header.addWidget(self.title, 1)
        header.addWidget(self.pin)
        header.addWidget(self.open_button)
        header.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 12, 8, 8)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.view, 1)
        self.set_theme(theme, backdrop)

    def set_theme(self, theme: Theme, backdrop: Backdrop | None = None) -> None:
        # Nearly solid and without the blurred wallpaper: a preview usually sits over other
        # windows and widgets, so a blur of the bare wallpaper would show things that are not there.
        self.theme = replace(theme, panel_alpha=max(theme.panel_alpha, 0.97))
        self.backdrop = None
        style = self.theme.style
        self.title.setFont(fonts.make(style.ui_fonts, 11, QFont.DemiBold, spacing=1.4))
        self.title.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)};")
        sheet = f"""
            QPushButton {{ color: {css(theme.text)}; background: {css(theme.text, 0.10)}; border: none; border-radius: 8px; padding: 4px 12px; }}
            QPushButton:hover {{ background: {css(theme.accent)}; color: {css(theme.on_accent)}; }}
            """
        for button in (self.open_button, self.close_button):
            button.setFont(fonts.make(style.ui_fonts, 12 if button is self.open_button else 15, QFont.Medium))
            button.setStyleSheet(sheet)
        self.close_button.setFixedSize(28, 26)
        self.close_button.setStyleSheet(sheet.replace("padding: 4px 12px", "padding: 0"))
        self.view.set_theme(self.theme)
        self.update()

    # ------------------------------------------------------------------ show
    def show_folder(self, folder: Path, cursor: QPoint) -> None:
        folder = Path(folder)
        self.view.set_root(folder)
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x, y, w, h = popup_rect((cursor.x(), cursor.y()), SIZE, (area.x(), area.y(), area.width(), area.height()))
        self.setGeometry(x, y, w, h)
        self.show()
        self.start_grace()
        bring_to_front(self)
        self.view.search.setFocus()
        self._navigated(folder)

    def _navigated(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.title.setText((self.folder.name or str(self.folder)).upper())
        self.title.setToolTip(str(self.folder))

    def toggle_pinned(self) -> None:
        self.pinned = not self.pinned
        self.pin.update()
        self.pin.setToolTip("Soltar: se cerrará al hacer clic fuera" if self.pinned else "Fijar: no se cierra hasta que pulses ×")

    def open_in_explorer(self) -> None:
        if self.folder is not None:
            folder = self.folder
            if not self.pinned:
                self.close()
            try:
                open_folder(folder)
            except OSError as exc:
                self.message.emit(f"No se ha podido abrir {folder.name}: {exc.strerror or exc}")

    # ----------------------------------------------------------------- move
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._origin = self.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is not None:
            delta = event.globalPosition().toPoint() - self._press
            if delta.manhattanLength() >= 3:
                self.setCursor(Qt.SizeAllCursor)
                self.move(self._origin + delta)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._press is not None:
            self._press = None
            self.unsetCursor()
        super().mouseReleaseEvent(event)

    # ---------------------------------------------------------------- events
    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate and not self.in_grace():
            self.focus_lost.emit()
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.closed.emit(self)
        super().closeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_glass(painter, self.rect(), self.theme, self.theme.radius, None, QRect(self.pos(), self.size()))


def to_logical(x: int, y: int) -> QPoint:
    """A point in screen pixels (as the mouse hook gives it) in Qt's coordinates."""
    for screen in QGuiApplication.screens():
        ratio = screen.devicePixelRatio()
        origin = screen.geometry().topLeft()
        if QRect(origin, screen.geometry().size() * ratio).contains(x, y):
            return QPoint(origin.x() + round((x - origin.x()) / ratio), origin.y() + round((y - origin.y()) / ratio))
    return QPoint(x, y)


class PeekService(QObject):
    """The gesture outside Lienzo: watches the mouse and finds the folder under it."""

    requested = Signal(str, QPoint)  # folder, where (Qt coordinates)
    pressed = Signal(QPoint)  # any other click anywhere (to close the preview)
    _seen = Signal(int, int, int, str)  # from the hook's thread
    _press = Signal(int, int)

    def __init__(self, gesture: Callable[[], str | None], desktop_folders: Callable[[], list[Path]], *,
                 watcher_factory=make_mouse_watcher, finder: FolderFinder | None = None, delay: int = 80) -> None:  # fmt: skip
        super().__init__()
        self.finder = finder or FolderFinder(desktop_folders)
        self.delay = delay
        self._seen.connect(self._on_seen, Qt.QueuedConnection)
        self._press.connect(lambda x, y: self.pressed.emit(to_logical(x, y)), Qt.QueuedConnection)
        self.watcher = watcher_factory(gesture, self._seen.emit, self._press.emit)

    def start(self) -> bool:
        return self.watcher is not None and self.watcher.start()

    def stop(self) -> None:
        if self.watcher is not None:
            self.watcher.stop()

    def _on_seen(self, x: int, y: int, hwnd: int, cls: str) -> None:
        # Give Explorer a moment to handle the click (Ctrl + click moves its focus to the item).
        QTimer.singleShot(self.delay, lambda: self.resolve(x, y, hwnd, cls))

    def resolve(self, x: int, y: int, hwnd: int, cls: str) -> None:
        folder = self.finder.folder_at(x, y, hwnd, cls)
        if folder is not None:
            self.requested.emit(str(folder), to_logical(x, y))
