"""Lienzo: lives in the system tray and keeps the widgets on the desktop."""

from __future__ import annotations

import json
from datetime import datetime
import logging
from contextlib import contextmanager
import os
import sys
from importlib import resources
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QPoint, QRect, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QColorDialog, QMenu, QSystemTrayIcon

from . import __version__
from .core import autostart, guardian, trash
from .core.config import real_config_dir
from .core.style import ICON_MODES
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
from .core.layouts import (
    CATALOG,
    CLOCK,
    DESKTOP,
    DOCK,
    FORECAST,
    KINDS,
    NAMES,
    NOTES,
    PORTAL,
    SIZES,
    SYSTEM,
    default_layout,
    ensure_all_kinds,
    free_spot,
    portal_spot,
)
from .core.templates import BUILTIN as BUILTIN_TEMPLATES
from .core.templates import USER_PREFIX as TEMPLATE_PREFIX
from .core.templates import Template, arrange
from .core.templates import from_dict as template_from_dict
from .core.templates import to_dict as template_to_dict
from .core.navigation import (
    CORNERS,
    NAV_STYLES,
    NO_CORNER,
    NavEntry,
    NavSection,
    corner_hit,
)
from .core.palette import extract_palette
from .core.paths import special_folder
from .core.peek import valid_gesture
from .core.peek_win32 import make_mouse_watcher
from .core.shortcuts import display_name, launch
from .core.style import (
    BARE,
    CUSTOM_PREFIX,
    DEFAULT_STYLE,
    FILE_FORMAT,
    GLASS,
    STYLES,
    Style,
    Theme,
    derive_style,
    edit_style,
    get_style,
    resolve,
    style_from_dict,
    style_to_dict,
)
from .core.tray_win32 import make_tray_host
from .core.windows import coverage, visible_window_rects
from .ui import fonts
from .ui.backdrop import Backdrop, blur, grab_screen, sample
from .ui.desktop_layer import DesktopLayer
from .ui.folder_view import FolderView, peek_requests
from .ui.hotkeys import hotkey_name, make_hotkeys
from .ui.menu import round_corners, stylesheet
from .ui.navigators import NAVIGATORS, Navigator
from .ui.panel import WidgetWindow
from .ui.peek import PeekPopup, PeekService
from .ui.quick_search import QuickSearch
from .ui.weather_service import WeatherService
from .ui.widgets.catalog import CATALOG_FACTORIES, ForecastWidget
from .ui.widgets.clock import ClockWidget
from .ui.widgets.desktop_window import DesktopWindow
from .ui.widgets.dock import DockWidget
from .ui.widgets.more import MORE_FACTORIES
from .ui.widgets.notes import NotesWidget
from .ui.widgets.portal import PortalWidget
from .ui.widgets.system import SystemWidget

log = logging.getLogger("lienzo")

