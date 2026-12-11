"""The desktop "in mini": what is on the Windows desktop, in a panel over the bar."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QCursor, QFont, QGuiApplication, QIcon, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton, QVBoxLayout, QWidget

from ..core.geometry import Rect, keep_inside
from ..core.paths import special_folder
from ..core.peek import LEFT, matches
from ..core.shortcuts import desktop_items, display_name, launch
from ..core.style import Theme
from . import fonts
from .backdrop import Backdrop
from .folder_view import FolderView, peek_requests
from .icons import pixmap_for
from .menu import round_corners
from .painting import css
from .panel import paint_glass

WIDTH, HEIGHT = 580, 400
ICON = 40
GAP = 10  # between the panel and the bar


class DesktopPopup(QWidget):
    message = Signal(str)
    portal_requested = Signal(str)  # "make a portal of this folder"

    def __init__(self, theme: Theme, backdrop: Backdrop | None = None) -> None:
        # A normal (tool) window that closes when it stops being the active one. A Qt "popup" relies on
        # grabbing the mouse, which Windows only grants to the program in use, and the bar never is.
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)
        self.setFixedSize(WIDTH, HEIGHT)
        self.theme = theme
        self.backdrop = backdrop
        self.title = QLabel("ESCRITORIO")
        self.open_button = QPushButton("Abrir en el Explorador")
        self.open_button.setCursor(Qt.PointingHandCursor)
        self.open_button.clicked.connect(self.open_folder)
        self.empty = QLabel("El escritorio está vacío")
        self.empty.setAlignment(Qt.AlignCenter)
        self.items = QListWidget()
        self.items.setViewMode(QListWidget.IconMode)
        self.items.setResizeMode(QListWidget.Adjust)
        self.items.setMovement(QListWidget.Static)
        self.items.setFrameShape(QFrame.NoFrame)
        self.items.setIconSize(QSize(ICON, ICON))
        self.items.setGridSize(QSize(104, 92))
        self.items.setWordWrap(True)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setSelectionMode(QListWidget.NoSelection)
        self.items.setMouseTracking(True)
        self.items.itemClicked.connect(self._open_item)
        self.items.setContextMenuPolicy(Qt.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self._item_menu)

        header = QHBoxLayout()
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.open_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 14, 14)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(self.items, 1)
        layout.addWidget(self.empty, 1)
        self.set_theme(theme, backdrop)

    def set_theme(self, theme: Theme, backdrop: Backdrop | None) -> None:
        self.theme, self.backdrop = theme, backdrop
        style = theme.style
        self.title.setFont(fonts.make(style.ui_fonts, 11, QFont.DemiBold, spacing=1.4))
        self.title.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)};")
        self.empty.setFont(fonts.make(style.ui_fonts, 14))
        self.empty.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)};")
        self.items.setFont(fonts.make(style.ui_fonts, 12))
        self.open_button.setFont(fonts.make(style.ui_fonts, 12, QFont.Medium))
        self.open_button.setStyleSheet(
            f"""
            QPushButton {{ color: {css(theme.text)}; background: {css(theme.text, 0.10)}; border: none; border-radius: 8px; padding: 5px 12px; margin-right: 8px; }}
            QPushButton:hover {{ background: {css(theme.accent)}; color: {css(theme.on_accent)}; }}
            """
        )
        self.items.setStyleSheet(
            f"""
            QListWidget {{ background: transparent; border: none; color: {css(theme.text)}; outline: none; }}
            QListWidget::item {{ border-radius: 10px; padding: 6px 2px; }}
            QListWidget::item:hover {{ background: {css(theme.text, 0.12)}; }}
            QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
            QScrollBar::handle:vertical {{ background: {css(theme.text, 0.28)}; border-radius: 3px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            """
        )
        self.update()

    # ---------------------------------------------------------------- content
    def folders(self) -> list:
        return [special_folder("desktop"), special_folder("public_desktop")]

    def reload(self) -> None:
        self.items.clear()
        ratio = self.devicePixelRatioF()
        for path in desktop_items(self.folders()):
            item = QListWidgetItem(QIcon(pixmap_for(path, self.theme, ICON, ratio)), display_name(path))
            item.setData(Qt.UserRole, path)
            item.setToolTip(display_name(path))
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.items.addItem(item)
        has_items = self.items.count() > 0
        self.items.setVisible(has_items)
        self.empty.setVisible(not has_items)

    def _open_item(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.UserRole)
        mods = QGuiApplication.keyboardModifiers()
        if Path(path).is_dir() and matches(FolderView.peek_gesture, LEFT, ctrl=bool(mods & Qt.ControlModifier),
                                           alt=bool(mods & Qt.AltModifier), shift=bool(mods & Qt.ShiftModifier)):  # fmt: skip
            self.close()
            peek_requests().requested.emit(path, QCursor.pos())
            return
        self.close()
        try:
            launch(path)
        except OSError as exc:
            self.message.emit(f"No se ha podido abrir {display_name(path)}: {exc.strerror or exc}")

    def item_menu(self, item: QListWidgetItem) -> QMenu:
        path = item.data(Qt.UserRole)
        menu = QMenu(self)
        round_corners(menu)
        menu.addAction("Abrir", lambda: self._open_item(item))
        if Path(path).is_dir():
            menu.addAction("Crear un portal en el escritorio", lambda: self._make_portal(path))
        return menu

    def _item_menu(self, position) -> None:  # noqa: ANN001
        item = self.items.itemAt(position)
        if item is not None:
            self.item_menu(item).exec(self.items.viewport().mapToGlobal(position))

    def _make_portal(self, path: str) -> None:
        self.close()
        self.portal_requested.emit(path)

    def open_folder(self) -> None:
        self.close()
        try:
            launch(str(self.folders()[0]))
        except OSError as exc:
            self.message.emit(f"No se ha podido abrir la carpeta Escritorio: {exc.strerror or exc}")

    # ------------------------------------------------------------------- show
    def place_over(self, anchor: QRect, area: Rect) -> QPoint:
        """Where the panel goes: centred over ``anchor`` (screen coords), just above it, inside ``area``."""
        x = anchor.center().x() - self.width() // 2
        y = anchor.top() - GAP - self.height()
        return QPoint(*keep_inside(x, y, self.width(), self.height(), area))

    def open_over(self, anchor: QRect, area: Rect) -> None:
        self.reload()
        self.move(self.place_over(anchor, area))
        self.show()
        self.raise_()
        self.activateWindow()  # so that clicking anywhere else deactivates (and closes) it

    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate:
            self.close()
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_glass(painter, self.rect(), self.theme, self.theme.radius, self.backdrop, QRect(self.pos(), self.size()))
