"""Clock and date."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QVBoxLayout

from ...core.layouts import CLOCK
from ...core.textos import fecha_larga, hora
from .. import fonts
from ..painting import css
from ..panel import WidgetWindow


class ClockWidget(WidgetWindow):
    kind = CLOCK

    def build(self) -> None:
        self._now = datetime.now  # replaceable in tests
        self.time_label = QLabel()
        self.date_label = QLabel()
        self.time_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 10, 24, 20)
        layout.setSpacing(0)
        layout.addWidget(self.time_label)
        layout.addWidget(self.date_label)
        layout.addStretch(1)
        self._timer = QTimer(self, interval=1000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def apply_theme(self) -> None:
        style = self.theme.style
        self.time_label.setFont(fonts.make(style.display_fonts, 88, QFont.Bold if style.display_bold else QFont.Medium, spacing=-2.0))
        self.date_label.setFont(fonts.make(style.ui_fonts, 16, QFont.Medium))
        self.time_label.setStyleSheet(f"color: {css(self.theme.text)};")
        self.date_label.setStyleSheet(f"color: {css(self.theme.text, 0.78)};")

    def refresh(self) -> None:
        now = self._now()
        text = hora(now, twelve_hours=bool(self.cfg.options.get("12h")))
        if text != self.time_label.text():
            self.time_label.setText(text)
            self.date_label.setText(fecha_larga(now.date()))
