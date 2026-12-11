"""Folder preview: a small glass window with what is inside a folder.

It opens with the preview gesture (Ctrl + click by default) on a folder in
Lienzo's own views (the desktop window, portals), in Explorer windows and on
the Windows desktop. Inside it works like a portal: open, enter subfolders,
drag files out or in; and the same gesture on a subfolder moves the preview
there.
"""

from __future__ import annotations

import logging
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
from .panel import paint_glass

log = logging.getLogger("lienzo")

SIZE = (460, 400)


class PeekPopup(QWidget):
    message = Signal(str)

    def __init__(self, theme: Theme, backdrop: Backdrop | None = None) -> None:
        # Like the desktop popup: a tool window, not a Qt popup (Windows only lets the program
        # in use grab the mouse, and when the preview comes from Explorer that is Explorer).
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.resize(*SIZE)
        self.theme, self.backdrop = theme, backdrop
        self.folder: Path | None = None
        self.title = QLabel()
        self.open_button = QPushButton("Abrir")
        self.open_button.setCursor(Qt.PointingHandCursor)
        self.open_button.setToolTip("Abrir esta carpeta en el Explorador")
        self.open_button.clicked.connect(self.open_in_explorer)
        self.view = FolderView(Path.home())
        self.view.navigated.connect(self._navigated)
        self.view.status.connect(self.message)
        header = QHBoxLayout()
        header.setContentsMargins(12, 0, 6, 0)
        header.addWidget(self.title, 1)
        header.addWidget(self.open_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 14, 8, 8)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.view, 1)
        self.set_theme(theme, backdrop)

    def set_theme(self, theme: Theme, backdrop: Backdrop | None = None) -> None:
        self.theme, self.backdrop = theme, backdrop
        style = theme.style
        self.title.setFont(fonts.make(style.ui_fonts, 11, QFont.DemiBold, spacing=1.4))
        self.title.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)};")
        self.open_button.setFont(fonts.make(style.ui_fonts, 12, QFont.Medium))
        self.open_button.setStyleSheet(
            f"""
            QPushButton {{ color: {css(theme.text)}; background: {css(theme.text, 0.10)}; border: none; border-radius: 8px; padding: 5px 12px; }}
            QPushButton:hover {{ background: {css(theme.accent)}; color: {css(theme.on_accent)}; }}
            """
        )
        self.view.set_theme(theme)
        self.update()

    # ------------------------------------------------------------------ show
    def show_folder(self, folder: Path, cursor: QPoint) -> None:
        folder = Path(folder)
        if self.isVisible() and self.folder is not None:
            self.view.load(folder)  # already open: just move to the new folder
        else:
            self.view.set_root(folder)
            screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            x, y, w, h = popup_rect((cursor.x(), cursor.y()), SIZE, (area.x(), area.y(), area.width(), area.height()))
            self.setGeometry(x, y, w, h)
            self.show()
            self.raise_()
            self.activateWindow()
            self.view.search.setFocus()
        self.folder = folder
        self._navigated(self.view.current)

    def _navigated(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.title.setText((self.folder.name or str(self.folder)).upper())
        self.title.setToolTip(str(self.folder))

    def open_in_explorer(self) -> None:
        if self.folder is not None:
            self.close()
            try:
                open_folder(self.folder)
            except OSError as exc:
                self.message.emit(f"No se ha podido abrir {self.folder.name}: {exc.strerror or exc}")

    def close_if_outside(self, point: QPoint) -> None:
        if self.isVisible() and not self.frameGeometry().contains(point):
            self.close()

    # ---------------------------------------------------------------- events
    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate:
            QTimer.singleShot(0, self._close_unless_active)
        return super().event(event)

    def _close_unless_active(self) -> None:
        if not self.isActiveWindow():
            self.close()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_glass(painter, self.rect(), self.theme, self.theme.radius, self.backdrop, QRect(self.pos(), self.size()))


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
