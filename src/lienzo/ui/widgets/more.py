"""The second batch of catalog widgets.

Recycle Bin, music, analog clock, world clock, countdown, saying of the day,
habits, water, power buttons, photo frame and launcher. Their logic lives in
``core/extras.py`` and ``core/trash.py``; here they are drawn and wired.
"""

from __future__ import annotations

import math
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ...core import extras, trash
from ...core.layouts import ANALOG, COUNTDOWN, HABITS, LAUNCHER, MUSIC, PHOTOS, POWER, QUOTE, RECYCLE, WATER, WORLD
from ...core.listing import human_size
from ...core.paths import special_folder
from ...core.shortcuts import display_name, launch
from ...core.textos import hora
from .. import fonts
from ..icons import pixmap_for
from ..menu import round_corners
from ..painting import css, qcolor
from ..panel import WidgetWindow
from .catalog import _button_sheet, _small_button, _title

CONFIRM_MS = 4000


class ConfirmButton(QPushButton):
    """A button that asks «¿Seguro?» first: the action only happens on the second click."""

    confirmed = Signal()

    def __init__(self, text: str, tooltip: str) -> None:
        super().__init__(text)
        self.label = text
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setFocusPolicy(Qt.NoFocus)
        self.armed = False
        self._reset = QTimer(self, singleShot=True, interval=CONFIRM_MS, timeout=self.disarm)
        self.clicked.connect(self._click)

    def _click(self) -> None:
        if self.armed:
            self.disarm()
            self.confirmed.emit()
        else:
            self.armed = True
            self.setText("¿Seguro?")
            self._reset.start()

    def disarm(self) -> None:
        self.armed = False
        self._reset.stop()
        self.setText(self.label)


def _text(widget: WidgetWindow, label: QLabel, size: int, weight=QFont.Normal, *, dim: bool = False, display: bool = False) -> None:  # noqa: ANN001
    style = widget.theme.style
    label.setFont(fonts.make(style.display_fonts if display else style.ui_fonts, size, weight))
    label.setStyleSheet(f"color: {css(widget.theme.text, style.dim_alpha if dim else 1.0)}; background: transparent;")


