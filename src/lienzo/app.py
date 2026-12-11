"""Lienzo: lives in the system tray and keeps the widgets on the desktop."""

from __future__ import annotations

import logging
import os
import sys
from importlib import resources
from logging.handlers import RotatingFileHandler
from typing import Callable

from PySide6.QtCore import QObject, QRect, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QColorDialog, QMenu, QSystemTrayIcon

from . import __version__
from .core import autostart, guardian
from .core.config import (
    BACKDROP_BLUR,
    BACKDROP_TINT,
    COLORS_FROM_WALLPAPER,
    COLORS_MANUAL,
    Config,
    WidgetConfig,
    config_dir,
    load_config,
    save_config,
)
from .core.desktop import make_desktop
from .core.geometry import Rect, keep_inside
from .core.layouts import CLOCK, DOCK, KINDS, NAMES, NOTES, PORTAL, SYSTEM, default_layout, ensure_all_kinds, portal_spot
from .core.palette import extract_palette
from .core.paths import special_folder
from .core.shortcuts import launch
from .core.style import BARE, GLASS, STYLES, Theme, get_style, resolve
from .core.tray_win32 import make_tray_host
from .core.windows import coverage, visible_window_rects
from .ui import fonts
from .ui.backdrop import Backdrop, blur, grab_screen, sample
from .ui.desktop_layer import DesktopLayer
from .ui.weather_service import WeatherService
from .ui.menu import round_corners, stylesheet
from .ui.panel import WidgetWindow
from .ui.widgets.clock import ClockWidget
from .ui.widgets.dock import DockWidget
from .ui.widgets.notes import NotesWidget
from .ui.widgets.portal import PortalWidget
from .ui.widgets.system import SystemWidget

log = logging.getLogger("lienzo")

INSTANCE_KEY = "lienzo-single-instance"
FACTORIES: dict[str, type[WidgetWindow]] = {
    CLOCK: ClockWidget, SYSTEM: SystemWidget, NOTES: NotesWidget, DOCK: DockWidget, PORTAL: PortalWidget,
}  # fmt: skip

CLEAN_LIMIT = 0.03  # up to 3 % of the desktop hidden by windows still counts as "clean"
FORCED_LIMIT = 0.50  # when the user asks for a capture we are less strict
MIN_VISIBLE = 0.25  # need to see at least a quarter of the background to trust its colours
HIDE_MS = 250  # time for the widgets to disappear before the screenshot
RETRY_MS = 20_000
LOGIN_DELAY_MS = 10_000  # at login, give the wallpaper time to load


