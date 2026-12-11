"""The desktop in a window: your desktop files, always there while you are on the desktop.

Lienzo hides the icons Windows draws on the wallpaper (they would sit under
the widgets). This window takes their place: it shows what is in your
Desktop folder (and the Public desktop, as Windows does), and you use it like
the desktop of always: double click to open, drag files in and out, right
click on a folder to make a portal of it. It lives on the desktop layer, so
programs cover it and "Show desktop" brings it back with everything else.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizeGrip, QToolButton, QVBoxLayout

from ...core.geometry import keep_inside
from ...core.layouts import DESKTOP, SIZES
from ...core.paths import special_folder
from .. import fonts
from ..folder_view import FolderView, open_folder
from ..painting import css
from ..panel import WidgetWindow

MIN_SIZE = (320, 240)
MAX_WIDGET = 16_777_215


class DesktopWindow(WidgetWindow):
    kind = DESKTOP
    portal_requested = Signal(str)
    sank = Signal()  # clicked or shown: Windows may have put it under the other widgets

    def event(self, event) -> bool:  # noqa: ANN001
        if event.type() in (QEvent.WindowActivate, QEvent.Show):
            self.sank.emit()
        return super().event(event)

    def build(self) -> None:
        self.setMinimumSize(*MIN_SIZE)
        self.setMaximumSize(MAX_WIDGET, MAX_WIDGET)
        self.title = QLabel("ESCRITORIO")
        self.open_button = QToolButton()
        self.open_button.setText("Abrir en el Explorador")
        self.open_button.setCursor(Qt.PointingHandCursor)
        self.open_button.clicked.connect(lambda: open_folder(self.folder))
        header = QHBoxLayout()
        header.setContentsMargins(20, 14, 14, 4)
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.open_button)

        self.view = FolderView(self.folder, extra_roots=self.extra_folders(), icon_size=44, offer_portals=True)
        self.view.status.connect(self.message)
        self.view.portal_requested.connect(self.portal_requested)
        self.grip = QSizeGrip(self)
        self.grip.setToolTip("Arrastra para cambiar el tamaño")
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 4, 4)
        grip_row.addStretch(1)
        grip_row.addWidget(self.grip)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self.view, 1)
        layout.addLayout(grip_row)
        width, height = self.saved_size()
        self._restoring = True
        self.resize(width, height)
        self._restoring = False

    # ------------------------------------------------------------------ data
    @property
    def folder(self) -> Path:
        chosen = self.cfg.options.get("folder")
        return Path(chosen) if isinstance(chosen, str) and chosen else special_folder("desktop")

    def extra_folders(self) -> list[Path]:
        if self.cfg.options.get("folder"):
            return []  # a folder chosen by the user is shown alone
        return [special_folder("public_desktop")]

    def saved_size(self) -> tuple[int, int]:
        width, height = self.cfg.options.get("width"), self.cfg.options.get("height")
        if isinstance(width, int) and isinstance(height, int):
            return max(MIN_SIZE[0], width), max(MIN_SIZE[1], height)
        return SIZES[DESKTOP]

    def apply_theme(self) -> None:
        theme, style = self.theme, self.theme.style
        self.title.setFont(self.title_font())
        self.title.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)}; background: transparent;")
        self.open_button.setFont(fonts.make(style.ui_fonts, 12, QFont.Medium))
        self.open_button.setStyleSheet(
            f"QToolButton {{ color: {css(theme.text, style.dim_alpha)}; background: transparent; border: none;"
            f" border-radius: 7px; padding: 4px 10px; }}"
            f" QToolButton:hover {{ background: {css(theme.text, 0.10)}; color: {css(theme.text)}; }}"
        )
        self.view.set_theme(theme)

    def set_edit_mode(self, enabled: bool) -> None:
        super().set_edit_mode(enabled)
        self.grip.setVisible(not enabled)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if getattr(self, "_restoring", True):
            return
        x, y = keep_inside(self.x(), self.y(), self.width(), self.height(), self.area())
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)
        self.cfg.options["width"], self.cfg.options["height"] = self.width(), self.height()
        self.moved.emit()  # "something to save"
