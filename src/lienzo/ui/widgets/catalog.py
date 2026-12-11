"""The catalog widgets: optional pieces the user turns on in the control panel.

Calendar, weather forecast, pomodoro, clipboard history, network speed and
disks. Their logic lives in ``core/catalog.py``; here they are only drawn.
"""

from __future__ import annotations

import time
from datetime import date

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...core import catalog
from ...core.catalog import FOCUS, PHASE_NAMES, ClipboardHistory, Pomodoro, RateMeter, clock_text, one_line, speed
from ...core.layouts import CALENDAR, CLIPBOARD, DISKS, FORECAST, NETWORK, POMODORO
from ...core.textos import DIAS, gigas
from ...core.weather import Weather
from .. import fonts
from ..glyphs import paint_glyph
from ..painting import css, qcolor
from ..panel import WidgetWindow
from .system import Meter


def _title(widget: WidgetWindow, label: QLabel) -> None:
    label.setFont(widget.title_font())
    label.setStyleSheet(f"color: {css(widget.theme.text, widget.theme.style.dim_alpha)}; background: transparent;")


def _small_button(text: str, tooltip: str) -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    button.setToolTip(tooltip)
    button.setFocusPolicy(Qt.NoFocus)
    return button


def _button_sheet(widget: WidgetWindow, *, primary: bool = False) -> str:
    theme = widget.theme
    if primary:
        return (f"QPushButton {{ background: {css(theme.accent)}; color: {css(theme.on_accent)}; border: none;"
                f" border-radius: 9px; padding: 6px 16px; font-weight: 600; }}"
                f" QPushButton:hover {{ background: {css(theme.accent, 0.85)}; }}")  # fmt: skip
    return (f"QPushButton {{ background: {css(theme.text, 0.10)}; color: {css(theme.text)}; border: none;"
            f" border-radius: 9px; padding: 6px 12px; }} QPushButton:hover {{ background: {css(theme.text, 0.18)}; }}")  # fmt: skip


# ------------------------------------------------------------------ calendar
class MonthView(QWidget):
    """The days of one month, with today marked in the accent colour."""

    def __init__(self, owner: "CalendarWidget") -> None:
        super().__init__()
        self.owner = owner
        self.setMinimumHeight(200)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.owner.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        cell_w, cell_h = self.width() / 7, self.height() / 7
        painter.setFont(fonts.make(theme.style.ui_fonts, 11, QFont.DemiBold))
        painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
        for index, name in enumerate(catalog.WEEKDAYS):
            painter.drawText(QRectF(index * cell_w, 0, cell_w, cell_h), Qt.AlignCenter, name)
        today = self.owner.today()
        number_font = fonts.make(theme.style.ui_fonts, 13)
        for row, week in enumerate(catalog.month_grid(self.owner.year, self.owner.month)):
            for column, (day, inside) in enumerate(week):
                cell = QRectF(column * cell_w, (row + 1) * cell_h, cell_w, cell_h)
                if day == today:
                    radius = min(cell_w, cell_h) / 2 - 2
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(qcolor(theme.accent))
                    painter.drawEllipse(cell.center(), radius, radius)
                    painter.setPen(qcolor(theme.on_accent))
                    painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.Bold))
                else:
                    weekend = column >= 5
                    alpha = (0.35 if not inside else theme.style.dim_alpha if weekend else 1.0)
                    painter.setPen(qcolor(theme.text, alpha))
                    painter.setFont(number_font)
                painter.drawText(cell, Qt.AlignCenter, str(day.day))