class Lienzo(QObject):
    def __init__(
        self,
        app: QApplication,
        config: Config | None = None,
        *,
        save: Callable[[Config], None] = save_config,
        area: Rect | None = None,
        screen_rect: QRect | None = None,
        grab: Callable[[], QImage | None] = grab_screen,
        window_rects: Callable[[], list[Rect]] = visible_window_rects,
        desktop=None,  # noqa: ANN001  (Win32Desktop, NoDesktop or a fake in tests)
        tray_host_factory=None,  # noqa: ANN001  (builds the notification area host; tests pass a fake)
        weather_fetch=None,  # noqa: ANN001  (downloads JSON for the weather; None = the real one)
        weather_threaded: bool = True,
        tray: bool = True,
        start_delay_ms: int = 0,
    ) -> None:
        super().__init__()
        self.app = app
        self.config = config if config is not None else load_config()
        self._save = save
        self._area = area
        self._screen_rect = screen_rect
        self._grab = grab
        self._other_windows = window_rects
        self.layer = DesktopLayer(desktop if desktop is not None else make_desktop(), self)
        self.layer.raised_changed.connect(self._on_desktop_raised)
        self.layer.peek_changed.connect(lambda _peeking: self._place_bar())
        self._tray_host_factory = tray_host_factory
        self._guarded = False
        self._warned_no_strip = False
        self.wallpaper_palette = None  # what the last look at the desktop gave, whatever the colour mode
        self.tray_host = None  # Lienzo's own notification area, while it replaces the Windows taskbar
        self._tray_timer = QTimer(self, interval=250, timeout=self._tend_tray)
        self._tray_ticks = 0
        self.weather = WeatherService(weather_fetch, threaded=weather_threaded)
        self.weather.updated.connect(lambda _weather: (self._place_bar(), self._sync_panel()))
        self.panel = None  # the control panel, created the first time it is opened
        self.widgets: dict[str, WidgetWindow] = {}
        self.backdrop: Backdrop | None = None
        self.edit_mode = False
        self.started = False
        self._grab_works = True
        self._wants_clean_capture = False
        self._recapturing = False
        self._edit_hint_shown = False
        self._save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.save_now)
        self._retry_timer = QTimer(self, interval=RETRY_MS, timeout=self._retry_capture)

        fonts.load_bundled()
        self.first_run = not self.config.widgets
        if self.first_run:
            self.config.widgets = default_layout(self.area())
        else:
            self.config.widgets = ensure_all_kinds(self.config.widgets, self.area())
        self.theme = self._resolve_theme()

        icon = QIcon(str(resources.files("lienzo.data") / "icon.png"))
        app.setWindowIcon(icon)
        self.menu = self._build_menu()
        self.tray: QSystemTrayIcon | None = None
        if tray:
            self.tray = QSystemTrayIcon(icon)
            self.tray.setToolTip("Lienzo")
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self._on_tray)
            self.tray.show()
        app.aboutToQuit.connect(self.shutdown)
        screen = app.primaryScreen()
        if screen is not None:  # resolution or taskbar size changed: the strip for the bar moves
            screen.availableGeometryChanged.connect(lambda _rect: self._place_bar())
            screen.geometryChanged.connect(lambda _rect: self._place_bar())

        if start_delay_ms > 0:
            QTimer.singleShot(start_delay_ms, self.start)
        else:
            self.start()

    # ------------------------------------------------------------------ start
    def start(self) -> None:
        """Look at the desktop, then put the widgets on it."""
        if self.started:
            return
        self.started = True
        self.layer.start()
        self._start_guardian()
        self.layer.set_replace_taskbar(self.config.replace_taskbar)
        self._update_tray_host()
        if self.config.weather:
            self.weather.start(self.config.weather_city)
        # before the screenshot, so the blur behind the glass has no icons in it
        self.layer.set_hide_icons(self.config.hide_icons, wait=True)
        self._capture()
        self._apply_theme()
        for cfg in self.config.widgets:
            if cfg.visible:
                self._create(cfg)
        self._retry_timer.start()
        self.save()
        if self.first_run:
            self.notify("Tus widgets ya están en el escritorio. Haz clic en este icono para abrir el panel de control.")

    def area(self) -> Rect:
        if self._area is not None:
            return self._area
        rect = self.app.primaryScreen().availableGeometry()
        return rect.x(), rect.y(), rect.width(), rect.height()

    def screen_rect(self) -> QRect:
        return self._screen_rect if self._screen_rect is not None else self.app.primaryScreen().geometry()

    # ---------------------------------------------------------------- desktop
    def _window_rects(self) -> list[Rect]:
        """Windows covering the desktop. None while Windows is showing the desktop: it is on top of them."""
        return [] if self.layer.raised else self._other_windows()

    def _on_desktop_raised(self, raised: bool) -> None:
        if raised and self._wants_clean_capture:
            QTimer.singleShot(600, self._retry_capture)  # the desktop is free: good moment to look at it

    def set_hide_icons(self, enabled: bool) -> None:
        self.config.hide_icons = enabled
        self.layer.set_hide_icons(enabled, wait=True)
        self._sync_menu()
        self.save()
        self.recapture()  # the picture behind the glass must match what is on the desktop now

    def _start_guardian(self) -> None:
        """If Lienzo is going to hide parts of Windows, make sure they come back even after a crash."""
        wanted = self.layer.api.available and (self.config.replace_taskbar or self.config.hide_icons)
        if wanted and not self._guarded:
            self._guarded = True
            if not guardian.start(os.getpid()):
                log.warning("No se ha podido iniciar el guardián: si Lienzo se cierra de golpe, usa «python -m lienzo --restaurar»")

    def taskbar_strip(self) -> QRect | None:
        """The band at the bottom of the screen that the Windows taskbar keeps reserved, if we are replacing it."""
        if not self.layer.taskbar_hidden:
            return None
        screen = self.screen_rect()
        ax, ay, aw, ah = self.area()
        top = ay + ah
        height = screen.y() + screen.height() - top
        if height <= 0 or ax != screen.x() or aw != screen.width():
            return None  # taskbar on a side or on top, or set to hide by itself: nothing reserved below
        return QRect(screen.x(), top, screen.width(), height)

    def _place_bar(self) -> None:
        """Put the bar where it belongs for the current mode, and out of the way while the Windows one is back."""
        dock = self.widgets.get(DOCK)
        if dock is None:
            return
        strip = self.taskbar_strip()
        if strip is None and self.layer.taskbar_hidden and not self._warned_no_strip:
            self._warned_no_strip = True
            log.warning("La barra de Windows no reserva espacio abajo (¿ocultar automáticamente o en un lateral?): el dock queda flotante")
        dock.set_strip(strip)
        dock.set_tray_host(self.tray_host if strip is not None else None)
        dock.set_weather(self.weather.weather if self.config.weather else None)
        dock.set_edit_mode(self.edit_mode)  # only takes effect while it floats
        cfg = self.config.widget(DOCK)
        dock.setVisible(bool(cfg and cfg.visible) and not self.layer.peeking)

    # ------------------------------------------------------------------ tray
    def _update_tray_host(self) -> None:
        """Lienzo hosts the tray icons while it replaces the Windows taskbar (and the user wants them)."""
        wanted = self.config.tray_icons and self.layer.taskbar_hidden and self.started
        if wanted and self.tray_host is None:
            factory = self._tray_host_factory or make_tray_host
            host = factory()
            if host is not None and host.start():
                host.on_change = lambda: QTimer.singleShot(0, self._tray_changed)  # never repaint inside a Windows message
                self.tray_host = host
                self._tray_timer.start()
        elif not wanted and self.tray_host is not None:
            self._tray_timer.stop()
            self.tray_host.stop()  # the icons go back to the Windows taskbar
            self.tray_host = None
        self._place_bar()

    def _tray_changed(self) -> None:
        dock = self.widgets.get(DOCK)
        if dock is not None and isinstance(dock, DockWidget):
            dock.tray_changed()

    def _tend_tray(self) -> None:
        if self.tray_host is None:
            return
        self.tray_host.keep_on_top()
        self._tray_ticks += 1
        if self._tray_ticks % 8 == 0:  # every two seconds is enough for the slower chores
            self.tray_host.tidy()
        if self._tray_ticks == 40:
            log.info("Bandeja: %d iconos recibidos a los 10 s", len(self.tray_host.icons()))
        dock = self.widgets.get(DOCK)
        if dock is not None and dock.isVisible():
            self.tray_host.anchor = dock.tray_anchor()

    def set_tray_icons(self, enabled: bool) -> None:
        self.config.tray_icons = enabled
        self._update_tray_host()
        self._sync_menu()
        self.save()

    # ---------------------------------------------------------------- weather
    def set_weather_enabled(self, enabled: bool) -> None:
        self.config.weather = enabled
        if enabled:
            self.weather.start(self.config.weather_city)
        else:
            self.weather.stop()
        self._place_bar()
        self._sync_menu()
        self.save()

    def set_weather_city(self, city: str) -> None:
        city = city.strip()[:80]
        if city == self.config.weather_city:
            return
        self.config.weather_city = city
        if self.config.weather:
            self.weather.set_city(city)
        self.save()

    def set_replace_taskbar(self, enabled: bool) -> None:
        self.config.replace_taskbar = enabled
        self._start_guardian()
        self.layer.set_replace_taskbar(enabled)
        self._update_tray_host()
        self._sync_menu()
        self.save()
        QTimer.singleShot(400, self.recapture)  # what is behind the bar has changed

    def open_desktop_folder(self) -> None:
        try:
            launch(str(special_folder("desktop")))
        except OSError as exc:
            self.notify(f"No se ha podido abrir la carpeta Escritorio: {exc.strerror or exc}")

    # ------------------------------------------------------- colours and glass
    def _resolve_theme(self) -> Theme:
        style = get_style(self.config.style)
        blurred = self.config.backdrop == BACKDROP_BLUR and self.backdrop is not None and style.surface == GLASS
        return resolve(style, self.config.palette, blurred=blurred, opacity=self.config.opacity, radius=self.config.radius)

    def _apply_theme(self) -> None:
        self.theme = self._resolve_theme()
        sheet = stylesheet(self.theme)
        if sheet != self.app.styleSheet():  # re-polishing every widget is slow: only when it changes
            self.app.setStyleSheet(sheet)
        for widget in self.widgets.values():
            widget.set_theme(self._theme_for(widget), self.backdrop)
        self._sync_panel()

    def _theme_for(self, widget: WidgetWindow) -> Theme:
        """The theme of one widget: its tile in tiled styles, its own veil in styles without panel."""
        theme = self.theme.for_kind(widget.kind)
        if theme.style.surface == BARE and self.backdrop is not None:
            behind = self.backdrop.extreme(widget.geometry(), brightest=not theme.style.light)
            if behind is not None:
                theme = theme.over(behind)
        return theme

    def _capture(self, force: bool = False) -> bool:
        """Screenshot the desktop for the blur and the colours. True if it was usable."""
        image = self._grab() if self._grab_works else None
        if image is None or image.isNull():
            if self._grab_works:
                log.warning("No se puede capturar la pantalla: cristal liso y colores guardados")
            self._grab_works = False  # nothing to retry: this system cannot take screenshots
            self._wants_clean_capture = False
            return False
        samples, hidden = sample(image, self._window_rects())
        clean = hidden <= (FORCED_LIMIT if force else CLEAN_LIMIT)
        if samples and 1 - hidden >= MIN_VISIBLE:
            self.wallpaper_palette = extract_palette(samples)  # kept even with a manual accent: the panel offers it
            if self.config.colors_mode == COLORS_FROM_WALLPAPER:
                self.config.palette = self.wallpaper_palette
        if clean:
            self.backdrop = Backdrop(blur(image), self.screen_rect())
        self._wants_clean_capture = not clean
        log.info(
            "Captura %dx%d: %.0f %% tapado por ventanas, %s; paleta %s",
            image.width(), image.height(), hidden * 100, "usable" if clean else "esperando escritorio libre",
            self.config.palette.to_dict(),
        )  # fmt: skip
        return clean

    def recapture(self, force: bool = False, wait_ms: int = HIDE_MS) -> None:
        """Hide the widgets for a moment and look at the desktop again."""
        if self._recapturing or not self.started:
            return
        self._recapturing = True
        hidden = [w for w in self.widgets.values() if w.isVisible()]
        for widget in hidden:
            widget.hide()
        if wait_ms > 0:
            QTimer.singleShot(wait_ms, lambda: self._finish_recapture(hidden, force))
        else:
            self._finish_recapture(hidden, force)

    def _finish_recapture(self, hidden: list[WidgetWindow], force: bool) -> None:
        usable = self._capture(force)
        self._apply_theme()
        for widget in hidden:
            if widget in self.widgets.values():
                widget.show()
        self._recapturing = False
        self.save()
        if force and not usable and self._grab_works:
            self.notify("Hay ventanas tapando el escritorio. Minimízalas y tomaré los colores yo solo en unos segundos.")

    def _retry_capture(self) -> None:
        """Runs every few seconds: if we still lack a clean view of the desktop, check whether it is free now."""
        if not self._wants_clean_capture or not self._grab_works or self._recapturing or self.edit_mode:
            return
        rect = self.screen_rect()
        ratio = self.app.primaryScreen().devicePixelRatio()
        physical = (0, 0, round(rect.width() * ratio), round(rect.height() * ratio))
        if coverage(self._window_rects(), physical) <= CLEAN_LIMIT:
            self.recapture()

    def use_wallpaper_colors(self, enabled: bool = True) -> None:
        self.config.colors_mode = COLORS_FROM_WALLPAPER if enabled else COLORS_MANUAL
        if enabled and self.wallpaper_palette is not None:  # what we already know, right away
            self.config.palette = self.wallpaper_palette
            self._apply_theme()
        self._sync_menu()
        if enabled:
            self.recapture(force=True)  # and a fresh look, in case the wallpaper changed
        else:
            self.save()

    def set_opacity(self, opacity: float | None) -> None:
        """Glass opacity from the control panel (``None`` = the style's own)."""
        self.config.opacity = None if opacity is None else round(float(opacity), 2)
        self._apply_theme()
        self.save()

    def set_radius(self, radius: int | None) -> None:
        """Corner rounding from the control panel (``None`` = the style's own)."""
        self.config.radius = None if radius is None else int(radius)
        self._apply_theme()
        self.save()

    def set_accent(self, color: tuple[int, int, int]) -> None:
        self.config.palette = self.config.palette.with_accent(color)
        self.config.colors_mode = COLORS_MANUAL
        self._sync_menu()
        self._apply_theme()
        self.save()

    def choose_accent(self) -> None:
        chosen = QColorDialog.getColor(QColor(*self.config.palette.accent), None, "Color de acento")
        if chosen.isValid():
            self.set_accent((chosen.red(), chosen.green(), chosen.blue()))

    def set_style(self, style_id: str) -> None:
        self.config.style = style_id if style_id in STYLES else self.config.style
        self._sync_menu()
        self._apply_theme()
        self.save()

    def set_backdrop(self, mode: str) -> None:
        self.config.backdrop = mode if mode in (BACKDROP_BLUR, BACKDROP_TINT) else BACKDROP_BLUR
        self._sync_menu()
        self._apply_theme()
        self.save()

    # ---------------------------------------------------------------- widgets
    def _create(self, cfg: WidgetConfig) -> WidgetWindow | None:
        factory = FACTORIES.get(cfg.kind)
        if factory is None or cfg.id in self.widgets:
            return None
        widget = factory(cfg, self.theme.for_kind(cfg.kind), self.backdrop, self._area)
        widget.moved.connect(self.save)
        widget.moved.connect(lambda w=widget: w.set_theme(self._theme_for(w), self.backdrop))  # what is behind it changed
        widget.hide_requested.connect(lambda w: self.set_widget_visible(w.cfg.id, False))
        widget.message.connect(self.notify)
        widget.set_edit_mode(self.edit_mode)
        self._bring_on_screen(widget)
        self.widgets[cfg.id] = widget
        widget.show()
        self.layer.attach(widget)
        if isinstance(widget, DockWidget):
            widget.set_desktop(self.layer.api)
            widget.menu_requested.connect(self._show_menu_at)
            widget.portal_requested.connect(self.add_portal)
            self._place_bar()
        if isinstance(widget, PortalWidget):
            widget.remove_requested.connect(lambda w: self.remove_portal(w.cfg.id))
        widget.set_theme(self._theme_for(widget), self.backdrop)  # now that it is in its place
        return widget

    def _bring_on_screen(self, widget: WidgetWindow) -> None:
        """A widget saved on a monitor that is no longer there comes back to the main screen."""
        centre = widget.geometry().center()
        if self._area is not None:
            ax, ay, aw, ah = self._area
            visible = ax <= centre.x() < ax + aw and ay <= centre.y() < ay + ah
        else:
            visible = any(screen.geometry().contains(centre) for screen in self.app.screens())
        if not visible:
            x, y = keep_inside(widget.x(), widget.y(), widget.width(), widget.height(), self.area())
            widget.move(x, y)
            widget.cfg.x, widget.cfg.y = x, y

    # ---------------------------------------------------------------- portals
    def portals(self) -> list[WidgetConfig]:
        return [w for w in self.config.widgets if w.kind == PORTAL]

    def add_portal(self, folder: str) -> PortalWidget | None:
        """Put a new portal of ``folder`` on the desktop, down the left side."""
        if not folder:
            return None
        taken = {w.id for w in self.config.widgets}
        number = 1
        while f"portal-{number}" in taken:
            number += 1
        x, y = portal_spot(len(self.portals()), self.area())
        cfg = WidgetConfig(id=f"portal-{number}", kind=PORTAL, x=x, y=y, options={"folder": str(folder)})
        self.config.widgets.append(cfg)
        widget = self._create(cfg)
        self._sync_menu()
        self.save()
        return widget  # type: ignore[return-value]

    def choose_new_portal(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        chosen = QFileDialog.getExistingDirectory(None, "Carpeta del nuevo portal", str(special_folder("desktop")))
        if chosen:
            self.add_portal(chosen)

    def remove_portal(self, widget_id: str) -> None:
        cfg = self.config.widget(widget_id)
        if cfg is None or cfg.kind != PORTAL:
            return
        self.config.widgets.remove(cfg)
        widget = self.widgets.pop(widget_id, None)
        if widget is not None:
            self.layer.detach(widget)
            widget.close()
            widget.deleteLater()
        self._sync_menu()
        self.save()

    def set_widget_visible(self, widget_id: str, visible: bool) -> None:
        cfg = self.config.widget(widget_id)
        if cfg is None:
            return
        if cfg.kind == PORTAL and not visible:  # the × of a portal removes it
            self.remove_portal(widget_id)
            return
        cfg.visible = visible
        widget = self.widgets.get(widget_id)
        if visible and widget is None:
            self._create(cfg)
        elif not visible and widget is not None:
            if isinstance(widget, NotesWidget):
                widget.flush()
            del self.widgets[widget_id]
            self.layer.detach(widget)
            widget.close()
            widget.deleteLater()
        self._sync_menu()
        self.save()

    def set_edit_mode(self, enabled: bool) -> None:
        self.edit_mode = enabled
        for widget in self.widgets.values():
            widget.set_edit_mode(enabled)
        self._sync_menu()
        if enabled and not self._edit_hint_shown:
            self._edit_hint_shown = True
            self.notify("Arrastra los widgets para colocarlos y pulsa × para quitar uno. Desactiva el modo edición para fijarlos.")

    def reset_layout(self) -> None:
        ax, _, aw, _ = self.area()
        for default in default_layout(self.area()):
            cfg = self.config.widget(default.id)
            if cfg is None:
                continue
            cfg.x, cfg.y = default.x, default.y
            widget = self.widgets.get(cfg.id)
            if widget is not None:
                if cfg.kind == DOCK:  # its width depends on its icons
                    cfg.x = ax + (aw - widget.width()) // 2
                    if widget.replacing_taskbar:
                        continue  # as a taskbar it stays in the taskbar's place
                widget.move(cfg.x, cfg.y)
                widget.update()
                widget.set_theme(self._theme_for(widget), self.backdrop)
        self.save()

    # ------------------------------------------------------------------- tray
    def _build_menu(self) -> QMenu:
        menu = QMenu()
        round_corners(menu)
        menu.addAction("Panel de control…", self.open_panel)
        menu.addSeparator()
        self._edit_action = QAction("Modo edición (mover widgets)", menu, checkable=True)
        self._edit_action.triggered.connect(self.set_edit_mode)
        menu.addAction(self._edit_action)

        widgets = menu.addMenu("Widgets")
        round_corners(widgets)
        self._widget_actions: dict[str, QAction] = {}
        for kind in KINDS:
            action = QAction(NAMES[kind], widgets, checkable=True)
            action.triggered.connect(lambda checked, k=kind: self.set_widget_visible(k, checked))
            widgets.addAction(action)
            self._widget_actions[kind] = action
        widgets.addSeparator()
        widgets.addAction("Nuevo portal de carpeta…", self.choose_new_portal)
        widgets.addAction("Recolocar todo", self.reset_layout)

        styles = menu.addMenu("Estilo")
        round_corners(styles)
        style_group = QActionGroup(styles)
        self._style_actions: dict[str, QAction] = {}
        for style in STYLES.values():
            action = QAction(style.name, styles, checkable=True)
            action.triggered.connect(lambda _=False, s=style.id: self.set_style(s))
            style_group.addAction(action)
            styles.addAction(action)
            self._style_actions[style.id] = action

        colors = menu.addMenu("Colores")
        round_corners(colors)
        self._wallpaper_action = QAction("Seguir los colores del fondo", colors, checkable=True)
        self._wallpaper_action.triggered.connect(self.use_wallpaper_colors)
        colors.addAction(self._wallpaper_action)
        colors.addAction("Tomar del fondo ahora", lambda: self.recapture(force=True))
        colors.addAction("Elegir color de acento…", self.choose_accent)

        glass = menu.addMenu("Cristal")
        round_corners(glass)
        group = QActionGroup(glass)
        self._backdrop_actions: dict[str, QAction] = {}
        for mode, label in ((BACKDROP_BLUR, "Desenfocado"), (BACKDROP_TINT, "Liso (sin desenfoque)")):
            action = QAction(label, glass, checkable=True)
            action.triggered.connect(lambda _=False, m=mode: self.set_backdrop(m))
            group.addAction(action)
            glass.addAction(action)
            self._backdrop_actions[mode] = action

        menu.addSeparator()
        self._taskbar_action = QAction("Sustituir la barra de Windows", menu, checkable=True)
        self._taskbar_action.triggered.connect(self.set_replace_taskbar)
        menu.addAction(self._taskbar_action)
        self._icons_action = QAction("Ocultar los iconos de Windows", menu, checkable=True)
        self._icons_action.triggered.connect(self.set_hide_icons)
        menu.addAction(self._icons_action)
        desktop_folder = menu.addAction("Abrir la carpeta Escritorio", self.open_desktop_folder)
        for action in (self._taskbar_action, self._icons_action, desktop_folder):
            action.setVisible(self.layer.api.available)
        if sys.platform == "win32":
            self._autostart_action = QAction("Iniciar con Windows", menu, checkable=True, checked=autostart.is_enabled())
            self._autostart_action.triggered.connect(self.set_autostart)
            menu.addAction(self._autostart_action)
        menu.addAction(f"Lienzo {__version__}").setEnabled(False)
        menu.addAction("Salir", self.app.quit)
        self._sync_menu()
        return menu

    def _sync_menu(self) -> None:
        """Make the ticks in the menu match the real state."""
        self._edit_action.setChecked(self.edit_mode)
        for kind, action in self._widget_actions.items():
            cfg = self.config.widget(kind)
            action.setChecked(bool(cfg and cfg.visible))
        self._wallpaper_action.setChecked(self.config.colors_mode == COLORS_FROM_WALLPAPER)
        for style_id, action in self._style_actions.items():
            action.setChecked(self.config.style == style_id)
        self._icons_action.setChecked(self.config.hide_icons)
        self._taskbar_action.setChecked(self.config.replace_taskbar)
        for mode, action in self._backdrop_actions.items():
            action.setChecked(self.config.backdrop == mode)
        self._sync_panel()

    def _sync_panel(self) -> None:
        if getattr(self, "panel", None) is not None and self.panel.isVisible():
            self.panel.sync()

    def open_panel(self, page: str | None = None) -> None:
        """Show the control panel (and bring it to the front if it was already open)."""
        if self.panel is None:
            from .ui.control_panel import ControlPanel

            self.panel = ControlPanel(self)
        if page:
            self.panel.show_page(page)
        self.panel.show()
        self.panel.sync()
        self.panel.raise_()
        self.panel.activateWindow()

    def open_config_folder(self) -> None:
        folder = config_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            launch(str(folder))
        except OSError as exc:
            self.notify(f"No se ha podido abrir la carpeta: {exc.strerror or exc}")

    def _on_tray(self, reason) -> None:  # noqa: ANN001
        if reason == QSystemTrayIcon.Trigger:  # left click: the panel; right click: the menu
            self.open_panel()

    def notify(self, text: str) -> None:
        if self.tray is not None and self.tray.supportsMessages():
            self.tray.showMessage("Lienzo", text, QSystemTrayIcon.Information, 5000)

    def set_autostart(self, enabled: bool) -> None:
        try:
            autostart.set_enabled(enabled)
        except OSError as exc:
            self.notify(f"No se ha podido cambiar el inicio automático: {exc}")
        if hasattr(self, "_autostart_action"):
            self._autostart_action.setChecked(autostart.is_enabled())
        self._sync_panel()

    # ------------------------------------------------------------------- save
    def save(self) -> None:
        self._save_timer.start()  # several changes in a row become one write

    def save_now(self) -> None:
        self._save_timer.stop()
        try:
            self._save(self.config)
        except OSError as exc:
            self.notify(f"No se ha podido guardar la configuración: {exc}")

    def _show_menu_at(self, position) -> None:  # noqa: ANN001
        self.menu.popup(position)
        self.menu.activateWindow()  # the bar never takes the focus: without this the menu would not close

    def shutdown(self) -> None:
        self.weather.stop()
        self._tray_timer.stop()
        if self.tray_host is not None:
            self.tray_host.stop()  # tray icons back to Windows
            self.tray_host = None
        self.layer.stop()  # gives the Windows taskbar and icons back
        for widget in self.widgets.values():
            if isinstance(widget, NotesWidget):
                widget.flush()
        if self.started:
            self.save_now()


def _already_running() -> bool:
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_KEY)
    running = socket.waitForConnected(300)
    socket.close()
    return running