# ------------------------------------------------------------- recycle bin
class BinIcon(QWidget):
    def __init__(self, owner: "RecycleBinWidget") -> None:
        super().__init__()
        self.owner = owner
        self.setFixedSize(64, 72)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.owner.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        full = (self.owner.info.items if self.owner.info else 0) > 0
        hovered = self.owner.drop_hover
        line = qcolor(theme.accent if hovered else theme.text, 0.95)
        painter.setPen(QPen(line, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(qcolor(theme.text, 0.08))
        body = QPainterPath()
        body.moveTo(12, 20)
        body.lineTo(17, 66)
        body.lineTo(47, 66)
        body.lineTo(52, 20)
        body.closeSubpath()
        painter.drawPath(body)
        lid_y = 12 if not hovered else 6
        painter.drawLine(QPointF(8, lid_y + 4), QPointF(56, lid_y + 4))
        painter.drawLine(QPointF(25, lid_y), QPointF(39, lid_y))
        for x in (24, 32, 40):
            painter.drawLine(QPointF(x, 28), QPointF(x - (x - 32) * 0.15, 58))
        if full:  # paper peeking out
            painter.setBrush(qcolor(theme.accent, 0.85))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(QRectF(20, 10 if not hovered else 4, 10, 12), 2, 2)
            painter.drawRoundedRect(QRectF(33, 12 if not hovered else 6, 9, 10), 2, 2)


class RecycleBinWidget(WidgetWindow):
    kind = RECYCLE

    def build(self) -> None:
        self.setAcceptDrops(True)
        self.drop_hover = False
        self.info: trash.BinInfo | None = None
        self.title = QLabel("PAPELERA")
        self.icon = BinIcon(self)
        self.count = QLabel()
        self.size_label = QLabel()
        self.open_button = _small_button("Abrir", "Ver la papelera en el Explorador (para recuperar algo)")
        self.open_button.clicked.connect(trash.open_bin)
        self.empty_button = ConfirmButton("Vaciar", "Borrar para siempre lo que hay en la papelera")
        self.empty_button.confirmed.connect(self.empty)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addStretch(1)
        texts.addWidget(self.count)
        texts.addWidget(self.size_label)
        texts.addStretch(1)
        middle = QHBoxLayout()
        middle.addWidget(self.icon)
        middle.addSpacing(8)
        middle.addLayout(texts, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.empty_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addLayout(middle, 1)
        layout.addLayout(buttons)
        self.setToolTip("Suelta aquí archivos para mandarlos a la papelera")
        self._timer = QTimer(self, interval=4000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def apply_theme(self) -> None:
        _title(self, self.title)
        _text(self, self.count, 20, QFont.DemiBold, display=True)
        _text(self, self.size_label, 13, dim=True)
        self.open_button.setStyleSheet(_button_sheet(self))
        self.empty_button.setStyleSheet(_button_sheet(self))
        self.icon.update()

    def refresh(self) -> None:
        self.show_info(trash.info())

    def show_info(self, info: trash.BinInfo | None) -> None:
        self.info = info
        if info is None:
            self.count.setText("Papelera")
            self.size_label.setText("")
        elif info.items == 0:
            self.count.setText("Vacía")
            self.size_label.setText("Suelta aquí lo que sobre")
        else:
            self.count.setText(f"{info.items} elemento{'s' if info.items != 1 else ''}")
            self.size_label.setText(human_size(info.size))
        self.empty_button.setEnabled(bool(info and info.items))
        self.icon.update()

    def empty(self) -> None:
        if trash.empty():
            self.message.emit("Papelera vaciada")
        self.refresh()

    # dropping files in
    def _paths(self, event) -> list[Path]:  # noqa: ANN001
        data = event.mimeData()
        return [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._paths(event):
            event.acceptProposedAction()
            self.drop_hover = True
            self.icon.update()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.drop_hover = False
        self.icon.update()

    def dropEvent(self, event) -> None:  # noqa: N802
        self.drop_hover = False
        paths = self._paths(event)
        if paths:
            event.acceptProposedAction()
            failed = trash.recycle(paths)
            gone = len(paths) - len(failed)
            self.message.emit(f"No se ha podido borrar {failed[0][0].name}: {failed[0][1]}" if failed else f"{gone} a la papelera")
        self.refresh()


# --------------------------------------------------------------------- music
class MusicWidget(WidgetWindow):
    kind = MUSIC

    def build(self) -> None:
        self.desktop = None
        self.playing: extras.Playing | None = None
        self.title = QLabel("MÚSICA")
        self.song = QLabel()
        self.song.setWordWrap(False)
        self.artist = QLabel()
        self.buttons: dict[str, QToolButton] = {}
        row = QHBoxLayout()
        row.setSpacing(4)
        for key, text, vk, tip in (
            ("prev", "⏮", extras.VK_MEDIA_PREV, "Anterior"), ("play", "⏯", extras.VK_MEDIA_PLAY_PAUSE, "Reproducir o pausar"),
            ("next", "⏭", extras.VK_MEDIA_NEXT, "Siguiente"), ("down", "−", extras.VK_VOLUME_DOWN, "Bajar volumen"),
            ("up", "+", extras.VK_VOLUME_UP, "Subir volumen"), ("mute", "🔇︎", extras.VK_VOLUME_MUTE, "Silenciar"),
        ):  # fmt: skip
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tip)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _=False, k=vk: self.press(k))
            self.buttons[key] = button
            row.addWidget(button)
            if key == "next":
                row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(4)
        layout.addWidget(self.title)
        layout.addWidget(self.song)
        layout.addWidget(self.artist)
        layout.addStretch(1)
        layout.addLayout(row)
        self._timer = QTimer(self, interval=2000, timeout=self.refresh)
        self._timer.start()
        self.show_playing(None)

    def set_desktop(self, desktop) -> None:  # noqa: ANN001
        self.desktop = desktop
        self.refresh()

    def press(self, vk: int) -> None:
        if self.desktop is not None:
            self.desktop.press_keys(vk)
        QTimer.singleShot(700, self.refresh)

    def refresh(self) -> None:
        if self.desktop is None:
            return
        try:
            self.show_playing(extras.now_playing(self.desktop.list_windows()))
        except Exception:  # noqa: BLE001 - a window closing while we read it
            pass

    def show_playing(self, playing: extras.Playing | None) -> None:
        self.playing = playing
        if playing is None:
            self.song.setText("Nada sonando")
            self.artist.setText("Spotify o YouTube en el navegador")
        else:
            metrics = self.song.fontMetrics()
            self.song.setText(metrics.elidedText(playing.title, Qt.ElideRight, self.width() - 44))
            self.song.setToolTip(playing.title)
            self.artist.setText(" · ".join(part for part in (playing.artist, playing.source) if part))

    def apply_theme(self) -> None:
        _title(self, self.title)
        _text(self, self.song, 18, QFont.DemiBold, display=True)
        _text(self, self.artist, 13, dim=True)
        theme = self.theme
        sheet = (f"QToolButton {{ color: {css(theme.text)}; background: {css(theme.text, 0.08)}; border: none; border-radius: 9px;"
                 f" min-width: 30px; min-height: 28px; font-size: 15px; }} QToolButton:hover {{ background: {css(theme.accent)};"
                 f" color: {css(theme.on_accent)}; }}")  # fmt: skip
        for button in self.buttons.values():
            button.setStyleSheet(sheet)


# -------------------------------------------------------------- analog clock
class AnalogClockWidget(WidgetWindow):
    kind = ANALOG

    def build(self) -> None:
        self._now = datetime.now
        self._timer = QTimer(self, interval=1000, timeout=self.update)
        self._timer.start()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        theme = self.theme
        now = self._now()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height()) - 44
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = side / 2
        for tick in range(60):
            angle = math.radians(tick * 6)
            hour_mark = tick % 5 == 0
            inner = radius - (10 if hour_mark else 4)
            pen = QPen(qcolor(theme.text, 0.9 if hour_mark else 0.35), 2.4 if hour_mark else 1.0, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(center.x() + inner * math.sin(angle), center.y() - inner * math.cos(angle)),
                             QPointF(center.x() + radius * math.sin(angle), center.y() - radius * math.cos(angle)))  # fmt: skip
        painter.setFont(fonts.make(theme.style.display_fonts, 15, QFont.Bold if theme.style.display_bold else QFont.Medium))
        painter.setPen(qcolor(theme.text))
        for number in (12, 3, 6, 9):
            angle = math.radians(number * 30)
            at = QPointF(center.x() + (radius - 26) * math.sin(angle), center.y() - (radius - 26) * math.cos(angle))
            painter.drawText(QRectF(at.x() - 14, at.y() - 11, 28, 22), Qt.AlignCenter, str(number))

        def hand(angle_deg: float, length: float, width: float, color, tail: float = 0.0) -> None:  # noqa: ANN001
            angle = math.radians(angle_deg)
            painter.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(center.x() - tail * math.sin(angle), center.y() + tail * math.cos(angle)),
                             QPointF(center.x() + length * math.sin(angle), center.y() - length * math.cos(angle)))  # fmt: skip

        minutes = now.minute + now.second / 60
        hand((now.hour % 12 + minutes / 60) * 30, radius * 0.5, 5.0, qcolor(theme.text))
        hand(minutes * 6, radius * 0.74, 3.4, qcolor(theme.text))
        hand(now.second * 6, radius * 0.82, 1.6, qcolor(theme.accent), tail=radius * 0.16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.accent))
        painter.drawEllipse(center, 4.5, 4.5)