class CalendarWidget(WidgetWindow):
    kind = CALENDAR

    def build(self) -> None:
        self.today = date.today  # replaceable in tests
        now = self.today()
        self.year, self.month = now.year, now.month
        self.title = QLabel()
        self.title.setCursor(Qt.PointingHandCursor)
        self.title.setToolTip("Volver a hoy")
        self.title.mousePressEvent = lambda _event: self.go_today()
        self.previous = _small_button("‹", "Mes anterior")
        self.next = _small_button("›", "Mes siguiente")
        self.previous.clicked.connect(lambda: self.shift(-1))
        self.next.clicked.connect(lambda: self.shift(1))
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        header.addWidget(self.previous)
        header.addWidget(self.next)
        self.grid = MonthView(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.grid, 1)
        self._day = now
        self._timer = QTimer(self, interval=60_000, timeout=self._midnight)
        self._timer.start()
        self.refresh()

    def apply_theme(self) -> None:
        theme = self.theme
        self.title.setFont(fonts.make(theme.style.display_fonts, 18, QFont.DemiBold))
        self.title.setStyleSheet(f"color: {css(theme.text)}; background: transparent;")
        for button in (self.previous, self.next):
            button.setStyleSheet(_button_sheet(self).replace("padding: 6px 12px", "padding: 2px 10px; font-size: 16px"))
        self.grid.update()

    def refresh(self) -> None:
        self.title.setText(catalog.month_title(self.year, self.month).capitalize())
        self.grid.update()

    def shift(self, months: int) -> None:
        self.year, self.month = catalog.shift_month(self.year, self.month, months)
        self.refresh()

    def go_today(self) -> None:
        now = self.today()
        self.year, self.month = now.year, now.month
        self.refresh()

    def _midnight(self) -> None:
        if self.today() != self._day:  # a new day: the mark moves (and the month, if it changed)
            showing_current = (self.year, self.month) == (self._day.year, self._day.month)
            self._day = self.today()
            if showing_current:
                self.go_today()
            self.grid.update()


# ------------------------------------------------------------------ forecast
class ForecastWidget(WidgetWindow):
    kind = FORECAST

    def build(self) -> None:
        self.weather: Weather | None = None
        self.note = "Buscando el tiempo…"
        self.title = QLabel("PREVISIÓN")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(self.title)
        layout.addStretch(1)

    def apply_theme(self) -> None:
        _title(self, self.title)
        self.update()

    def set_weather(self, weather: Weather | None, note: str = "") -> None:
        self.weather = weather
        self.note = note or ("Sin previsión" if weather is None else "")
        if weather is not None and weather.place:
            self.title.setText(f"PREVISIÓN · {weather.place.upper()}")
        else:
            self.title.setText("PREVISIÓN")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        theme = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        area = QRectF(16, 48, self.width() - 32, self.height() - 64)
        days = self.weather.days if self.weather is not None else ()
        if not days:
            painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
            painter.setFont(fonts.make(theme.style.ui_fonts, 13))
            painter.drawText(area, Qt.AlignCenter, self.note or "Sin previsión")
            return
        width = area.width() / len(days)
        today = date.today()
        for index, day in enumerate(days):
            column = QRectF(area.x() + index * width, area.y(), width, area.height())
            name = "Hoy" if day.day == today else DIAS[day.day.weekday()][:3].capitalize()
            painter.setFont(fonts.make(theme.style.ui_fonts, 12, QFont.DemiBold))
            painter.setPen(qcolor(theme.text, 1.0 if day.day == today else theme.style.dim_alpha))
            painter.drawText(QRectF(column.x(), column.y(), width, 18), Qt.AlignCenter, name)
            glyph = min(34.0, width - 18)
            paint_glyph(painter, day.glyph, QRectF(column.center().x() - glyph / 2, column.y() + 24, glyph, glyph), qcolor(theme.text))
            painter.setFont(fonts.make(theme.style.ui_fonts, 13, QFont.DemiBold))
            painter.setPen(qcolor(theme.text))
            painter.drawText(QRectF(column.x(), column.y() + 64, width, 18), Qt.AlignCenter, f"{round(day.high)}°")
            painter.setFont(fonts.make(theme.style.ui_fonts, 12))
            painter.setPen(qcolor(theme.text, theme.style.dim_alpha))
            painter.drawText(QRectF(column.x(), column.y() + 84, width, 18), Qt.AlignCenter, f"{round(day.low)}°")