def setup_logging() -> None:
    """Errors go to ``lienzo.log`` next to the config: with pythonw there is no console to see them."""
    handlers: list[logging.Handler] = []
    try:
        folder = config_dir()
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(folder / "lienzo.log", maxBytes=200_000, backupCount=1, encoding="utf-8"))
    except OSError:
        pass  # no log is better than no app
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(message)s", force=True)

    def report(kind, value, traceback) -> None:  # noqa: ANN001
        log.error("Error no controlado", exc_info=(kind, value, traceback))
        sys.__excepthook__(kind, value, traceback)

    sys.excepthook = report


def main() -> int:
    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName("Lienzo")
    app.setQuitOnLastWindowClosed(False)  # it lives in the tray
    if _already_running():
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(INSTANCE_KEY)
    server.listen(INSTANCE_KEY)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("No hay bandeja del sistema: no se podrá abrir el menú")
    at_login = autostart.STARTUP_FLAG in sys.argv[1:]
    screen = app.primaryScreen()
    log.info(
        "Lienzo %s en %s; pantalla %dx%d a escala %.2f; inicio con Windows: %s",
        __version__, sys.platform, screen.geometry().width(), screen.geometry().height(), screen.devicePixelRatio(), at_login,
    )  # fmt: skip
    lienzo = Lienzo(app, start_delay_ms=LOGIN_DELAY_MS if at_login else 0)  # noqa: F841  (kept alive for the event loop)
    return app.exec()
