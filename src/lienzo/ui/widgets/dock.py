"""The bar: your pinned apps, the programs you have open and what the taskbar used to offer.

It works in two ways. As a *floating dock* it only launches things. When
Lienzo replaces the Windows taskbar it moves into the strip the taskbar
occupied and offers all of it: the weather, Start, search, task view, the
open windows, the notification area icons, network/sound/battery (quick
settings), the time (notifications) and "show desktop".

In that strip it has two looks: a floating pill while the desktop is in view,
and a band from edge to edge while a program is maximised, because a pill
floating on a slice of wallpaper under a full-screen window looks out of place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QSpacerItem,
    QWidget,
)

from ...core import sysinfo
from ...core.desktop import VK_LWIN, NoDesktop
from ...core.geometry import Rect
from ...core.layouts import DOCK, SIZES
from ...core.paths import special_folder
from ...core.shortcuts import desktop_shortcuts, display_name, launch
from ...core.style import Theme
from ...core.taskbar import (
    ACTIVATE,
    LAUNCH,
    MINIMIZE,
    Entry,
    Pinned,
    build_entries,
    click_action,
    describe_pinned,
)
from ...core.textos import hora
from ...core.weather import Weather
from .. import fonts
from ..desktop_popup import DesktopPopup
from ..glyphs import (
    BATTERY,
    CHEVRON_UP,
    DESKTOP,
    SEARCH,
    SHOW_DESKTOP,
    SPEAKER,
    START,
    TASK_VIEW,
    paint_glyph,
)
from ..icons import pixmap_for
from ..menu import round_corners
from ..painting import css, qcolor
from ..panel import WidgetWindow
from ..tray_popup import TrayPopup

MAX_ITEMS = 16
RENDER_SIZE = 64  # icons are fetched once at this size and scaled when painting
POLL_MS = 400
REACT_MS = 30  # after Windows reports a window change, look again this soon (several reports become one look)
STRIP_MARGIN = 3  # air above and below the bar inside the taskbar strip
MIN_STRIP = 36  # a strip thinner than this cannot hold the bar
BAND_ALPHA = 0.84  # under a maximised program the bar is denser than the glass of the widgets
VK_A, VK_D, VK_N, VK_S, VK_W, VK_TAB = 0x41, 0x44, 0x4E, 0x53, 0x57, 0x09
STATUS_MS = 10_000


@dataclass(frozen=True)
class Metrics:
    """Every size of the bar, derived from its height."""

    height: int
    icon: int
    hover: int
    cell_w: int
    cell_h: int
    padding: int
    glyph: int
    radius: float

    @classmethod
    def floating(cls) -> "Metrics":
        return cls(height=SIZES[DOCK][1], icon=44, hover=54, cell_w=58, cell_h=60, padding=12, glyph=24, radius=26.0)

    @classmethod
    def for_strip(cls, strip_height: int) -> "Metrics":
        height = max(32, min(56, strip_height - 2 * STRIP_MARGIN))
        icon = max(20, height - 14)
        # padding: the ends of the pill are round, so the first and last icons need room from them
        return cls(height=height, icon=icon, hover=icon + 4, cell_w=icon + 14, cell_h=height - 6, padding=max(12, round(height * 0.32)),
                   glyph=round(icon * 0.64), radius=height / 2)  # fmt: skip


class BarButton(QWidget):
    """Anything clickable on the bar: lights up under the cursor."""

    clicked = Signal()

    def __init__(self, theme: Theme, metrics: Metrics, tooltip: str = "") -> None:
        super().__init__()
        self.theme = theme
        self.metrics = metrics
        self._hover = False
        self._pressed = False
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.apply_metrics()

    def apply_metrics(self) -> None:
        self.setFixedSize(self.metrics.cell_w, self.metrics.cell_h)

    def restyle(self, theme: Theme, metrics: Metrics) -> None:
        self.theme, self.metrics = theme, metrics
        self.apply_metrics()
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton or not self._pressed:
            return
        self._pressed = False
        self.update()
        if self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paint_hover(self, painter: QPainter) -> None:
        if self._hover:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(self.theme.text, 0.18 if self._pressed else 0.11))
            rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
            painter.drawRoundedRect(rect, 9, 9)


class GlyphButton(BarButton):
    def __init__(self, kind: str, theme: Theme, metrics: Metrics, tooltip: str) -> None:
        self.kind = kind
        super().__init__(theme, metrics, tooltip)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        self.paint_hover(painter)
        size = self.metrics.glyph
        rect = QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size)
        paint_glyph(painter, self.kind, rect, qcolor(self.theme.text, 0.92))


class ClockButton(BarButton):
    """Time over date, like the corner of the taskbar."""

    def __init__(self, theme: Theme, metrics: Metrics) -> None:
        self._now = datetime.now  # replaceable in tests
        self._time, self._date = "", ""
        super().__init__(theme, metrics, "Notificaciones y calendario")
        self._timer = QTimer(self, interval=1000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def _fonts(self) -> tuple[QFont, QFont]:
        big = self.metrics.height >= 60
        families = self.theme.style.ui_fonts
        return fonts.make(families, 15 if big else 12, QFont.DemiBold), fonts.make(families, 12 if big else 10, QFont.Normal)

    def apply_metrics(self) -> None:
        time_font, date_font = self._fonts()
        width = max(QFontMetrics(time_font).horizontalAdvance("00:00"), QFontMetrics(date_font).horizontalAdvance("00/00/0000"))
        self.setFixedSize(width + 18, self.metrics.cell_h)

    def refresh(self) -> None:
        now = self._now()
        time, date = hora(now), f"{now.day:02d}/{now.month:02d}/{now.year}"
        if (time, date) != (self._time, self._date):
            self._time, self._date = time, date
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        self.paint_hover(painter)
        time_font, date_font = self._fonts()
        gap = 1
        time_h, date_h = QFontMetrics(time_font).height(), QFontMetrics(date_font).height()
        top = (self.height() - time_h - gap - date_h) / 2
        painter.setFont(time_font)
        painter.setPen(qcolor(self.theme.text))
        painter.drawText(QRectF(0, top, self.width(), time_h), Qt.AlignCenter, self._time)
        painter.setFont(date_font)
        painter.setPen(qcolor(self.theme.text, self.theme.style.dim_alpha + 0.1))
        painter.drawText(QRectF(0, top + time_h + gap, self.width(), date_h), Qt.AlignCenter, self._date)


class TextButton(BarButton):
    """A glyph with one or two lines of text beside it (weather, search)."""

    def __init__(self, theme: Theme, metrics: Metrics, tooltip: str, glyph: str, *, pill: bool = False) -> None:
        self.glyph = glyph
        self.lines: tuple[str, ...] = ()
        self.pill = pill
        super().__init__(theme, metrics, tooltip)

    def _fonts(self) -> tuple[QFont, QFont]:
        families = self.theme.style.ui_fonts
        return fonts.make(families, 12, QFont.DemiBold), fonts.make(families, 10, QFont.Normal)

    def set_lines(self, *lines: str) -> None:
        self.lines = tuple(line for line in lines if line)
        self.apply_metrics()
        self.update()

    def apply_metrics(self) -> None:
        first, second = self._fonts()
        widths = [QFontMetrics(first if i == 0 else second).horizontalAdvance(line) for i, line in enumerate(self.lines)]
        text = max(widths, default=0)
        glyph = self.metrics.glyph
        self.setFixedSize(12 + glyph + (8 + text if text else 0) + 12, self.metrics.cell_h)

    def paint_hover(self, painter: QPainter) -> None:
        if self.pill:  # the search box is always drawn, a little lighter under the cursor
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(self.theme.text, 0.16 if self._hover else 0.09))
            rect = QRectF(self.rect()).adjusted(2, 6, -2, -6)
            painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        else:
            super().paint_hover(painter)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        self.paint_hover(painter)
        size = self.metrics.glyph
        paint_glyph(painter, self.glyph, QRectF(12, (self.height() - size) / 2, size, size), qcolor(self.theme.text, 0.92))
        if not self.lines:
            return
        first, second = self._fonts()
        left = 12 + size + 8
        heights = [QFontMetrics(first if i == 0 else second).height() for i in range(len(self.lines))]
        top = (self.height() - sum(heights)) / 2
        for index, line in enumerate(self.lines):
            painter.setFont(first if index == 0 else second)
            painter.setPen(qcolor(self.theme.text, 1.0 if index == 0 else self.theme.style.dim_alpha + 0.1))
            painter.drawText(QRectF(left, top, self.width() - left, heights[index]), Qt.AlignLeft | Qt.AlignVCenter, line)
            top += heights[index]


class StatusButton(BarButton):
    """Network, sound and battery, together, like Windows: one click opens quick settings."""

    def __init__(self, theme: Theme, metrics: Metrics) -> None:
        self.network = sysinfo.network_kind()
        self.power = sysinfo.battery()
        super().__init__(theme, metrics, "")
        self._timer = QTimer(self, interval=STATUS_MS, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def _glyphs(self) -> list[str]:
        return [self.network, SPEAKER] + ([BATTERY] if self.power is not None else [])

    def apply_metrics(self) -> None:
        self.setFixedSize(10 + len(self._glyphs()) * (self.metrics.glyph + 6) + 4, self.metrics.cell_h)

    def refresh(self) -> None:
        network, power = sysinfo.network_kind(), sysinfo.battery()
        changed_size = (power is None) != (self.power is None)
        self.network, self.power = network, power
        names = {sysinfo.WIFI: "Wi-Fi", sysinfo.CABLE: "Red por cable", sysinfo.OFFLINE: "Sin conexión"}
        tip = [names.get(network, "Red"), "Sonido"]
        if power is not None:
            tip.append(f"Batería {power[0]} %" + (" (cargando)" if power[1] else ""))
        self.setToolTip(" · ".join(tip) + "\nClic: ajustes rápidos")
        if changed_size:
            self.apply_metrics()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        self.paint_hover(painter)
        size = self.metrics.glyph
        x = 8.0
        for glyph in self._glyphs():
            level = self.power[0] / 100 if glyph == BATTERY and self.power else None
            paint_glyph(painter, glyph, QRectF(x, (self.height() - size) / 2, size, size), qcolor(self.theme.text, 0.92), level)
            x += size + 6


class Separator(QWidget):
    def __init__(self, theme: Theme, metrics: Metrics) -> None:
        super().__init__()
        self.restyle(theme, metrics)

    def restyle(self, theme: Theme, metrics: Metrics) -> None:
        self.theme = theme
        self.setFixedSize(13, metrics.cell_h)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        inset = self.height() * 0.24
        painter.setPen(qcolor(self.theme.text, 0.2))
        painter.drawLine(QPoint(self.width() // 2, round(inset)), QPoint(self.width() // 2, round(self.height() - inset)))


class AppButton(BarButton):
    """A pinned app or an open program."""

    activated = Signal(str)
    middle_clicked = Signal(str)
    menu_requested = Signal(str, QPoint)

    def __init__(self, entry: Entry, theme: Theme, metrics: Metrics) -> None:
        self.entry = entry
        self.active = False
        self._scale = 1.0
        self._pixmap = None
        super().__init__(theme, metrics, entry.tooltip())
        self._animation = QVariantAnimation(self, duration=140, easingCurve=QEasingCurve.OutCubic)
        self._animation.valueChanged.connect(self._on_step)
        self.clicked.connect(lambda: self.activated.emit(self.entry.key))
        self._load_pixmap()

    @property
    def name(self) -> str:
        return self.entry.name

    def _load_pixmap(self) -> None:
        self._pixmap = pixmap_for(self.entry.path or self.entry.name, self.theme, RENDER_SIZE, self.devicePixelRatioF())

    def restyle(self, theme: Theme, metrics: Metrics) -> None:
        # Only the colours and the font change the picture (tiles with initials); fetching the
        # real icon again on every step of the opacity slider would make it stutter.
        reload = (theme.palette, theme.style.display_fonts, theme.icons) != (self.theme.palette, self.theme.style.display_fonts, self.theme.icons)
        super().restyle(theme, metrics)
        if reload:
            self._load_pixmap()

    def set_entry(self, entry: Entry, active: bool) -> None:
        if entry != self.entry or active != self.active:
            self.entry, self.active = entry, active
            self.setToolTip(entry.tooltip())
            self.update()

    def _animate_to(self, scale: float) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._scale)
        self._animation.setEndValue(scale)
        self._animation.start()

    def _on_step(self, value) -> None:  # noqa: ANN001
        self._scale = float(value)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_to(self.metrics.hover / self.metrics.icon)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_to(1.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._animate_to(0.9)
        elif event.button() == Qt.MiddleButton:
            self.middle_clicked.emit(self.entry.key)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            inside = self.rect().contains(event.position().toPoint())
            self._animate_to(self.metrics.hover / self.metrics.icon if inside else 1.0)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.menu_requested.emit(self.entry.key, event.globalPos())

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        size = self.metrics.icon * self._scale
        target = QRectF((self.width() - size) / 2, (self.height() - size) / 2 - 1, size, size)
        painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
        if self.entry.running:  # a dot under an open program, a bar under the one in use
            width = 14.0 if self.active else 4.0
            mark = QRectF((self.width() - width) / 2, self.height() - 4, width, 3)
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(self.theme.accent) if self.active else qcolor(self.theme.text, 0.7))
            painter.drawRoundedRect(mark, 1.5, 1.5)


class DockWidget(WidgetWindow):
    kind = DOCK
    room_for_effects = False  # thin: a shadow or glow would push its content out of the panel
    extra_flags = Qt.WindowDoesNotAcceptFocus  # a click on the bar must not take the focus from your program
    menu_requested = Signal(QPoint)  # right click on an empty part of the bar
    portal_requested = Signal(str)  # from the desktop in mini: "make a portal of this folder"

    def build(self) -> None:
        self.desktop = NoDesktop()
        self.metrics = Metrics.floating()
        self.strip: QRect | None = None
        self.band = False  # edge to edge, because a program is maximised
        self.entries: list[Entry] = []
        self.buttons: list[AppButton] = []
        self._by_key: dict[str, AppButton] = {}
        self._pinned: dict[str, Pinned] = {}
        self._order: list[str] = []
        self._foreground = 0
        self._popup: DesktopPopup | None = None
        self.tray_host = None  # the notification area (set by the app on Windows)
        self.desktop_handler = None  # what the desktop button does when the app has a desktop window
        self._tray_popup: TrayPopup | None = None
        self.weather: Weather | None = None
        self._floating_centre: int | None = None  # where the floating dock was while it acts as taskbar

        theme, metrics = self.theme, self.metrics
        self.start_button = GlyphButton(START, theme, metrics, "Inicio")
        self.desktop_button = GlyphButton(DESKTOP, theme, metrics, "Tu escritorio")
        self.weather_button = TextButton(theme, metrics, "El tiempo", "nubes")
        self.search_button = TextButton(theme, metrics, "Buscar en el equipo y en la web", SEARCH, pill=True)
        self.search_button.set_lines("Buscar")
        self.task_view_button = GlyphButton(TASK_VIEW, theme, metrics, "Vista de tareas")
        self.tray_button = GlyphButton(CHEVRON_UP, theme, metrics, "Iconos de la bandeja")
        self.status_button = StatusButton(theme, metrics)
        self.clock_button = ClockButton(theme, metrics)
        self.show_desktop_button = GlyphButton(SHOW_DESKTOP, theme, metrics, "Minimizar todo y mostrar el escritorio")
        self.left_separator, self.right_separator = Separator(theme, metrics), Separator(theme, metrics)
        self.hint = QLabel("Arrastra aquí tus apps y carpetas")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setContentsMargins(10, 0, 14, 0)

        self.start_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN))
        self.desktop_button.clicked.connect(self._desktop_clicked)
        self.weather_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN, VK_W))  # the Windows widgets board
        self.search_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN, VK_S))
        self.task_view_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN, VK_TAB))
        self.tray_button.clicked.connect(self.toggle_tray_popup)
        self.status_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN, VK_A))
        self.clock_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN, VK_N))
        self.show_desktop_button.clicked.connect(lambda: self.desktop.press_keys(VK_LWIN, VK_D))  # Win + D, as Windows does

        self._apps = QHBoxLayout()
        self._apps.setContentsMargins(0, 0, 0, 0)
        self._apps.setSpacing(0)
        # As a band the apps stay in the middle of the screen and the system corner goes to the right
        # edge, like the Windows taskbar; these two gaps (empty while it is a pill) make that happen.
        self._lead_gap = QSpacerItem(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
        self._mid_gap = QSpacerItem(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
        self._corner = (self.right_separator, self.tray_button, self.status_button, self.clock_button, self.show_desktop_button)
        self._row = QHBoxLayout(self)
        self._row.setSpacing(0)
        self._row.addWidget(self.weather_button)  # the left edge, as in Windows
        self._row.addItem(self._lead_gap)
        for item in (self.start_button, self.search_button, self.task_view_button, self.desktop_button, self.left_separator):
            self._row.addWidget(item)
        self._row.addLayout(self._apps)
        self._row.addWidget(self.hint)
        self._row.addItem(self._mid_gap)
        for item in self._corner:
            self._row.addWidget(item)
        self._taskbar_parts = (self.start_button, self.search_button, self.task_view_button, *self._corner)

        self.setAcceptDrops(True)
        if "items" not in self.cfg.options:  # first time: bring what is on the desktop
            folders = [special_folder("desktop"), special_folder("public_desktop")]
            self.cfg.options["items"] = desktop_shortcuts(folders)
        self._poll = QTimer(self, interval=POLL_MS, timeout=self.refresh_windows)
        self._soon = QTimer(self, singleShot=True, interval=REACT_MS, timeout=self.refresh_windows)
        self._apply_mode()
        self._rebuild()

    def corner_radius(self) -> float:
        if self.band:
            return 0.0
        custom = self.theme.custom_radius
        return self.metrics.radius if custom is None else min(self.metrics.radius, float(custom))

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self.band:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        where = QRect(self.pos(), self.size())
        if self.theme.blurred and self.backdrop is not None and self.backdrop.covers(where):
            self.backdrop.paint(painter, QRectF(self.rect()), where)
        painter.fillRect(self.rect(), qcolor(self.theme.panel, max(self.theme.panel_alpha, BAND_ALPHA)))
        painter.setPen(QColor(255, 255, 255, 30))
        painter.drawLine(0, 0, self.width(), 0)

    @property
    def items(self) -> list[str]:
        return self.cfg.options.setdefault("items", [])

    @property
    def replacing_taskbar(self) -> bool:
        return self.strip is not None

    def area(self) -> Rect:
        if self.strip is not None:  # the strip is below the area the other widgets may use
            return self.strip.x(), self.strip.y(), self.strip.width(), self.strip.height()
        return super().area()

    def can_move(self) -> bool:
        return not self.replacing_taskbar  # as a taskbar it stays in the taskbar's place

    def can_pin(self) -> bool:
        return False  # a pin would sit on the icons; the bar is moved in edit mode or by dragging a gap

    def set_edit_mode(self, enabled: bool) -> None:
        super().set_edit_mode(enabled and not self.replacing_taskbar)  # as a taskbar it stays where the taskbar was

    def apply_theme(self) -> None:
        if not hasattr(self, "hint"):
            return
        self.hint.setFont(fonts.make(self.theme.style.ui_fonts, 13 if self.metrics.height >= 60 else 12, QFont.Medium))
        self.hint.setStyleSheet(f"color: {css(self.theme.text, self.theme.style.dim_alpha)};")
        for part in (self.start_button, self.desktop_button, self.search_button, self.task_view_button, self.weather_button,
                     self.tray_button, self.status_button, self.clock_button, self.show_desktop_button,
                     self.left_separator, self.right_separator, *self.buttons):  # fmt: skip
            part.restyle(self.theme, self.metrics)
        for popup in (self._popup, self._tray_popup):
            if popup is not None:
                popup.set_theme(self.theme, self.backdrop)

    # ------------------------------------------------------------------- modes
    def set_desktop(self, desktop) -> None:  # noqa: ANN001
        """Give the bar access to Windows: open programs, Start, quick settings."""
        self.desktop = desktop
        if desktop.available:
            self._poll.start()
            # Minimising or maximising should change the bar at once, not at the next poll
            desktop.watch_window_changes(self.window_changed)
            self.refresh_windows()
        else:
            self._poll.stop()

    def set_strip(self, strip: QRect | None) -> None:
        """Become the taskbar (``strip`` = where the Windows one was) or go back to a floating dock."""
        if strip is not None and strip.height() < MIN_STRIP:
            strip = None
        if strip == self.strip:
            return
        if self.strip is None:  # leaving the floating mode: remember where the dock was
            self._floating_centre = self.x() + self.width() // 2
        self.strip = QRect(strip) if strip is not None else None
        if self.strip is None:
            self.band = False
        self.metrics = Metrics.for_strip(strip.height()) if strip is not None else Metrics.floating()
        self._apply_mode()
        self.apply_theme()
        if self.strip is not None:
            self.set_edit_mode(False)
        self._refit()

    def _apply_mode(self) -> None:
        for part in self._taskbar_parts:
            part.setVisible(self.replacing_taskbar)
        self.tray_button.setVisible(self.replacing_taskbar and self.tray_host is not None)
        self.weather_button.setVisible(self.replacing_taskbar and self.weather is not None)

    # ----------------------------------------------------------- the extras
    def set_weather(self, weather: Weather | None) -> None:
        """Show (or hide, with ``None``) the weather at the left of the bar."""
        self.weather = weather
        if weather is not None:
            self.weather_button.glyph = weather.glyph
            self.weather_button.set_lines(weather.degrees, weather.text)
            self.weather_button.setToolTip(f"{weather.place}: {weather.text}, {weather.degrees}" if weather.place else weather.text)
        self._apply_mode()
        self._refit()

    def set_tray_host(self, host) -> None:  # noqa: ANN001
        """Give the bar the notification area icons (``None`` = Windows keeps them)."""
        self.tray_host = host
        if host is None and self._tray_popup is not None:
            self._tray_popup.close()
        self._apply_mode()
        self._refit()

    def tray_changed(self) -> None:
        if self._tray_popup is not None:
            self._tray_popup.refresh_if_open()

    def toggle_tray_popup(self) -> None:
        if self.tray_host is None:
            return
        if self._tray_popup is None:
            self._tray_popup = TrayPopup(self.tray_host, self.theme, self.backdrop)
        if self._tray_popup.isVisible():
            self._tray_popup.close()
            return
        self._tray_popup.host = self.tray_host
        anchor = QRect(self.tray_button.mapToGlobal(QPoint(0, 0)), self.tray_button.size())
        anchor.setTop(self.y())
        self._tray_popup.open_over(anchor, WidgetWindow.area(self))

    def tray_anchor(self) -> tuple[int, int, int, int]:
        """Where the tray button is, in physical pixels (programs ask where their icon is)."""
        corner = self.tray_button.mapToGlobal(QPoint(0, 0))
        ratio = self.devicePixelRatioF()
        return (round(corner.x() * ratio), round(corner.y() * ratio),
                round(self.tray_button.width() * ratio), round(self.tray_button.height() * ratio))  # fmt: skip

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        """Right click on the bar itself (not on an app): Lienzo's own menu."""
        self.menu_requested.emit(event.globalPos())

    # ------------------------------------------------------------------- items
    def _pinned_list(self) -> list[Pinned]:
        for path in self.items:
            if path not in self._pinned:
                self._pinned[path] = describe_pinned(path)
        return [self._pinned[path] for path in self.items]

    def refresh_windows(self) -> None:
        """Ask Windows which programs are open and update the icons if anything changed."""
        windows = self.desktop.list_windows() if self.desktop.available else []
        foreground = self.desktop.foreground_window() if self.desktop.available else 0
        entries = build_entries(self._pinned_list(), windows, self._order)
        if [e.key for e in entries] != [e.key for e in self.entries]:
            self.entries = entries
            self._foreground = foreground
            self._sync_buttons()
        elif entries != self.entries or foreground != self._foreground:
            self.entries = entries
            self._foreground = foreground
            self._update_states()
        band = self.replacing_taskbar and any(w.maximized and not w.minimized for w in windows)
        if band != self.band:
            self.band = band
            self._refit()
            self.update()

    def window_changed(self) -> None:
        """Windows says a window changed: look again very soon (a burst of reports is one look)."""
        if not self._soon.isActive():
            self._soon.start()

    def _rebuild(self) -> None:
        self.entries = []
        self.refresh_windows()
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        """Make the row of icons match ``self.entries``, reusing the buttons that are still valid."""
        wanted = {entry.key for entry in self.entries}
        for key, button in list(self._by_key.items()):
            if key not in wanted:
                del self._by_key[key]
                self._apps.removeWidget(button)
                button.hide()
                button.deleteLater()
        self.buttons = []
        for index, entry in enumerate(self.entries):
            button = self._by_key.get(entry.key)
            if button is None:
                button = AppButton(entry, self.theme, self.metrics)
                button.activated.connect(self.click_entry)
                button.middle_clicked.connect(self.launch_entry)
                button.menu_requested.connect(self.show_entry_menu)
                self._by_key[entry.key] = button
            self._apps.insertWidget(index, button)
            button.show()  # Qt would show it later, but the width is measured right now
            self.buttons.append(button)
        self.hint.setVisible(not self.buttons)
        self._update_states()
        self._refit()

    def _update_states(self) -> None:
        for entry in self.entries:
            active = any(w.hwnd == self._foreground for w in entry.windows)
            self._by_key[entry.key].set_entry(entry, active)

    def _set_gaps(self, lead: int, middle: int) -> None:
        self._lead_gap.changeSize(lead, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
        self._mid_gap.changeSize(middle, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
        self._row.invalidate()
        self._row.activate()

    def _refit(self) -> None:
        """Resize to the content. As a taskbar it is centred in the strip; floating, it keeps its centre."""
        padding = self.metrics.padding
        self._row.setContentsMargins(padding, 0, padding, 0)
        self._set_gaps(0, 0)
        width = max(self._row.sizeHint().width(), SIZES[DOCK][0] if not self.buttons and not self.replacing_taskbar else 0)
        height = self.metrics.height
        strip = self.strip
        if strip is not None and self.band:  # the whole strip: apps in the middle, system corner at the right edge
            corner = sum(part.width() for part in self._corner if not part.isHidden())
            weather = self.weather_button.width() if not self.weather_button.isHidden() else 0
            centre = width - 2 * padding - corner - weather
            lead = (strip.width() - centre) // 2 - padding - weather
            middle = strip.width() - 2 * padding - weather - lead - centre - corner
            if lead < 0 or middle < 0:  # too many icons for that: everything together, centred
                lead, middle = max(0, (strip.width() - width) // 2), 0
            self._set_gaps(lead, middle)
            self.setFixedSize(strip.size())
            self.move(strip.topLeft())
            return
        if strip is not None:
            self.setFixedSize(width, height)
            self.move(strip.x() + (strip.width() - width) // 2, strip.y() + (strip.height() - height) // 2)
            return
        if self._floating_centre is not None:  # coming back from being the taskbar
            centre, y, self._floating_centre = self._floating_centre, self.cfg.y, None
        else:
            centre, y = self.x() + self.width() // 2, self.y()
        self.setFixedSize(width, height)
        x = centre - width // 2
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)
            self.cfg.x = x

    def entry(self, key: str) -> Entry | None:
        return next((e for e in self.entries if e.key == key), None)

    def add_item(self, path: str) -> bool:
        path = str(Path(path))
        if path in self.items or len(self.items) >= MAX_ITEMS:
            return False
        self.items.append(path)
        self._rebuild()
        self.moved.emit()  # "something to save"
        return True

    def remove_item(self, path: str) -> None:
        if path in self.items:
            self.items.remove(path)
            self._pinned.pop(path, None)
            self._rebuild()
            self.moved.emit()

    # ----------------------------------------------------------------- actions
    def open_item(self, path: str) -> None:
        try:
            launch(path)
        except OSError as exc:
            self.message.emit(f"No se ha podido abrir {display_name(path)}: {exc.strerror or exc}")

    def launch_entry(self, key: str) -> None:
        entry = self.entry(key)
        if entry is not None and entry.path:
            self.open_item(entry.path)

    def click_entry(self, key: str) -> None:
        entry = self.entry(key)
        if entry is None:
            return
        action, hwnd = click_action(entry, self._foreground)
        if action == LAUNCH:
            self.launch_entry(key)
        elif action == ACTIVATE:
            self.desktop.activate(hwnd)
        elif action == MINIMIZE:
            self.desktop.minimize(hwnd)
        QTimer.singleShot(160, self.refresh_windows)  # do not wait for the next poll to move the mark

    def entry_menu(self, key: str) -> QMenu | None:
        entry = self.entry(key)
        if entry is None:
            return None
        menu = QMenu(self)
        round_corners(menu)
        for window in entry.windows:
            title = window.title if len(window.title) <= 48 else window.title[:47] + "…"
            menu.addAction(title, lambda hwnd=window.hwnd: self.desktop.activate(hwnd))
        if entry.windows:
            menu.addSeparator()
        if entry.path:
            menu.addAction("Abrir otra ventana" if entry.windows else f"Abrir {entry.name}", lambda: self.launch_entry(key))
        if entry.pinned:
            menu.addAction("Quitar del dock", lambda: self.remove_item(entry.path))
        elif entry.path:
            menu.addAction("Anclar al dock", lambda: self.add_item(entry.path))
        if entry.windows:
            label = "Cerrar ventana" if len(entry.windows) == 1 else f"Cerrar las {len(entry.windows)} ventanas"
            menu.addAction(label, lambda: [self.desktop.close_window(w.hwnd) for w in entry.windows])
        return menu

    def show_entry_menu(self, key: str, position: QPoint) -> None:
        menu = self.entry_menu(key)
        if menu is None:
            return
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(position)
        # The bar never takes the focus, and Windows only lets the program in use notice clicks
        # outside a menu: without this the menu would stay open until an option is chosen.
        menu.activateWindow()

    def _desktop_clicked(self) -> None:
        if self.desktop_handler is not None:
            self.desktop_handler()
        else:
            self.toggle_desktop_popup()

    def toggle_desktop_popup(self) -> None:
        if self._popup is None:
            self._popup = DesktopPopup(self.theme, self.backdrop)
            self._popup.message.connect(self.message)
            self._popup.portal_requested.connect(self.portal_requested)
        if self._popup.isVisible():
            self._popup.close()
            return
        button = self.desktop_button
        anchor = QRect(button.mapToGlobal(QPoint(0, 0)), button.size())
        anchor.setTop(self.y())  # above the whole bar, not just the button
        self._popup.open_over(anchor, WidgetWindow.area(self))

    # ------------------------------------------------------------ drag and drop
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        added = [self.add_item(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if any(added):
            event.acceptProposedAction()
        elif len(self.items) >= MAX_ITEMS:
            self.message.emit(f"El dock admite {MAX_ITEMS} elementos como máximo.")
