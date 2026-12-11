"""System monitor: processor, memory and disk."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from ...core import sysinfo
from ...core.layouts import SYSTEM
from ...core.style import Theme
from ...core.textos import gigas
from .. import fonts
from ..painting import css, qcolor
from ..panel import WidgetWindow

REFRESH_MS = 2000


class Meter(QWidget):
    """A thin bar that fills with the accent colour."""

    def __init__(self, theme: Theme) -> None:
        super().__init__()
        self.theme = theme
        self._shown = 0.0
        self._target = 0.0
        self._animation = QVariantAnimation(self, duration=450)
        self._animation.valueChanged.connect(self._on_step)
        self.setFixedHeight(6)

    def value(self) -> float:
        return self._target

    def set_value(self, percent: float) -> None:
        self._target = float(max(0.0, min(100.0, percent)))  # always a float: the animation cannot blend an int with a float
        self._animation.stop()
        self._animation.setStartValue(self._shown)
        self._animation.setEndValue(self._target)
        self._animation.start()

    def _on_step(self, value) -> None:  # noqa: ANN001
        if value is not None:
            self._shown = float(value)
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter.setBrush(qcolor(self.theme.text, 0.14))
        painter.drawRoundedRect(rect, radius, radius)
        filled = rect.width() * self._shown / 100
        if filled > 0:
            painter.setBrush(qcolor(self.theme.accent))
            painter.drawRoundedRect(QRectF(0, 0, max(filled, rect.height()), rect.height()), radius, radius)


class SystemWidget(WidgetWindow):
    kind = SYSTEM
    ROWS = (("cpu", "Procesador"), ("ram", "Memoria"), ("disk", "Disco"))

    def build(self) -> None:
        self.title = QLabel("SISTEMA")
        self.names: dict[str, QLabel] = {}
        self.values: dict[str, QLabel] = {}
        self.meters: dict[str, Meter] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 22)
        layout.setSpacing(0)
        layout.addWidget(self.title)
        layout.addSpacing(12)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)
        for index, (key, label) in enumerate(self.ROWS):
            name, value, meter = QLabel(label), QLabel("…"), Meter(self.theme)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.names[key], self.values[key], self.meters[key] = name, value, meter
            grid.addWidget(name, index * 3, 0)
            grid.addWidget(value, index * 3, 1)
            grid.addWidget(meter, index * 3 + 1, 0, 1, 2)
            if index < len(self.ROWS) - 1:
                grid.setRowMinimumHeight(index * 3 + 2, 8)
        layout.addLayout(grid)
        layout.addStretch(1)

        sysinfo.read()  # first call primes psutil's CPU counter
        self._timer = QTimer(self, interval=REFRESH_MS, timeout=self.refresh)
        self._timer.start()
        QTimer.singleShot(400, self.refresh)

    def apply_theme(self) -> None:
        style = self.theme.style
        self.title.setFont(self.title_font())
        self.title.setStyleSheet(f"color: {css(self.theme.text, style.dim_alpha)};")
        for key in self.names:
            self.names[key].setFont(fonts.make(style.ui_fonts, 14, QFont.Medium))
            self.names[key].setStyleSheet(f"color: {css(self.theme.text)};")
            self.values[key].setFont(fonts.make(style.ui_fonts, 13))
            self.values[key].setStyleSheet(f"color: {css(self.theme.text, style.dim_alpha)};")
            self.meters[key].theme = self.theme
            self.meters[key].update()

    def refresh(self) -> None:
        self.show_snapshot(sysinfo.read())

    def show_snapshot(self, snapshot: sysinfo.Snapshot | None) -> None:
        if snapshot is None:
            text = "no disponible" if sysinfo.available() else "falta psutil"
            for key in self.values:
                self.values[key].setText(text)
            return
        self.values["cpu"].setText(f"{round(snapshot.cpu)} %")
        self.values["ram"].setText(f"{gigas(snapshot.ram_used)} de {gigas(snapshot.ram_total)}")
        self.values["disk"].setText(f"{gigas(snapshot.disk_free)} libres")
        self.names["disk"].setText(f"Disco {snapshot.disk_name}".strip())
        self.meters["cpu"].set_value(snapshot.cpu)
        self.meters["ram"].set_value(snapshot.ram_percent)
        self.meters["disk"].set_value(snapshot.disk_percent)