# ------------------------------------------------------------------ pomodoro
class Ring(QWidget):
    def __init__(self, owner: "PomodoroWidget") -> None:
        super().__init__()
        self.owner = owner
        self.setFixedSize(120, 120)

    def paintEvent(self, _event) -> None:  # noqa: N802
        owner, theme = self.owner, self.owner.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(7, 7, -7, -7)
        painter.setPen(QPen(qcolor(theme.text, 0.14), 7))
        painter.drawEllipse(rect)
        progress = owner.timer.progress(owner.now())
        painter.setPen(QPen(qcolor(theme.accent), 7, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(rect, 90 * 16, -round(360 * 16 * progress))
        painter.setPen(qcolor(theme.text))
        painter.setFont(fonts.make(theme.style.display_fonts, 26, QFont.DemiBold))
        painter.drawText(rect, Qt.AlignCenter, clock_text(owner.timer.remaining(owner.now())))


class PomodoroWidget(WidgetWindow):
    kind = POMODORO
    finished = Signal(str)  # the phase that starts now

    def build(self) -> None:
        self.now = time.monotonic  # replaceable in tests
        self.timer = Pomodoro()
        self.title = QLabel("POMODORO")
        self.phase = QLabel()
        self.rounds = QLabel()
        self.ring = Ring(self)
        self.play = _small_button("Empezar", "Empezar o pausar")
        self.skip = _small_button("Saltar", "Pasar a la siguiente fase")
        self.reset = _small_button("Reiniciar", "Volver a empezar")
        self.play.clicked.connect(self.toggle)
        self.skip.clicked.connect(lambda: (self.timer.skip(self.now()), self.refresh()))
        self.reset.clicked.connect(lambda: (self.timer.reset(), self.refresh()))
        side = QVBoxLayout()
        side.setSpacing(6)
        side.addWidget(self.phase)
        side.addWidget(self.rounds)
        side.addStretch(1)
        side.addWidget(self.play)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addWidget(self.skip)
        buttons.addWidget(self.reset)
        side.addLayout(buttons)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.ring)
        body.addLayout(side, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addLayout(body, 1)
        self._ticker = QTimer(self, interval=500, timeout=self._tick)
        self.refresh()

    def apply_theme(self) -> None:
        _title(self, self.title)
        self.phase.setFont(fonts.make(self.theme.style.ui_fonts, 15, QFont.DemiBold))
        self.phase.setStyleSheet(f"color: {css(self.theme.text)}; background: transparent;")
        self.rounds.setFont(fonts.make(self.theme.style.ui_fonts, 12))
        self.rounds.setStyleSheet(f"color: {css(self.theme.text, self.theme.style.dim_alpha)}; background: transparent;")
        self.play.setStyleSheet(_button_sheet(self, primary=True))
        for button in (self.skip, self.reset):
            button.setStyleSheet(_button_sheet(self).replace("padding: 6px 12px", "padding: 5px 6px; font-size: 12px"))
        self.ring.update()

    def toggle(self) -> None:
        self.timer.toggle(self.now())
        self.refresh()

    def refresh(self) -> None:
        self.phase.setText(PHASE_NAMES[self.timer.phase])
        rounds = self.timer.rounds
        self.rounds.setText(f"{rounds} completado{'s' if rounds != 1 else ''}")
        self.play.setText("Pausar" if self.timer.running else "Seguir" if self.timer.remaining(self.now()) < self.timer.length() else "Empezar")
        if self.timer.running:
            self._ticker.start()
        else:
            self._ticker.stop()
        self.ring.update()

    def _tick(self) -> None:
        new_phase = self.timer.tick(self.now())
        if new_phase is not None:
            self.message.emit("¡Tiempo! Toca descansar unos minutos." if new_phase != FOCUS else "Descanso terminado: vuelta a concentrarse.")
            QApplication.beep()
            self.finished.emit(new_phase)
            self.refresh()
        self.ring.update()


# ----------------------------------------------------------------- clipboard
class ClipboardWidget(WidgetWindow):
    """The last texts you copied; a click copies one again. Kept in memory only, never saved to disk."""

    kind = CLIPBOARD

    def build(self) -> None:
        self.history = ClipboardHistory(limit=6)
        self.title = QLabel("PORTAPAPELES")
        self.clear_button = _small_button("Borrar", "Olvidar todo lo copiado")
        self.clear_button.clicked.connect(self.clear)
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        header.addWidget(self.clear_button)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        self.empty = QLabel("Copia algo y aparecerá aquí")
        self.empty.setAlignment(Qt.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addLayout(self.rows)
        layout.addWidget(self.empty, 1)
        layout.addStretch(1)
        self.buttons: list[QPushButton] = []
        self._ignore_next = False
        QGuiApplication.clipboard().dataChanged.connect(self._copied)
        self.refresh()

    def apply_theme(self) -> None:
        _title(self, self.title)
        self.clear_button.setStyleSheet(_button_sheet(self).replace("padding: 6px 12px", "padding: 3px 10px"))
        self.empty.setStyleSheet(f"color: {css(self.theme.text, self.theme.style.dim_alpha)}; background: transparent;")
        self.empty.setFont(fonts.make(self.theme.style.ui_fonts, 13))
        for button in self.buttons:
            button.setStyleSheet(self._row_sheet())

    def _row_sheet(self) -> str:
        theme = self.theme
        return (f"QPushButton {{ text-align: left; background: {css(theme.text, 0.06)}; color: {css(theme.text)};"
                f" border: none; border-radius: 8px; padding: 6px 10px; font-size: 13px; }}"
                f" QPushButton:hover {{ background: {css(theme.accent, 0.28)}; }}")  # fmt: skip

    def _copied(self) -> None:
        if self._ignore_next:
            self._ignore_next = False
            return
        text = QGuiApplication.clipboard().text()
        if self.history.add(text):
            self.refresh()

    def copy_again(self, text: str) -> None:
        self._ignore_next = True
        QGuiApplication.clipboard().setText(text)
        self.history.add(text)
        self.refresh()
        self.message.emit("Copiado de nuevo")

    def clear(self) -> None:
        self.history.clear()
        self.refresh()

    def refresh(self) -> None:
        for button in self.buttons:
            self.rows.removeWidget(button)
            button.hide()  # gone from the screen now, deleted when Qt gets round to it
            button.deleteLater()
        self.buttons = []
        for text in self.history.items[:5]:
            button = QPushButton(one_line(text, 38))
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(one_line(text, 400))
            button.setFocusPolicy(Qt.NoFocus)
            button.setStyleSheet(self._row_sheet())
            button.clicked.connect(lambda _=False, t=text: self.copy_again(t))
            self.rows.addWidget(button)
            self.buttons.append(button)
        self.empty.setVisible(not self.buttons)
        self.clear_button.setVisible(bool(self.buttons))


# ------------------------------------------------------------------- network
class Sparkline(QWidget):
    def __init__(self, owner: "NetworkWidget") -> None:
        super().__init__()
        self.owner = owner
        self.setMinimumHeight(46)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.owner.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        series = [(self.owner.down.history, theme.accent, 1.0), (self.owner.up.history, theme.text, 0.55)]
        peak = max(1.0, *(max(values) for values, _, _ in series))
        width, height = self.width(), self.height() - 2
        for values, color, alpha in series:
            points = list(values)
            if len(points) < 2:
                continue
            path = QPainterPath()
            for index, value in enumerate(points):
                point = QPointF(index * width / (len(points) - 1), height - value / peak * (height - 2) + 1)
                path.moveTo(point) if index == 0 else path.lineTo(point)
            painter.setPen(QPen(qcolor(color, alpha), 1.6))
            painter.drawPath(path)


class NetworkWidget(WidgetWindow):
    kind = NETWORK

    def build(self) -> None:
        self.now = time.monotonic
        self.down, self.up = RateMeter(), RateMeter()
        self.title = QLabel("RED")
        self.down_label, self.up_label = QLabel("↓ —"), QLabel("↑ —")
        values = QHBoxLayout()
        values.addWidget(self.down_label)
        values.addStretch(1)
        values.addWidget(self.up_label)
        self.chart = Sparkline(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addLayout(values)
        layout.addWidget(self.chart, 1)
        self._timer = QTimer(self, interval=1000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def apply_theme(self) -> None:
        _title(self, self.title)
        self.down_label.setFont(fonts.make(self.theme.style.display_fonts, 18, QFont.DemiBold))
        self.up_label.setFont(fonts.make(self.theme.style.display_fonts, 18, QFont.DemiBold))
        self.down_label.setStyleSheet(f"color: {css(self.theme.accent)}; background: transparent;")
        self.up_label.setStyleSheet(f"color: {css(self.theme.text, 0.8)}; background: transparent;")
        self.chart.update()

    def refresh(self) -> None:
        try:
            import psutil

            counters = psutil.net_io_counters()
        except (ImportError, OSError, RuntimeError, AttributeError):
            return
        now = self.now()
        self.show_rates(self.down.update(now, counters.bytes_recv), self.up.update(now, counters.bytes_sent))

    def show_rates(self, down: float, up: float) -> None:
        self.down_label.setText(f"↓ {speed(down)}")
        self.up_label.setText(f"↑ {speed(up)}")
        self.chart.update()


# --------------------------------------------------------------------- disks
class DisksWidget(WidgetWindow):
    kind = DISKS

    def build(self) -> None:
        self.title = QLabel("DISCOS")
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(5)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addLayout(self.grid)
        layout.addStretch(1)
        self.rows: list[tuple[QLabel, QLabel, Meter]] = []
        self._timer = QTimer(self, interval=60_000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def apply_theme(self) -> None:
        _title(self, self.title)
        for name, value, meter in self.rows:
            name.setFont(fonts.make(self.theme.style.ui_fonts, 14, QFont.Medium))
            name.setStyleSheet(f"color: {css(self.theme.text)}; background: transparent;")
            value.setFont(fonts.make(self.theme.style.ui_fonts, 13))
            value.setStyleSheet(f"color: {css(self.theme.text, self.theme.style.dim_alpha)}; background: transparent;")
            meter.theme = self.theme
            meter.update()

    def refresh(self) -> None:
        self.show_disks(catalog.list_disks())

    def show_disks(self, disks: list[catalog.Disk]) -> None:
        for name, value, meter in self.rows:
            for part in (name, value, meter):
                self.grid.removeWidget(part)
                part.hide()
                part.deleteLater()
        self.rows = []
        for index, disk in enumerate(disks):
            name, value, meter = QLabel(f"Disco {disk.name}"), QLabel(f"{gigas(disk.free)} libres de {gigas(disk.total)}"), Meter(self.theme)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            meter.set_value(disk.percent)
            self.grid.addWidget(name, index * 2, 0)
            self.grid.addWidget(value, index * 2, 1)
            self.grid.addWidget(meter, index * 2 + 1, 0, 1, 2)
            self.rows.append((name, value, meter))
        self.apply_theme()


CATALOG_FACTORIES = {
    CALENDAR: CalendarWidget, FORECAST: ForecastWidget, POMODORO: PomodoroWidget,
    CLIPBOARD: ClipboardWidget, NETWORK: NetworkWidget, DISKS: DisksWidget,
}  # fmt: skip
