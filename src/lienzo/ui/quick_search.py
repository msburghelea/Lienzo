"""Quick search: Alt + Space anywhere opens a box to launch a program, a file or a sum."""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from dataclasses import replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QPainter
from PySide6.QtWidgets import QApplication, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ..core.paths import special_folder
from ..core.search import FILE, FOLDER, PROGRAM, RESULT, WEB, SearchItem, build_index, calculate, rank, start_menu_folders, web_item
from ..core.shortcuts import launch
from ..core.style import Theme
from . import fonts
from .icons import pixmap_for
from .painting import css
from .panel import paint_glass

log = logging.getLogger("lienzo")

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
VK_SPACE = 0x20
HOTKEY_ID = 0x4C5A  # "LZ"
INDEX_SECONDS = 60
WIDTH = 640
KIND_NAMES = {PROGRAM: "Programa", FILE: "Archivo", FOLDER: "Carpeta", WEB: "Web", RESULT: "Resultado · Intro para copiarlo"}


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802, ANN001, ANN201
        if bytes(event_type) == b"windows_generic_MSG" and message:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.callback()
                return True, 0
        return False, 0


class GlobalHotkey:
    """Alt + Space for the whole system (Windows only)."""

    def __init__(self, callback: Callable[[], None]) -> None:
        self.callback = callback
        self.registered = False
        self._filter: _HotkeyFilter | None = None

    def register(self) -> bool:
        if sys.platform != "win32" or self.registered:
            return self.registered
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_ALT | MOD_NOREPEAT, VK_SPACE):
            log.warning("Alt + Espacio ya lo usa otro programa: la búsqueda rápida se abre desde la bandeja")
            return False
        self._filter = _HotkeyFilter(self.callback)
        QApplication.instance().installNativeEventFilter(self._filter)
        self.registered = True
        return True

    def unregister(self) -> None:
        if not self.registered:
            return
        ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)  # type: ignore[attr-defined]
        if self._filter is not None:
            QApplication.instance().removeNativeEventFilter(self._filter)
        self._filter = None
        self.registered = False


def make_hotkey(callback: Callable[[], None]) -> GlobalHotkey | None:
    return GlobalHotkey(callback) if sys.platform == "win32" else None


class QuickSearch(QWidget):
    """The box. ``sources`` gives the folders and the extra paths to index (called when it opens)."""

    launched = Signal(str)  # what was opened (for messages)
    message = Signal(str)

    def __init__(self, theme: Theme, sources: Callable[[], tuple[list[Path], list[Path], list[str]]] | None = None) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.theme = theme
        self.sources = sources or default_sources
        self.index: list[SearchItem] = []
        self._indexed_at = 0.0
        self.results: list[SearchItem] = []
        self.field = QLineEdit()
        self.field.setPlaceholderText("Busca un programa, un archivo del escritorio o haz una cuenta…")
        self.field.textChanged.connect(self.search)
        self.field.installEventFilter(self)
        self.list = QListWidget()
        self.list.setIconSize(QSize(28, 28))
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.itemClicked.connect(lambda item: self.open(self.list.row(item)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        layout.addWidget(self.field)
        layout.addWidget(self.list)
        self.setFixedWidth(WIDTH)
        self.set_theme(theme)
        self._fit()

    # ----------------------------------------------------------------- look
    def set_theme(self, theme: Theme) -> None:
        # It opens over any program, with nothing blurred behind: the glass is nearly solid
        self.theme = theme = replace(theme, panel_alpha=max(theme.panel_alpha, 0.94))
        text, accent = theme.text, theme.accent
        self.field.setFont(fonts.make(theme.style.ui_fonts, 18))
        self.field.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {css(text)}; padding: 6px 4px;"
            f" selection-background-color: {css(accent)}; selection-color: {css(theme.on_accent)}; }}"
        )
        self.list.setFont(fonts.make(theme.style.ui_fonts, 13))
        self.list.setStyleSheet(
            f"QListWidget {{ background: transparent; border: none; outline: 0; color: {css(text)}; }}"
            f" QListWidget::item {{ padding: 6px 8px; border-radius: 8px; }}"
            f" QListWidget::item:selected {{ background: {css(accent, 0.30)}; color: {css(text)}; }}"
            f" QListWidget::item:hover {{ background: {css(text, 0.08)}; }}"
        )
        self.update()

    def _fit(self) -> None:
        rows = self.list.count()
        self.list.setVisible(rows > 0)
        self.list.setFixedHeight(min(rows, 8) * 44 + 4 if rows else 0)
        self.setFixedHeight(14 + 44 + (8 + self.list.height() if rows else 0) + 14)

    # ------------------------------------------------------------------ data
    def refresh_index(self, force: bool = False) -> None:
        if force or not self.index or time.monotonic() - self._indexed_at > INDEX_SECONDS:
            programs, others, extra = self.sources()
            self.index = build_index(programs, others, extra)
            self._indexed_at = time.monotonic()

    def search(self, query: str) -> None:
        self.results = []
        result = calculate(query)
        if result is not None:
            self.results.append(SearchItem(f"= {result}", result, RESULT))
        self.results.extend(rank(self.index, query))
        if query.strip():
            self.results.append(web_item(query))
        self.list.clear()
        for item in self.results:
            row = QListWidgetItem(f"{item.name}\n{KIND_NAMES.get(item.kind, '')}" + (f" · {item.folder}" if item.folder else ""))
            if item.kind in (PROGRAM, FILE, FOLDER):
                row.setIcon(QIcon(pixmap_for(item.path, self.theme, 28, self.devicePixelRatioF())))
            self.list.addItem(row)
        if self.results:
            self.list.setCurrentRow(0)
        self._fit()

    def open(self, row: int | None = None) -> None:
        row = self.list.currentRow() if row is None else row
        if not 0 <= row < len(self.results):
            return
        item = self.results[row]
        self.hide()
        if item.kind == RESULT:
            QGuiApplication.clipboard().setText(item.path)
            self.message.emit(f"{item.path} copiado")
            return
        if item.kind == WEB:
            QDesktopServices.openUrl(QUrl(item.path))
            self.launched.emit(item.path)
            return
        try:
            launch(item.path)
            self.launched.emit(item.path)
        except OSError as exc:
            self.message.emit(f"No se ha podido abrir {item.name}: {exc.strerror or exc}")

    # ------------------------------------------------------------------ show
    def toggle(self) -> None:
        self.hide() if self.isVisible() else self.popup()

    def popup(self) -> None:
        self.refresh_index()
        self.field.clear()
        self.search("")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.x() + (screen.width() - self.width()) // 2, screen.y() + screen.height() // 5)
        self.show()
        self.raise_()
        self.activateWindow()
        self.field.setFocus()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802, ANN001
        if watched is self.field and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up) and self.results:
                step = 1 if key == Qt.Key_Down else -1
                self.list.setCurrentRow((self.list.currentRow() + step) % len(self.results))
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self.open()
                return True
            if key == Qt.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(watched, event)

    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.WindowDeactivate:
            self.hide()
        return super().event(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        theme = self.theme
        paint_glass(painter, self.rect(), theme, min(theme.radius, 18), None, self.geometry())


def default_sources() -> tuple[list[Path], list[Path], list[str]]:
    return start_menu_folders(), [special_folder("desktop"), special_folder("public_desktop")], []