INSTANCE_KEY = "lienzo-single-instance"
FACTORIES: dict[str, type[WidgetWindow]] = {
    CLOCK: ClockWidget, SYSTEM: SystemWidget, NOTES: NotesWidget, DOCK: DockWidget, PORTAL: PortalWidget,
    DESKTOP: DesktopWindow,
    **CATALOG_FACTORIES,
    **MORE_FACTORIES,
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
        self.weather.updated.connect(lambda _weather: (self._place_bar(), self._sync_panel(), self._feed_forecast()))
        self.panel = None  # the control panel, created the first time it is opened
        self.quick_search: QuickSearch | None = None
        self.hotkeys = None  # created on start (Windows only)
        self.navigators: dict[str, Navigator] = {}  # the shapes of the menu, made when first used
        self._corner_timer = QTimer(self, interval=120, timeout=self._check_corner)
        self._corner_ticks = 0
        self.peek_popups: list[PeekPopup] = []  # open previews, the last one on top
        self._dim_timer = QTimer(self, interval=400, timeout=self._check_dim)
        self._dimmed = False
        self.peek_service: PeekService | None = None
        peek_requests().requested.connect(self.show_peek)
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
        self.set_quick_search(self.config.quick_search, save=False)
        self.set_peek(self.config.peek, save=False)
        self.set_wheel(self.config.wheel, save=False)
        self.set_dim_with_apps(self.config.dim_with_apps, save=False)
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
            self.notify("Bienvenido a Lienzo: elige una plantilla para empezar, o quédate con este escritorio.")
            if self.tray is not None:  # the real app (tests run without a tray and without opening windows)
                QTimer.singleShot(800, lambda: self.open_panel("plantillas"))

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

    def keep_desktop_on_top(self) -> None:
        """The desktop window above every other widget (they all live at the bottom of the screen).

        Windows keeps "always at the bottom" windows in the order they were last
        moved: whichever was touched last goes lowest. So the others are sent
        down again, under the desktop window, whenever it might have sunk.
        """
        desk = self.widgets.get(DESKTOP)
        if desk is None or not desk.isVisible():
            return
        api = self.layer.api
        if self.layer.raised:  # «show desktop»: everything is topmost; the desktop window goes first again
            api.set_topmost(int(desk.winId()), True)
            return
        for widget in self.widgets.values():
            if widget is desk or isinstance(widget, DockWidget) or not widget.isVisible():
                continue
            if isinstance(widget, PortalWidget) and widget.is_open:
                continue  # an open portal is in use: it stays where it is
            api.send_to_bottom(int(widget.winId()))

    def _on_desktop_raised(self, raised: bool) -> None:
        QTimer.singleShot(0, self.keep_desktop_on_top)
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

    # ----------------------------------------------------------- quick search
    def _search_sources(self) -> tuple[list, list, list[str]]:
        from .core.search import start_menu_folders

        dock = self.config.widget(DOCK)
        pinned = list(dock.options.get("items", [])) if dock is not None else []
        return start_menu_folders(), [special_folder("desktop"), special_folder("public_desktop")], pinned

    def toggle_quick_search(self) -> None:
        if self.quick_search is None:
            self.quick_search = QuickSearch(self.theme, self._search_sources)
            self.quick_search.message.connect(self.notify)
        self.quick_search.set_theme(self.theme)
        self.quick_search.toggle()

    def _hotkey_manager(self):  # noqa: ANN202
        if self.hotkeys is None:
            self.hotkeys = make_hotkeys()
        return self.hotkeys

    def set_quick_search(self, enabled: bool, *, save: bool = True) -> None:
        """The shortcut for the quick search, or none (it stays in the tray menu either way)."""
        self.config.quick_search = enabled
        manager = self._hotkey_manager()
        if manager is not None:
            if enabled:
                self._take_hotkey("buscar", self.config.search_hotkey, self.toggle_quick_search, "la búsqueda rápida")
            else:
                manager.remove("buscar")
        self._sync_menu()
        if save:
            self.save()

    def set_search_hotkey(self, key: str) -> None:
        self.config.search_hotkey = key
        self.set_quick_search(self.config.quick_search)

    # --------------------------------------------------------------- the menu
    def _open_path(self, path: str, name: str) -> None:
        try:
            launch(path)
        except OSError as exc:
            self.notify(f"No se ha podido abrir {name}: {exc.strerror or exc}")

    def menu_sections(self) -> list[NavSection]:
        """Everything Lienzo's menu offers, in sections, as things are right now."""
        from .ui.widgets.more import power_action

        dock = self.config.widget(DOCK)
        pinned = [p for p in (dock.options.get("items") if dock else []) or [] if isinstance(p, str)]
        apps = [NavEntry(display_name(p), lambda p=p: self._open_path(p, display_name(p)), icon=p) for p in pinned]
        apps.append(NavEntry("Búsqueda rápida", self.toggle_quick_search, detail="buscar programas archivos"))
        folders = []
        for name, key in (("Escritorio", "desktop"), ("Descargas", "downloads"), ("Documentos", "documents"), ("Imágenes", "pictures")):
            path = str(special_folder(key))
            folders.append(NavEntry(name, lambda p=path, n=name: self._open_path(p, n), icon=path))
        for portal in self.portals():
            folder = str(portal.options.get("folder", ""))
            if folder:
                name = folder.replace("\\", "/").rstrip("/").split("/")[-1]
                folders.append(NavEntry(name, lambda f=folder, n=name: self._open_path(f, n), icon=folder))
        folders.append(NavEntry("Papelera", trash.open_bin))
        widgets = []
        for kind in (*[k for k in KINDS if k != DOCK], *CATALOG):
            cfg = self.config.widget(kind)
            visible = bool(cfg and cfg.visible)
            widgets.append(NavEntry(NAMES[kind], lambda k=kind, v=visible: self.set_widget_visible(k, not v), checked=visible))
        styles = [NavEntry(style.name, lambda s=style.id: self.set_style(s), checked=self.config.style == style.id) for style in self.all_styles()]
        lienzo = [
            NavEntry("Panel de control", self.open_panel),
            NavEntry("Ventana del escritorio", self.toggle_desktop_window),
            NavEntry("Mostrar el escritorio", lambda: self.layer.api.press_keys(0x5B, 0x44), detail="win d minimizar"),
            NavEntry("Modo edición", lambda: self.set_edit_mode(not self.edit_mode), checked=self.edit_mode),
            NavEntry("Recolocar todo", self.reset_layout),
            NavEntry("Tomar los colores del fondo", lambda: self.recapture(force=True)),
            NavEntry("Atenuar con apps", lambda: self.set_dim_with_apps(not self.config.dim_with_apps), checked=self.config.dim_with_apps),
        ]
        system = [
            NavEntry("Bloquear", lambda: power_action("bloquear")),
            NavEntry("Suspender", lambda: power_action("suspender"), confirm=True),
            NavEntry("Reiniciar", lambda: power_action("reiniciar"), confirm=True),
            NavEntry("Apagar", lambda: power_action("apagar"), confirm=True),
            NavEntry("Configuración de Windows", lambda: self._open_path("ms-settings:", "la configuración")),
            NavEntry("Administrador de tareas", lambda: self._open_path("taskmgr.exe", "el Administrador de tareas")),
        ]
        return [
            NavSection("apps", "Apps", apps), NavSection("carpetas", "Carpetas", folders), NavSection("widgets", "Widgets", widgets),
            NavSection("estilo", "Estilo", styles), NavSection("lienzo", "Lienzo", lienzo), NavSection("sistema", "Sistema", system),
        ]  # fmt: skip

    def navigator(self) -> Navigator:
        key = self.config.nav_style if self.config.nav_style in NAVIGATORS else "rueda"
        if key not in self.navigators:
            self.navigators[key] = NAVIGATORS[key](self.theme)
        navigator = self.navigators[key]
        navigator.set_theme(self.theme)
        return navigator

    def toggle_menu(self, point: QPoint | None = None) -> None:
        navigator = self.navigator()
        if navigator.isVisible():
            navigator.close()
        else:
            for other in self.navigators.values():
                other.close()
            navigator.open_menu(self.menu_sections(), point)
            log.info("Menú abierto (%s)", self.config.nav_style)

    # kept for the old name of the setting (the wheel was the first shape of the menu)
    toggle_wheel = toggle_menu

    def set_wheel(self, enabled: bool, *, save: bool = True) -> None:
        """Lienzo's menu on a shortcut (and in a screen corner, if chosen)."""
        self.config.wheel = enabled
        manager = self._hotkey_manager()
        if manager is not None:
            if enabled:
                self._take_hotkey("rueda", self.config.wheel_hotkey, self.toggle_menu, "el menú")
            else:
                manager.remove("rueda")
        self._update_corner()
        self._sync_menu()
        if save:
            self.save()

    def set_wheel_hotkey(self, key: str) -> None:
        self.config.wheel_hotkey = key
        self.set_wheel(self.config.wheel)

    def set_nav_style(self, key: str) -> None:
        if key in NAV_STYLES:
            for navigator in self.navigators.values():
                navigator.close()
            self.config.nav_style = key
            self._sync_menu()
            self.save()

    def set_hot_corner(self, corner: str) -> None:
        self.config.hot_corner = corner if corner in CORNERS else NO_CORNER
        self._update_corner()
        self._sync_menu()
        self.save()

    def _update_corner(self) -> None:
        if self.config.wheel and self.config.hot_corner != NO_CORNER:
            self._corner_timer.start()
        else:
            self._corner_timer.stop()
        self._corner_ticks = 0

    def _check_corner(self, pos: QPoint | None = None) -> None:
        """Push the mouse into the chosen corner (a moment) and the menu opens."""
        from PySide6.QtGui import QCursor, QGuiApplication

        pos = QCursor.pos() if pos is None else pos
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        g = screen.geometry()
        if corner_hit((pos.x(), pos.y()), (g.x(), g.y(), g.width(), g.height()), self.config.hot_corner):
            self._corner_ticks += 1
            if self._corner_ticks == 2 and not self.navigator().isVisible():
                log.info("Esquina activa: se abre el menú")
                inset = QPoint(260 if "izquierda" in self.config.hot_corner else -260, 260 if "arriba" in self.config.hot_corner else -260)
                self.toggle_menu(pos + inset)
        else:
            self._corner_ticks = 0

    def _take_hotkey(self, name: str, key: str, callback, what: str) -> None:  # noqa: ANN001
        manager = self.hotkeys
        if not manager.set(name, key, callback, fallback=True):
            self.notify(f"{hotkey_name(key)} ya lo usa otro programa y no queda otro libre para {what}: elige uno en Panel → Sistema")
        elif manager.active(name) not in (None, key):
            self.notify(f"{hotkey_name(key)} lo usa otro programa: {what} se abre con {hotkey_name(manager.active(name))}")

    def hotkey_in_use(self, name: str, wanted: str) -> str:
        """The shortcut that really opens ``name`` (it may differ from ``wanted`` if that one was taken)."""
        if self.hotkeys is None:
            return wanted
        return self.hotkeys.active(name) or "ninguno"

    def hotkey_failed(self, name: str) -> bool:
        return self.hotkeys is not None and name in self.hotkeys.failed

    # ------------------------------------------------- fade while an app is used
    DIM_OPACITY = 0.38

    def set_dim_with_apps(self, enabled: bool, *, save: bool = True) -> None:
        """Like macOS: the widgets fade while you use a program, and come back on the desktop."""
        self.config.dim_with_apps = enabled
        if enabled:
            self._dim_timer.start()
            self._check_dim()
        else:
            self._dim_timer.stop()
            self._apply_dim(False)
        if save:
            self.save()

    def app_in_use(self) -> bool:
        """A program window (one the bar lists) is the active one."""
        api = self.layer.api
        foreground = api.foreground_window()
        return bool(foreground) and any(window.hwnd == foreground for window in api.list_windows())

    def _check_dim(self) -> None:
        self._apply_dim(self.app_in_use() and not self.edit_mode)

    def _apply_dim(self, dim: bool) -> None:
        if dim == self._dimmed:
            return
        self._dimmed = dim
        from PySide6.QtCore import QPropertyAnimation

        for widget in self.widgets.values():
            if isinstance(widget, DockWidget):
                continue
            animation = QPropertyAnimation(widget, b"windowOpacity", widget)
            animation.setDuration(220)
            animation.setEndValue(self.DIM_OPACITY if dim else 1.0)
            animation.start(QPropertyAnimation.DeleteWhenStopped)

    # ------------------------------------------------------------ folder peek
    def _peek_gesture(self) -> str | None:
        return self.config.peek_gesture if self.config.peek else None

    def _desktop_folders(self) -> list[Path]:
        return [special_folder("desktop"), special_folder("public_desktop")]

    def set_peek(self, enabled: bool, *, save: bool = True) -> None:
        """The folder preview gesture, in Lienzo's views and (on Windows) in Explorer and the desktop."""
        self.config.peek = enabled
        FolderView.peek_gesture = self._peek_gesture()
        self._start_mouse_watch()  # also closes menus on clicks elsewhere, so it runs even without the preview
        if not enabled:
            for popup in list(self.peek_popups):
                popup.close()
        self._sync_menu()
        if save:
            self.save()

    def _start_mouse_watch(self) -> None:
        """The low-level mouse watcher (Windows): the preview gesture, and clicks outside Lienzo's menus."""
        if self.peek_service is not None:
            return
        service = PeekService(self._peek_gesture, self._desktop_folders, watcher_factory=make_mouse_watcher)
        if service.start():
            service.requested.connect(self.show_peek)
            service.pressed.connect(self._peek_pressed)
            self.peek_service = service
            log.info("Vigilancia del ratón activa (vista previa de carpetas y cierre de menús)")

    def set_peek_gesture(self, gesture: str) -> None:
        self.config.peek_gesture = valid_gesture(gesture)
        FolderView.peek_gesture = self._peek_gesture()
        self._sync_menu()
        self.save()

    MAX_PEEKS = 6

    def _peek_under(self, where: QPoint) -> int | None:
        """Index of the preview at a screen point (the topmost), if any."""
        for index in range(len(self.peek_popups) - 1, -1, -1):
            if self.peek_popups[index].isVisible() and self.peek_popups[index].frameGeometry().contains(where):
                return index
        return None

    def _close_peeks(self, keep: int = -1) -> None:
        """Close the previews after ``keep`` (all with -1), except the pinned ones."""
        for popup in list(self.peek_popups[keep + 1 :]):
            if not popup.pinned:
                popup.close()

    def show_peek(self, folder: str, where: QPoint) -> None:
        if not self.config.peek or not Path(folder).is_dir():
            return
        # From inside a preview: a new one beside it, and the ones it had opened go.
        # From anywhere else: start again.
        self._close_peeks(self._peek_under(where) if self._peek_under(where) is not None else -1)
        while len(self.peek_popups) >= self.MAX_PEEKS:
            self.peek_popups[0].close()
        popup = PeekPopup(self.theme)
        popup.message.connect(self.notify)
        popup.closed.connect(self._peek_closed)
        popup.focus_lost.connect(lambda: QTimer.singleShot(60, self._peek_focus_check))
        self.peek_popups.append(popup)
        popup.show_folder(Path(folder), where)

    def _peek_closed(self, popup: PeekPopup) -> None:
        if popup in self.peek_popups:
            self.peek_popups.remove(popup)

    def _peek_focus_check(self) -> None:
        """Focus went from a preview to something that is not a preview: the loose ones close."""
        if self.peek_popups and not isinstance(QApplication.activeWindow(), PeekPopup):
            self._close_peeks()

    def _peek_pressed(self, where: QPoint) -> None:
        """A click anywhere: whatever of Lienzo is floating and was not clicked, closes."""
        if self._peek_under(where) is None:
            self._close_peeks()
        for navigator in self.navigators.values():
            navigator.close_if_outside(where)
        if self.quick_search is not None:
            self.quick_search.close_if_outside(where)

    # ---------------------------------------------------------------- weather
    def set_weather_enabled(self, enabled: bool) -> None:
        self.config.weather = enabled
        if enabled:
            self.weather.start(self.config.weather_city)
        else:
            self.weather.stop()
        self._feed_forecast()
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
    def style(self, style_id: str) -> Style:
        """A built-in style or one of the user's."""
        return get_style(style_id, self.config.custom())

    def all_styles(self) -> list[Style]:
        return [*STYLES.values(), *self.config.custom_styles]

    def _resolve_style(self, style: Style) -> Theme:
        blurred = self.config.backdrop == BACKDROP_BLUR and self.backdrop is not None and style.surface == GLASS
        icons = self.config.icon_mode if self.config.icon_mode in ICON_MODES else None
        return resolve(style, self.config.palette, blurred=blurred, opacity=self.config.opacity, radius=self.config.radius, icons=icons)

    def _resolve_theme(self) -> Theme:
        self._style_themes: dict[str, Theme] = {}
        return self._resolve_style(self.style(self.config.style))

    def widget_style(self, cfg: WidgetConfig) -> str | None:
        """The style a widget has of its own, if any (``None`` = like the rest)."""
        chosen = cfg.options.get("style")
        if isinstance(chosen, str) and chosen != self.config.style and self.config.style_exists(chosen):
            return chosen
        return None

    @contextmanager
    def _batch(self):
        """Many changes in a row (a template): the theme, menu and panel are refreshed once, at the end."""
        self._batching = True
        try:
            yield
        finally:
            self._batching = False
        self._apply_theme()
        self._sync_menu()
        self.save()

    def _apply_theme(self) -> None:
        if getattr(self, "_batching", False):
            return
        self.theme = self._resolve_theme()
        sheet = stylesheet(self.theme)
        if sheet != self.app.styleSheet():  # re-polishing every widget is slow: only when it changes
            self.app.setStyleSheet(sheet)
        for widget in self.widgets.values():
            widget.set_theme(self._theme_for(widget), self.backdrop)
        self._sync_panel()

    def _theme_for(self, widget: WidgetWindow) -> Theme:
        """The theme of one widget: its own style if it has one, its tile, its veil."""
        own = self.widget_style(widget.cfg)
        base = self.theme
        if own is not None:
            cache = getattr(self, "_style_themes", {})
            if own not in cache:
                cache[own] = self._resolve_style(self.style(own))
                self._style_themes = cache
            base = cache[own]
        theme = base.for_kind(widget.kind)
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
        self.config.style = style_id if self.config.style_exists(style_id) else self.config.style
        self._sync_menu()
        self._apply_theme()
        self.save()

    def set_icon_mode(self, mode: str) -> None:
        """How app and file icons look: as the style says ("estilo"), or one look for every style."""
        self.config.icon_mode = mode if mode in ICON_MODES else "estilo"
        self._apply_theme()
        self._sync_menu()
        self.save()

    def set_widget_style(self, widget_id: str, style_id: str | None) -> None:
        """Give one widget a style of its own (``None``: like the rest)."""
        cfg = self.config.widget(widget_id)
        if cfg is None:
            return
        if style_id and self.config.style_exists(style_id):
            cfg.options["style"] = style_id
        else:
            cfg.options.pop("style", None)
        widget = self.widgets.get(widget_id)
        if widget is not None:
            widget.set_theme(self._theme_for(widget), self.backdrop)
        self._sync_panel()
        self.save()

    # ------------------------------------------------------------ own styles
    def _free_style_id(self) -> str:
        taken = {style.id for style in self.config.custom_styles}
        number = 1
        while f"{CUSTOM_PREFIX}{number}" in taken:
            number += 1
        return f"{CUSTOM_PREFIX}{number}"

    def new_style(self, base_id: str | None = None, name: str | None = None) -> str:
        """A new style of the user's, starting from ``base_id`` (the one in use by default)."""
        style_id = self._free_style_id()
        names = {style.name for style in self.all_styles()}
        if not name:
            number = len(self.config.custom_styles) + 1
            while f"Mi estilo {number}" in names:
                number += 1
            name = f"Mi estilo {number}"
        self.config.custom_styles.append(derive_style(self.style(base_id or self.config.style), style_id, name))
        self._sync_menu()
        self.save()
        return style_id

    def update_style(self, style_id: str, **changes) -> None:
        """Change fields of one of the user's styles; whatever uses it is repainted at once."""
        for index, style in enumerate(self.config.custom_styles):
            if style.id == style_id:
                self.config.custom_styles[index] = edit_style(style, **changes)
                break
        else:
            return
        self._apply_theme()
        self._sync_menu()
        self.save()

    def delete_style(self, style_id: str) -> None:
        if style_id not in self.config.custom():
            return
        self.config.custom_styles = [s for s in self.config.custom_styles if s.id != style_id]
        if self.config.style == style_id:
            self.config.style = DEFAULT_STYLE
        for cfg in self.config.widgets:
            if cfg.options.get("style") == style_id:
                cfg.options.pop("style", None)
        self._apply_theme()
        self._sync_menu()
        self.save()

    def export_style(self, style_id: str, path: str) -> bool:
        style = self.config.custom().get(style_id) or STYLES.get(style_id)
        if style is None:
            return False
        data = {"formato": FILE_FORMAT, "version": 1, **style_to_dict(style)}
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, ensure_ascii=False)
        except OSError as exc:
            self.notify(f"No se ha podido guardar el estilo: {exc.strerror or exc}")
            return False
        return True

    def import_style(self, path: str) -> str | None:
        """Add a style from a file someone shared. Returns its id, or ``None`` if the file is not one."""
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            self.notify(f"No se ha podido leer el estilo: {exc}")
            return None
        if not isinstance(data, dict) or data.get("formato") != FILE_FORMAT:
            self.notify("Ese archivo no es un estilo de Lienzo.")
            return None
        style = style_from_dict(data, style_id=self._free_style_id())
        if style is None:
            self.notify("El estilo no tiene nombre o está dañado.")
            return None
        names = {s.name for s in self.all_styles()}
        if style.name in names:
            style = edit_style(style, name=f"{style.name} (importado)")
        self.config.custom_styles.append(style)
        self._sync_menu()
        self.save()
        return style.id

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
        widget = factory(cfg, self.theme.for_kind(cfg.kind), self.backdrop, self._area)  # its own style comes below
        widget.moved.connect(self.save)
        widget.pin_changed.connect(self.save)
        widget.moved.connect(lambda w=widget: w.set_theme(self._theme_for(w), self.backdrop))  # what is behind it changed
        widget.hide_requested.connect(lambda w: self.set_widget_visible(w.cfg.id, False))
        widget.style_menu_requested.connect(lambda position, w=widget: self._show_widget_menu(w.cfg.id, position))
        widget.message.connect(self.notify)
        widget.options_changed.connect(self.save)
        if hasattr(widget, "set_desktop") and not isinstance(widget, DockWidget):
            widget.set_desktop(self.layer.api)  # the music widget reads window titles and presses media keys
        widget.set_edit_mode(self.edit_mode)
        self._bring_on_screen(widget)
        self.widgets[cfg.id] = widget
        widget.show()
        self.layer.attach(widget)
        if isinstance(widget, DesktopWindow):
            widget.sank.connect(lambda: QTimer.singleShot(0, self.keep_desktop_on_top))
        QTimer.singleShot(0, self.keep_desktop_on_top)  # a new widget must not cover the desktop window
        if isinstance(widget, DockWidget):
            widget.set_desktop(self.layer.api)
            widget.menu_requested.connect(self._show_menu_at)
            widget.portal_requested.connect(self.add_portal)
            widget.desktop_handler = self.toggle_desktop_window
            self._place_bar()
        if isinstance(widget, DesktopWindow):
            widget.portal_requested.connect(self.add_portal)
        if isinstance(widget, ForecastWidget):
            QTimer.singleShot(0, self._feed_forecast)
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

    # ---------------------------------------------------------------- desktop
    def toggle_desktop_window(self) -> None:
        """The desktop button of the bar: show or hide the desktop window.

        With a program covering the screen, the button first shows the desktop
        (as Win + D does); the window is part of it.
        """
        dock = self.widgets.get(DOCK)
        cfg = self.config.widget(DESKTOP)
        if cfg is None:
            if isinstance(dock, DockWidget):
                dock.toggle_desktop_popup()
            return
        if isinstance(dock, DockWidget) and dock.band:
            if not cfg.visible:
                self.set_widget_visible(DESKTOP, True)
            self.layer.api.press_keys(0x5B, 0x44)  # Win + D
            return
        self.set_widget_visible(DESKTOP, not cfg.visible)

    # -------------------------------------------------------------- templates
    def templates(self) -> list[Template]:
        """Lienzo's templates, then the user's own."""
        own = [t for t in (template_from_dict(raw) for raw in self.config.user_templates) if t is not None]
        return [*BUILTIN_TEMPLATES, *own]

    def template(self, template_id: str) -> Template | None:
        return next((t for t in self.templates() if t.id == template_id), None)

    def _snapshot(self) -> dict:
        return {
            "style": self.config.style, "nav_style": self.config.nav_style, "dim": self.config.dim_with_apps,
            "widgets": {w.id: (w.visible, w.x, w.y) for w in self.config.widgets},
        }  # fmt: skip

    def _sizes(self) -> dict[str, tuple[int, int]]:
        sizes = dict(SIZES)
        for kind, widget in self.widgets.items():
            if kind in sizes:
                sizes[kind] = (widget.width(), widget.height())  # the desktop window may have been resized
        return sizes

    def apply_template(self, template_id: str) -> bool:
        """Style, widgets and their places from a template. ``undo_template`` puts the desktop back."""
        template = self.template(template_id)
        if template is None:
            return False
        self._before_template = self._snapshot()
        with self._batch():
            places = template.places or arrange(template.widgets, self.area(), self._sizes())
            for kind in (*KINDS, *CATALOG):
                if kind == DOCK:
                    continue
                wanted = kind in template.widgets
                cfg = self.config.widget(kind)
                if cfg is None and wanted:
                    cfg = self._add_catalog_widget(kind) if kind in CATALOG else None
                if cfg is None:
                    continue
                if wanted and kind in places:
                    cfg.x, cfg.y = places[kind]
                    widget = self.widgets.get(kind)
                    if widget is not None:
                        widget.move(cfg.x, cfg.y)
                if cfg.visible != wanted or (wanted and kind not in self.widgets):
                    self.set_widget_visible(kind, wanted)
            if self.config.style_exists(template.style):
                self.set_style(template.style)
            self.set_nav_style(template.nav_style)
            self.set_dim_with_apps(template.dim_with_apps)
        QTimer.singleShot(0, self.keep_desktop_on_top)
        self.notify(f"Plantilla «{template.name}» aplicada. Si no te gusta: Panel → Plantillas → Deshacer")
        log.info("Plantilla aplicada: %s", template.id)
        return True

    def can_undo_template(self) -> bool:
        return getattr(self, "_before_template", None) is not None

    def undo_template(self) -> None:
        before = getattr(self, "_before_template", None)
        if before is None:
            return
        self._before_template = None
        with self._batch():
            for widget_id, (visible, x, y) in before["widgets"].items():
                cfg = self.config.widget(widget_id)
                if cfg is None:
                    continue
                cfg.x, cfg.y = x, y
                if widget_id in self.widgets:
                    self.widgets[widget_id].move(x, y)
                if cfg.visible != visible:
                    self.set_widget_visible(widget_id, visible)
            for cfg in self.config.widgets:  # widgets the template added
                if cfg.id not in before["widgets"] and cfg.visible:
                    self.set_widget_visible(cfg.id, False)
            self.set_style(before["style"])
            self.set_nav_style(before["nav_style"])
            self.set_dim_with_apps(before["dim"])
        self.notify("Escritorio devuelto a como estaba")

    def save_template(self, name: str) -> str:
        """The desktop as it is now, as a template of the user's. Returns its id."""
        taken = {raw.get("id") for raw in self.config.user_templates}
        number = 1
        while f"{TEMPLATE_PREFIX}{number}" in taken:
            number += 1
        shown = [w for w in self.config.widgets if w.visible and w.kind not in (DOCK, PORTAL)]
        template = Template(
            id=f"{TEMPLATE_PREFIX}{number}", name=(name.strip() or "Mi escritorio")[:40],
            description=f"{len(shown)} widgets · {self.style(self.config.style).name}", style=self.config.style,
            widgets=tuple(w.kind for w in shown), nav_style=self.config.nav_style,
            places={w.kind: (w.x, w.y) for w in shown}, dim_with_apps=self.config.dim_with_apps,
        )  # fmt: skip
        self.config.user_templates.append(template_to_dict(template))
        self.save()
        self._sync_panel()
        return template.id

    def delete_template(self, template_id: str) -> None:
        self.config.user_templates = [raw for raw in self.config.user_templates if raw.get("id") != template_id]
        self.save()
        self._sync_panel()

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
        desktop = self.widgets.get(DESKTOP)
        start_x = None
        if desktop is not None and desktop.isVisible() and desktop.x() < self.area()[0] + self.area()[2] // 3:
            start_x = desktop.x() + desktop.width() + 20  # beside the desktop window, not under it
        x, y = portal_spot(len(self.portals()), self.area(), start_x)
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

    def _feed_forecast(self) -> None:
        widget = self.widgets.get(FORECAST)
        if isinstance(widget, ForecastWidget):
            if not self.config.weather:
                widget.set_weather(None, "Activa «El tiempo en la barra» en el panel de control")
            else:
                widget.set_weather(self.weather.weather, self.weather.problem or "Buscando el tiempo…")

    def _add_catalog_widget(self, kind: str) -> WidgetConfig:
        """First time a catalog widget is turned on: find it a free place on the screen."""
        taken = [(w.x(), w.y(), w.width(), w.height()) for w in self.widgets.values() if w.isVisible()]
        x, y = free_spot(SIZES[kind], taken, self.area())
        cfg = WidgetConfig(id=kind, kind=kind, x=x, y=y, visible=False)
        self.config.widgets.append(cfg)
        return cfg

    def set_widget_visible(self, widget_id: str, visible: bool) -> None:
        cfg = self.config.widget(widget_id)
        if cfg is None and widget_id in CATALOG and visible:
            cfg = self._add_catalog_widget(widget_id)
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
        self._search_action = menu.addAction("Búsqueda rápida", self.toggle_quick_search)
        self._wheel_action = menu.addAction("Menú de Lienzo", self.toggle_menu)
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
        catalog_menu = widgets.addMenu("Catálogo")
        round_corners(catalog_menu)
        for kind in CATALOG:
            action = QAction(NAMES[kind], catalog_menu, checkable=True)
            action.triggered.connect(lambda checked, k=kind: self.set_widget_visible(k, checked))
            catalog_menu.addAction(action)
            self._widget_actions[kind] = action
        widgets.addAction("Nuevo portal de carpeta…", self.choose_new_portal)
        widgets.addAction("Recolocar todo", self.reset_layout)

        self._styles_menu = menu.addMenu("Estilo")
        round_corners(self._styles_menu)
        self._style_actions: dict[str, QAction] = {}
        self._style_menu_key: tuple = ()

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
        if getattr(self, "_batching", False):
            return
        self._edit_action.setChecked(self.edit_mode)
        key = self.hotkey_in_use("buscar", self.config.search_hotkey)
        self._search_action.setText("Búsqueda rápida" + (f" ({hotkey_name(key)})" if self.config.quick_search and key != "ninguno" else ""))
        wheel_key = self.hotkey_in_use("rueda", self.config.wheel_hotkey)
        self._wheel_action.setText("Menú de Lienzo" + (f" ({hotkey_name(wheel_key)})" if self.config.wheel and wheel_key != "ninguno" else ""))
        for kind, action in self._widget_actions.items():
            cfg = self.config.widget(kind)
            action.setChecked(bool(cfg and cfg.visible))
        self._wallpaper_action.setChecked(self.config.colors_mode == COLORS_FROM_WALLPAPER)
        self._rebuild_style_menu()
        for style_id, action in self._style_actions.items():
            action.setChecked(self.config.style == style_id)
        self._icons_action.setChecked(self.config.hide_icons)
        self._taskbar_action.setChecked(self.config.replace_taskbar)
        for mode, action in self._backdrop_actions.items():
            action.setChecked(self.config.backdrop == mode)
        self._sync_panel()

    def _rebuild_style_menu(self) -> None:
        """The tray's style list, including the user's own styles (rebuilt only when they change)."""
        key = tuple((style.id, style.name) for style in self.all_styles())
        if key == self._style_menu_key:
            return
        self._style_menu_key = key
        self._styles_menu.clear()
        group = QActionGroup(self._styles_menu)
        self._style_actions = {}
        for index, style in enumerate(self.all_styles()):
            if index == len(STYLES) and self.config.custom_styles:
                self._styles_menu.addSeparator()
            action = QAction(style.name, self._styles_menu, checkable=True)
            action.triggered.connect(lambda _=False, s=style.id: self.set_style(s))
            group.addAction(action)
            self._styles_menu.addAction(action)
            self._style_actions[style.id] = action
        self._styles_menu.addSeparator()
        self._styles_menu.addAction("Crear tu estilo…", lambda: self.open_panel("estilos"))

    def widget_style_menu(self, widget_id: str) -> QMenu:
        """What right click shows on a widget in edit mode: its own style."""
        menu = QMenu()
        round_corners(menu)
        cfg = self.config.widget(widget_id)
        current = self.widget_style(cfg) if cfg is not None else None
        title = menu.addAction(f"Estilo de: {NAMES.get(cfg.kind, cfg.kind) if cfg else ''}")
        title.setEnabled(False)
        group = QActionGroup(menu)
        same = QAction("Como el resto", menu, checkable=True, checked=current is None)
        same.triggered.connect(lambda: self.set_widget_style(widget_id, None))
        group.addAction(same)
        menu.addAction(same)
        menu.addSeparator()
        for style in self.all_styles():
            action = QAction(style.name, menu, checkable=True, checked=current == style.id)
            action.triggered.connect(lambda _=False, s=style.id: self.set_widget_style(widget_id, s))
            group.addAction(action)
            menu.addAction(action)
        return menu

    def _show_widget_menu(self, widget_id: str, position) -> None:  # noqa: ANN001
        menu = self.widget_style_menu(widget_id)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(position)

    def _sync_panel(self) -> None:
        if getattr(self, "_batching", False):
            return
        if getattr(self, "panel", None) is not None and self.panel.isVisible():
            self.panel.sync()

    def open_panel(self, page: str | None = None) -> None:
        """Show the control panel (and bring it to the front if it was already open)."""
        if self.panel is None:
            from .ui.control_panel import ControlPanel

            self.panel = ControlPanel(self)
            self.panel.window_state_changed.connect(self._panel_window_changed)
        if page:
            self.panel.show_page(page)
        self.panel.show()
        self.panel.sync()
        self.panel.raise_()
        self.panel.activateWindow()

    # ------------------------------------------------------------ diagnostics
    def diagnostics(self) -> list[tuple[str, bool | None, str]]:
        """(what, works?, detail) for every piece that depends on this computer. None: not used here."""
        import platform

        checks: list[tuple[str, bool | None, str]] = []
        windows = sys.platform == "win32"
        checks.append(("Lienzo", True, f"{__version__} · Python {platform.python_version()} · {platform.platform()}"))
        checks.append(("Configuración", real_config_dir().exists(), str(real_config_dir())))
        layer = self.layer
        checks.append(("Capa del escritorio", bool(layer.api.available) if windows else None, layer.api.describe()))
        for name, label, wanted, enabled in (("buscar", "Atajo de la búsqueda", self.config.search_hotkey, self.config.quick_search),
                                             ("rueda", "Atajo del menú", self.config.wheel_hotkey, self.config.wheel)):  # fmt: skip
            if not enabled or wanted == "ninguno":
                checks.append((label, None, "Desactivado"))
            elif self.hotkeys is None:
                checks.append((label, None if not windows else False, "Solo en Windows"))
            elif self.hotkey_failed(name):
                checks.append((label, False, f"{hotkey_name(wanted)} lo usa otro programa y no había otro libre"))
            else:
                active = self.hotkey_in_use(name, wanted)
                checks.append((label, True, hotkey_name(active) + ("" if active == wanted else f" (en lugar de {hotkey_name(wanted)}, que estaba ocupado)")))
        corner = self.config.hot_corner
        checks.append(("Esquina activa", self._corner_timer.isActive() if corner != NO_CORNER else None,
                       CORNERS.get(corner, corner) if corner != NO_CORNER else "Ninguna elegida"))  # fmt: skip
        watcher = self.peek_service is not None
        checks.append(("Vigilancia del ratón", watcher if windows else None,
                       "Vista previa en el Explorador y cierre de menús al hacer clic fuera" if watcher else "No activa"))  # fmt: skip
        try:
            import comtypes  # noqa: F401

            automation = True
        except ImportError:
            automation = False
        checks.append(("UI Automation (vista previa en el Explorador)", automation if windows else None,
                       "comtypes instalado" if automation else "Falta comtypes: pip install -e ."))  # fmt: skip
        tray = self.tray_host is not None
        checks.append(("Bandeja del sistema propia", tray if windows and self.config.tray_icons and self.config.replace_taskbar else None,
                       "Los iconos de los programas llegan a la barra de Lienzo" if tray else "No activa"))  # fmt: skip
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo("Asia/Tokyo")
            zones = True
        except Exception:  # noqa: BLE001
            zones = False
        checks.append(("Zonas horarias (reloj mundial)", zones, "tzdata disponible" if zones else "Falta tzdata: pip install -e ."))
        info = trash.info()
        checks.append(("Papelera de reciclaje", info is not None, f"{info.items} elementos" if info else "Windows no responde"))
        weather = self.weather.last_note() if hasattr(self.weather, "last_note") else ""
        checks.append(("El tiempo", None if not self.config.weather else True, weather or ("Desactivado" if not self.config.weather else "Activo")))
        return checks

    def diagnostics_report(self) -> str:
        lines = [f"Informe de Lienzo · {datetime.now():%d/%m/%Y %H:%M}"]
        for name, ok, detail in self.diagnostics():
            lines.append(f"{'OK ' if ok else ('MAL' if ok is False else ' - ')} {name}: {detail}")
        try:
            tail = (real_config_dir() / "lienzo.log").read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            lines += ["", "Últimas líneas del registro:", *tail]
        except OSError:
            pass
        return "\n".join(lines)

    def open_log(self) -> None:
        path = real_config_dir() / "lienzo.log"
        try:
            launch(str(path if path.exists() else real_config_dir()))
        except OSError as exc:
            self.notify(f"No se ha podido abrir el registro: {exc.strerror or exc}")

    def _panel_window_changed(self) -> None:
        """The control panel appears in the bar like any program (the window hooks skip Lienzo itself)."""
        dock = self.widgets.get(DOCK)
        if isinstance(dock, DockWidget):
            dock.window_changed()

    def open_config_folder(self) -> None:
        folder = real_config_dir()
        try:
            if not folder.exists():
                config_dir().mkdir(parents=True, exist_ok=True)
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
        for popup in list(self.peek_popups):
            popup.close()
        if self.peek_service is not None:
            self.peek_service.stop()
            self.peek_service = None
        if self.hotkeys is not None:
            self.hotkeys.clear()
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
