"""Quick search: Alt + Space anywhere opens a box to launch a program, a file or a sum."""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QPainter
from PySide6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ..core.paths import special_folder
from ..core.search import FILE, FOLDER, PROGRAM, RESULT, WEB, SearchItem, build_index, calculate, rank, start_menu_folders, web_item
from ..core.shortcuts import launch
from ..core.style import Theme
from . import fonts
from .icons import pixmap_for
from .painting import css
from .foreground import GraceMixin, bring_to_front
from .panel import paint_glass

log = logging.getLogger("lienzo")

INDEX_SECONDS = 60
WIDTH = 640
KIND_NAMES = {PROGRAM: "Programa", FILE: "Archivo", FOLDER: "Carpeta", WEB: "Web", RESULT: "Resultado · Intro para copiarlo"}


class QuickSearch(GraceMixin, QWidget):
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
        self.start_grace()
        bring_to_front(self)
        self.field.setFocus()

    def close_if_outside(self, point) -> None:  # noqa: ANN001
        if self.isVisible() and not self.frameGeometry().contains(point):
            self.hide()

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
        if event.type() == QEvent.WindowDeactivate and not self.in_grace():
            self.hide()
        return super().event(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        theme = self.theme
        paint_glass(painter, self.rect(), theme, min(theme.radius, 18), None, self.geometry())


def default_sources() -> tuple[list[Path], list[Path], list[str]]:
    return start_menu_folders(), [special_folder("desktop"), special_folder("public_desktop")], []