# --------------------------------------------------------------- world clock
class WorldClockWidget(WidgetWindow):
    kind = WORLD

    def build(self) -> None:
        self.now = extras.local_now
        self.title = QLabel("RELOJ MUNDIAL")
        self.title.setToolTip("Clic derecho para elegir las ciudades")
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(4)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addLayout(self.grid)
        layout.addStretch(1)
        self.rows: list[tuple[QLabel, QLabel, QLabel]] = []
        self._timer = QTimer(self, interval=20_000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def cities(self) -> list[str]:
        chosen = self.cfg.options.get("ciudades")
        if isinstance(chosen, list):
            chosen = [c for c in chosen if c in extras.CITIES][:4]
            if chosen:
                return chosen
        return list(extras.DEFAULT_CITIES)

    def set_cities(self, cities: list[str]) -> None:
        self.cfg.options["ciudades"] = [c for c in cities if c in extras.CITIES][:4]
        self.options_changed.emit()
        self.refresh()

    def refresh(self) -> None:
        for row in self.rows:
            for label in row:
                self.grid.removeWidget(label)
                label.hide()
                label.deleteLater()
        self.rows = []
        now = self.now()
        for index, city in enumerate(self.cities()):
            info = extras.city_time(city, now)
            if info is None:
                continue
            day = {-1: " · ayer", 1: " · mañana"}.get(info.day_shift, "")
            name, detail, clock = QLabel(city), QLabel(extras.offset_text(info.hours) + day), QLabel(hora(info.time))
            clock.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.grid.addWidget(name, index * 2, 0)
            self.grid.addWidget(detail, index * 2 + 1, 0)
            self.grid.addWidget(clock, index * 2, 1, 2, 1)
            self.rows.append((name, detail, clock))
        self.apply_theme()

    def apply_theme(self) -> None:
        _title(self, self.title)
        for name, detail, clock in getattr(self, "rows", []):
            _text(self, name, 14, QFont.DemiBold)
            _text(self, detail, 12, dim=True)
            _text(self, clock, 24, QFont.Bold if self.theme.style.display_bold else QFont.Medium, display=True)

    def city_menu(self) -> QMenu:
        menu = QMenu(self)
        round_corners(menu)
        chosen = self.cities()
        for city in sorted(extras.CITIES):
            action = menu.addAction(city)
            action.setCheckable(True)
            action.setChecked(city in chosen)
            action.setEnabled(city in chosen or len(chosen) < 4)
            action.toggled.connect(lambda on, c=city: self.set_cities([*self.cities(), c] if on else [x for x in self.cities() if x != c]))
        return menu

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.city_menu().exec(event.globalPos())


# ----------------------------------------------------------------- countdown
class CountdownDialog(QDialog):
    def __init__(self, title: str, target: date, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cuenta atrás")
        self.name = QLineEdit(title)
        self.name.setMaxLength(30)
        self.date = QDateEdit(QDate(target.year, target.month, target.day))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("d 'de' MMMM 'de' yyyy")
        form = QFormLayout(self)
        form.addRow("Para", self.name)
        form.addRow("Fecha", self.date)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> tuple[str, date]:
        chosen = self.date.date()
        return self.name.text().strip() or "Cuenta atrás", date(chosen.year(), chosen.month(), chosen.day())


class CountdownWidget(WidgetWindow):
    kind = COUNTDOWN

    def build(self) -> None:
        self.today = date.today
        self.title = QLabel()
        self.number = QLabel()
        self.caption = QLabel()
        self.edit_button = _small_button("Cambiar", "Elegir el día y el nombre")
        self.edit_button.clicked.connect(self.edit)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.edit_button)
        line = QHBoxLayout()
        line.setSpacing(10)
        line.addWidget(self.number, 0, Qt.AlignBottom)
        line.addWidget(self.caption, 1, Qt.AlignBottom)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addLayout(top)
        layout.addStretch(1)
        layout.addLayout(line)
        layout.addStretch(1)
        self._timer = QTimer(self, interval=600_000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def target(self) -> tuple[str, date]:
        chosen = extras.parse_date(self.cfg.options.get("fecha"))
        if chosen is None:
            return "Año nuevo", extras.next_new_year(self.today())
        return str(self.cfg.options.get("titulo") or "Cuenta atrás"), chosen

    def set_target(self, title: str, target: date) -> None:
        self.cfg.options["titulo"], self.cfg.options["fecha"] = title[:30], target.isoformat()
        self.options_changed.emit()
        self.refresh()

    def edit(self) -> None:
        dialog = CountdownDialog(*self.target(), self)
        if dialog.exec() == QDialog.Accepted:
            self.set_target(*dialog.values())

    def refresh(self) -> None:
        title, target = self.target()
        big, small = extras.countdown_text(target, self.today())
        self.title.setText(title.upper())
        self.title.setToolTip(target.strftime("%d/%m/%Y"))
        self.number.setText(big)
        self.caption.setText(small)

    def apply_theme(self) -> None:
        _title(self, self.title)
        style = self.theme.style
        self.number.setFont(fonts.make(style.display_fonts, 54, QFont.Bold if style.display_bold else QFont.DemiBold))
        self.number.setStyleSheet(f"color: {css(self.theme.accent)}; background: transparent;")
        _text(self, self.caption, 15, dim=True)
        self.edit_button.setStyleSheet(_button_sheet(self))


# ----------------------------------------------------------- saying of the day
class QuoteWidget(WidgetWindow):
    kind = QUOTE

    def build(self) -> None:
        self.today = date.today
        self.offset = 0
        self.title = QLabel("FRASE DEL DÍA")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.more = _small_button("Otra", "Ver otra frase")
        self.more.clicked.connect(self.another)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.more)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.addLayout(top)
        layout.addWidget(self.text, 1)
        self._timer = QTimer(self, interval=600_000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def another(self) -> None:
        self.offset += 1
        self.refresh()

    def refresh(self) -> None:
        self.text.setText(f"«{extras.saying_of_the_day(self.today(), self.offset)}»")

    def apply_theme(self) -> None:
        _title(self, self.title)
        font = fonts.make(self.theme.style.display_fonts, 19, QFont.Medium)
        font.setItalic(True)
        self.text.setFont(font)
        self.text.setStyleSheet(f"color: {css(self.theme.text)}; background: transparent;")
        self.more.setStyleSheet(_button_sheet(self))


# -------------------------------------------------------------------- habits
class HabitDays(QWidget):
    """Seven circles for one habit; a click ticks or unticks a day."""

    def __init__(self, owner: "HabitsWidget", name: str) -> None:
        super().__init__()
        self.owner, self.name = owner, name
        self.setFixedHeight(26)
        self.setCursor(Qt.PointingHandCursor)

    def _cell(self, index: int) -> QRectF:
        width = self.width() / 7
        return QRectF(index * width, 0, width, self.height())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        index = int(event.position().x() // (self.width() / 7))
        days = extras.week_days(self.owner.today())
        if 0 <= index < 7 and days[index] <= self.owner.today():
            self.owner.toggle(self.name, days[index])

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.owner.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        done = set(self.owner.habits().get(self.name, []))
        today = self.owner.today()
        for index, day in enumerate(extras.week_days(today)):
            cell = self._cell(index)
            radius = min(cell.width(), cell.height()) / 2 - 3
            if day.isoformat() in done:
                painter.setPen(Qt.NoPen)
                painter.setBrush(qcolor(theme.accent))
            else:
                painter.setPen(QPen(qcolor(theme.text, 0.55 if day <= today else 0.18), 1.6))
                painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(cell.center(), radius, radius)
            if day == today:
                painter.setPen(QPen(qcolor(theme.text, 0.9), 1))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(cell.center(), radius + 2.5, radius + 2.5)


class WeekHeader(QWidget):
    def __init__(self, owner: "HabitsWidget", days: list[date]) -> None:
        super().__init__()
        self.owner, self.days = owner, days
        self.setFixedHeight(16)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.owner.theme
        painter = QPainter(self)
        painter.setFont(fonts.make(theme.style.ui_fonts, 10, QFont.DemiBold))
        width = self.width() / 7
        for index, day in enumerate(self.days):
            painter.setPen(qcolor(theme.text, 1.0 if day == self.owner.today() else theme.style.dim_alpha))
            painter.drawText(QRectF(index * width, 0, width, self.height()), Qt.AlignCenter, "LMXJVSD"[index])


class HabitsWidget(WidgetWindow):
    kind = HABITS

    def build(self) -> None:
        self.today = date.today
        self.title = QLabel("HÁBITOS")
        self.title.setToolTip("Clic en un círculo para marcar el día · clic derecho en un nombre para cambiarlo o quitarlo")
        self.add_button = _small_button("+", "Añadir un hábito")
        self.add_button.clicked.connect(self.add_habit)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.add_button)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(6)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(10)
        layout.addLayout(top)
        layout.addLayout(self.grid)
        layout.addStretch(1)
        self.parts: list[QWidget] = []
        self.rebuild()

    def habits(self) -> dict[str, list[str]]:
        if "habitos" not in self.cfg.options:
            self.cfg.options["habitos"] = extras.clean_habits(None)
        return extras.clean_habits(self.cfg.options["habitos"])

    def _store(self, habits: dict[str, list[str]]) -> None:
        self.cfg.options["habitos"] = habits
        self.options_changed.emit()
        self.rebuild()

    def toggle(self, name: str, day: date) -> None:
        habits = self.habits()
        habits[name] = extras.toggle_day(habits.get(name, []), day)
        self._store(habits)

    def add_habit(self, name: str | None = None) -> None:
        if name is None:
            name, ok = QInputDialog.getText(self, "Nuevo hábito", "¿Qué quieres hacer cada día?")
            if not ok:
                return
        name = (name or "").strip()[:24]
        habits = self.habits()
        if name and name not in habits and len(habits) < 5:
            habits[name] = []
            self._store(habits)

    def remove_habit(self, name: str) -> None:
        habits = self.habits()
        habits.pop(name, None)
        self._store(habits)

    def rename_habit(self, name: str, new: str) -> None:
        new = new.strip()[:24]
        habits = self.habits()
        if new and new not in habits and name in habits:
            self._store({(new if key == name else key): days for key, days in habits.items()})

    def rebuild(self) -> None:
        for part in self.parts:
            self.grid.removeWidget(part)
            part.hide()
            part.deleteLater()
        self.parts = []
        days = extras.week_days(self.today())
        header = WeekHeader(self, days)
        self.grid.addWidget(header, 0, 1)
        self.parts.append(header)
        for row, (name, done) in enumerate(self.habits().items(), start=1):
            label = QLabel(name)
            label.setContextMenuPolicy(Qt.CustomContextMenu)
            label.customContextMenuRequested.connect(lambda pos, n=name, w=label: self._name_menu(n, w.mapToGlobal(pos)))
            count = extras.streak(done, self.today())
            streak = QLabel(f"{count} 🔥" if count >= 2 else "")
            streak.setToolTip(f"{count} días seguidos")
            circles = HabitDays(self, name)
            self.grid.addWidget(label, row, 0)
            self.grid.addWidget(circles, row, 1)
            self.grid.addWidget(streak, row, 2)
            self.parts += [label, circles, streak]
        self.grid.setColumnStretch(1, 1)
        self.add_button.setVisible(len(self.habits()) < 5)
        self.apply_theme()

    def _name_menu(self, name: str, where) -> None:  # noqa: ANN001
        menu = QMenu(self)
        round_corners(menu)
        menu.addAction("Cambiar el nombre…", lambda: self._ask_rename(name))
        menu.addAction("Quitar", lambda: self.remove_habit(name))
        menu.exec(where)

    def _ask_rename(self, name: str) -> None:
        new, ok = QInputDialog.getText(self, "Cambiar el nombre", "Nombre del hábito", text=name)
        if ok:
            self.rename_habit(name, new)

    def apply_theme(self) -> None:
        _title(self, self.title)
        self.add_button.setStyleSheet(_button_sheet(self))
        for part in getattr(self, "parts", []):
            if isinstance(part, QLabel):
                _text(self, part, 13, QFont.Medium)
            part.update()


# --------------------------------------------------------------------- water
class Glasses(QWidget):
    def __init__(self, owner: "WaterWidget") -> None:
        super().__init__()
        self.owner = owner
        self.setFixedHeight(30)

    def paintEvent(self, _event) -> None:  # noqa: N802
        theme = self.owner.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        count = self.owner.glasses()
        width = self.width() / extras.WATER_GOAL
        for index in range(extras.WATER_GOAL):
            x = index * width + width / 2
            glass = QPainterPath()
            glass.moveTo(x - 8, 3)
            glass.lineTo(x - 6, 27)
            glass.lineTo(x + 6, 27)
            glass.lineTo(x + 8, 3)
            if index < count:
                painter.fillPath(glass, qcolor(theme.accent, 0.9))
            painter.setPen(QPen(qcolor(theme.text, 0.75 if index < count else 0.35), 1.4))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(glass)


class WaterWidget(WidgetWindow):
    kind = WATER
    REMIND_EVERY = 60 * 60  # seconds

    def build(self) -> None:
        self.today = date.today
        self.clock = time.monotonic
        self.hour = lambda: datetime.now().hour
        self.title = QLabel("AGUA")
        self.count = QLabel()
        self.glasses_view = Glasses(self)
        self.plus = _small_button("+ Vaso", "Me he bebido un vaso")
        self.plus.clicked.connect(lambda: self.add(1))
        self.minus = _small_button("−", "Quitar un vaso")
        self.minus.clicked.connect(lambda: self.add(-1))
        buttons = QHBoxLayout()
        buttons.addWidget(self.count, 1)
        buttons.addWidget(self.minus)
        buttons.addWidget(self.plus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addWidget(self.glasses_view)
        layout.addStretch(1)
        layout.addLayout(buttons)
        self._last = self.clock()
        self._timer = QTimer(self, interval=60_000, timeout=self.check_reminder)
        self._timer.start()
        self.refresh()

    def glasses(self) -> int:
        return extras.water_today(self.cfg.options, self.today())

    def add(self, amount: int) -> None:
        self.cfg.options["vasos"] = max(0, min(30, self.glasses() + amount))
        self.cfg.options["fecha"] = self.today().isoformat()
        self._last = self.clock()
        self.options_changed.emit()
        self.refresh()

    def check_reminder(self) -> None:
        """Once an hour, between 9 and 22 h, if the day's glasses are not there yet."""
        if self.glasses() >= extras.WATER_GOAL or not 9 <= self.hour() < 22:
            return
        if self.clock() - self._last >= self.REMIND_EVERY:
            self._last = self.clock()
            self.message.emit(f"Un vaso de agua: llevas {self.glasses()} de {extras.WATER_GOAL}")

    def refresh(self) -> None:
        count = self.glasses()
        self.count.setText(f"{count} de {extras.WATER_GOAL}" + (" · ¡hecho!" if count >= extras.WATER_GOAL else ""))
        self.glasses_view.update()

    def apply_theme(self) -> None:
        _title(self, self.title)
        _text(self, self.count, 16, QFont.DemiBold, display=True)
        self.plus.setStyleSheet(_button_sheet(self, primary=True))
        self.minus.setStyleSheet(_button_sheet(self))
        self.glasses_view.update()


# --------------------------------------------------------------------- power
def power_action(action: str) -> None:
    """Lock, sleep, restart or shut down Windows. Nothing elsewhere."""
    if sys.platform != "win32":
        return
    import ctypes

    if action == "bloquear":
        ctypes.windll.user32.LockWorkStation()  # type: ignore[attr-defined]
    elif action == "suspender":
        ctypes.windll.powrprof.SetSuspendState(0, 1, 0)  # type: ignore[attr-defined]
    elif action == "reiniciar":
        subprocess.Popen(["shutdown", "/r", "/t", "0"], creationflags=0x08000000)  # noqa: S603, S607
    elif action == "apagar":
        subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=0x08000000)  # noqa: S603, S607


class PowerWidget(WidgetWindow):
    kind = POWER

    def build(self) -> None:
        self.run = power_action
        self.title = QLabel("ENERGÍA")
        self.buttons: dict[str, QPushButton] = {}
        row = QHBoxLayout()
        row.setSpacing(6)
        for key, text, tip, confirm in (
            ("bloquear", "Bloquear", "Bloquear el equipo (Win + L)", False),
            ("suspender", "Suspender", "Suspender: dos clics", True),
            ("reiniciar", "Reiniciar", "Reiniciar: dos clics", True),
            ("apagar", "Apagar", "Apagar: dos clics", True),
        ):
            if confirm:
                button = ConfirmButton(text, tip)
                button.confirmed.connect(lambda k=key: self.run(k))
            else:
                button = _small_button(text, tip)
                button.clicked.connect(lambda _=False, k=key: self.run(k))
            self.buttons[key] = button
            row.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addStretch(1)
        layout.addLayout(row)

    def apply_theme(self) -> None:
        _title(self, self.title)
        for key, button in self.buttons.items():
            button.setStyleSheet(_button_sheet(self, primary=key == "apagar").replace("padding: 6px 16px", "padding: 6px 8px").replace("padding: 6px 12px", "padding: 6px 8px"))


# --------------------------------------------------------------- photo frame
class PhotoFrameWidget(WidgetWindow):
    kind = PHOTOS
    EVERY_MS = 30_000

    def build(self) -> None:
        self.pictures: list[Path] = []
        self.index = 0
        self._pixmap: QPixmap | None = None
        self.setToolTip("Clic: siguiente · doble clic: abrir · clic derecho: elegir carpeta")
        self._timer = QTimer(self, interval=self.EVERY_MS, timeout=self.next)
        self._timer.start()
        self.reload()

    def folder(self) -> Path:
        chosen = self.cfg.options.get("carpeta")
        return Path(chosen) if isinstance(chosen, str) and chosen else special_folder("pictures")

    def set_folder(self, folder: Path) -> None:
        self.cfg.options["carpeta"] = str(folder)
        self.options_changed.emit()
        self.reload()

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Carpeta de fotos", str(self.folder()))
        if folder:
            self.set_folder(Path(folder))

    def reload(self) -> None:
        self.pictures = extras.pictures_in(self.folder())
        self.index = 0
        self._load()

    def next(self) -> None:
        if self.pictures:
            self.index = (self.index + 1) % len(self.pictures)
            self._load()

    def _load(self) -> None:
        self._pixmap = None
        if self.pictures:
            reader = QImageReader(str(self.pictures[self.index]))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                ratio = max(self.width() * 2 / max(1, size.width()), self.height() * 2 / max(1, size.height()))
                if ratio < 1:
                    reader.setScaledSize(QSize(round(size.width() * ratio), round(size.height() * ratio)))
            image = reader.read()
            if not image.isNull():
                self._pixmap = QPixmap.fromImage(image)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.finish_drag(event):
            return
        if event.button() == Qt.LeftButton:
            self.next()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self.pictures:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.pictures[self.index])))

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        round_corners(menu)
        menu.addAction("Elegir carpeta…", self.choose_folder)
        menu.addAction("Siguiente foto", self.next)
        if self.pictures:
            menu.addAction("Abrir esta foto", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.pictures[self.index]))))
        menu.exec(event.globalPos())

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        inner = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        radius = max(0.0, self.corner_radius() - 6)
        if self._pixmap is None:
            painter.setPen(qcolor(self.theme.text, self.theme.style.dim_alpha))
            painter.setFont(fonts.make(self.theme.style.ui_fonts, 13))
            painter.drawText(inner, Qt.AlignCenter | Qt.TextWordWrap, "Sin fotos en esta carpeta.\nClic derecho para elegir otra.")
            return
        clip = QPainterPath()
        clip.addRoundedRect(inner, radius, radius)
        painter.setClipPath(clip)
        source = QRectF(*extras.cover_rect((self._pixmap.width(), self._pixmap.height()), (round(inner.width()), round(inner.height()))))
        painter.drawPixmap(inner, self._pixmap, source)


# ------------------------------------------------------------------ launcher
class LauncherWidget(WidgetWindow):
    kind = LAUNCHER
    COLUMNS = 4

    def build(self) -> None:
        self.setAcceptDrops(True)
        self.title = QLabel("ACCESOS")
        self.title.setToolTip("Arrastra aquí apps, carpetas o archivos · clic derecho en uno para quitarlo")
        self.hint = QLabel("Arrastra aquí tus apps y carpetas")
        self.hint.setAlignment(Qt.AlignCenter)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addWidget(self.hint, 1)
        layout.addLayout(self.grid)
        layout.addStretch(1)
        self.tiles: list[QToolButton] = []
        self.rebuild()

    def items(self) -> list[str]:
        items = self.cfg.options.get("items")
        return [i for i in items if isinstance(i, str)][:12] if isinstance(items, list) else []

    def set_items(self, items: list[str]) -> None:
        self.cfg.options["items"] = items[:12]
        self.options_changed.emit()
        self.rebuild()

    def rebuild(self) -> None:
        for tile in self.tiles:
            self.grid.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.tiles = []
        ratio = self.devicePixelRatioF()
        for index, path in enumerate(self.items()):
            tile = QToolButton()
            tile.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            tile.setIcon(pixmap_for(path, self.theme, 34, ratio))
            tile.setIconSize(QSize(34, 34))
            name = display_name(path)
            tile.setText(name if len(name) <= 11 else name[:10] + "…")
            tile.setToolTip(name)
            tile.setCursor(Qt.PointingHandCursor)
            tile.setFocusPolicy(Qt.NoFocus)
            tile.clicked.connect(lambda _=False, p=path: self.open(p))
            tile.setContextMenuPolicy(Qt.CustomContextMenu)
            tile.customContextMenuRequested.connect(lambda pos, p=path, t=tile: self._tile_menu(p, t.mapToGlobal(pos)))
            self.grid.addWidget(tile, index // self.COLUMNS, index % self.COLUMNS)
            self.tiles.append(tile)
        self.hint.setVisible(not self.tiles)
        self.apply_theme()

    def open(self, path: str) -> None:
        try:
            launch(path)
        except OSError as exc:
            self.message.emit(f"No se ha podido abrir {display_name(path)}: {exc.strerror or exc}")

    def _tile_menu(self, path: str, where) -> None:  # noqa: ANN001
        menu = QMenu(self)
        round_corners(menu)
        menu.addAction("Abrir", lambda: self.open(path))
        menu.addAction("Quitar de aquí", lambda: self.set_items([i for i in self.items() if i != path]))
        menu.exec(where)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.set_items([*self.items(), *[p for p in paths if p not in self.items()]])

    def apply_theme(self) -> None:
        _title(self, self.title)
        _text(self, self.hint, 13, dim=True)
        theme = self.theme
        sheet = (f"QToolButton {{ color: {css(theme.text)}; background: transparent; border: none; border-radius: 10px;"
                 f" padding: 4px 2px; font-size: 11px; }} QToolButton:hover {{ background: {css(theme.text, 0.12)}; }}")  # fmt: skip
        for tile in getattr(self, "tiles", []):
            tile.setStyleSheet(sheet)


MORE_FACTORIES = {
    RECYCLE: RecycleBinWidget, MUSIC: MusicWidget, ANALOG: AnalogClockWidget, WORLD: WorldClockWidget,
    COUNTDOWN: CountdownWidget, QUOTE: QuoteWidget, HABITS: HabitsWidget, WATER: WaterWidget,
    POWER: PowerWidget, PHOTOS: PhotoFrameWidget, LAUNCHER: LauncherWidget,
}  # fmt: skip
