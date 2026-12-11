"""Keeps the widgets *on the desktop*: visible through "Show desktop", icons out of the way.

The rules, in short:

* Normally the widgets sit at the bottom of the window stack (Qt does that).
* When Windows raises the desktop (Win + D, the corner button), the widgets
  are moved to the "always on top" band so the desktop cannot cover them, and
  their z-order is frozen. When the desktop goes back down, so do they.
* Optionally the icons of the Windows desktop are hidden while Lienzo runs,
  and put back when it closes. Only their window is hidden: the setting
  "Show desktop icons" of Windows is never touched.
* Optionally the Windows taskbar is hidden too, so Lienzo's bar can take its
  place. It keeps reserving its strip of screen (we only hide the window), and
  that strip is exactly where our bar goes. "Peek" shows it again for a moment
  to reach what Lienzo does not replace yet (the icons next to the clock).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QWidget

log = logging.getLogger("lienzo")

CHECK_MS = 150
# Windows makes the desktop the active window a moment *before* raising it:
# after that notice, look again a few times in quick succession.
FOLLOW_UP_MS = (0, 15, 40, 90)
HIDE_WAIT_MS = 300
PEEK_LINGER_MS = 3000  # how long the Windows taskbar stays after the cursor leaves it


class DesktopLayer(QObject):
    raised_changed = Signal(bool)
    peek_changed = Signal(bool)  # True while the Windows taskbar is temporarily back

    def __init__(self, api, parent: QObject | None = None) -> None:  # noqa: ANN001  (NoDesktop | Win32Desktop | fake)
        super().__init__(parent)
        self.api = api
        self.raised = False
        self.hide_icons = False
        self._widgets: list[QWidget] = []
        self._sentinel = 0
        self._hid_icons = False
        self.replace_taskbar = False
        self.peeking = False
        self._hid_taskbar = False
        self._taskbar_hides = 0
        self._peek_away_ms = 0
        self._running = False
        self._timer = QTimer(self, interval=CHECK_MS, timeout=self.check)

    # ------------------------------------------------------------ life cycle
    def start(self) -> None:
        if self._running or not self.api.available:
            return
        self._sentinel = self.api.create_sentinel()
        if not self._sentinel:
            log.warning("No se ha podido crear la ventana de referencia: los widgets no seguirán a «Mostrar escritorio»")
            return
        self._running = True
        self.api.send_to_bottom(self._sentinel)
        self.api.watch_foreground(self._on_foreground)
        self._timer.start()
        log.info("Capa de escritorio activa: %s", self.api.describe())
        self.check()

    def stop(self) -> None:
        """Leave everything as it was found."""
        self._timer.stop()
        self.set_hide_icons(False)
        self.set_replace_taskbar(False)
        if not self._running:
            return
        self._running = False
        self.api.unwatch_foreground()
        if self.raised:
            self.raised = False
            _set_frozen(False)
            for hwnd in self._handles():
                self.api.set_topmost(hwnd, False)
        self.api.destroy_window(self._sentinel)
        self._sentinel = 0

    # ---------------------------------------------------------------- widgets
    def attach(self, widget: QWidget) -> None:
        """Start looking after a widget that is already shown."""
        if not self.api.available or widget in self._widgets:
            return
        self._widgets.append(widget)
        if self.raised:
            self.api.set_topmost(int(widget.winId()), True)

    def detach(self, widget: QWidget) -> None:
        if widget in self._widgets:
            self._widgets.remove(widget)

    @property
    def count(self) -> int:
        return len(self._widgets)

    def _handles(self) -> list[int]:
        """The native windows of the widgets, asked every time: Qt may recreate them."""
        handles = []
        for widget in list(self._widgets):
            try:
                handles.append(int(widget.winId()))
            except RuntimeError:  # the widget was destroyed without telling us
                self._widgets.remove(widget)
        return handles

    # ------------------------------------------------------------ show desktop
    def _desktop_is_raised(self) -> bool:
        host = self.api.icons_host()
        return bool(host) and self.api.is_visible(host) and self.api.is_behind(self._sentinel, host)

    def check(self) -> None:
        if not self._running:
            return
        raised = self._desktop_is_raised()
        if raised != self.raised:
            self.raised = raised
            _set_frozen(raised)
            self.api.send_to_bottom(self._sentinel)
            handles = self._handles()
            for hwnd in handles:
                self.api.set_topmost(hwnd, raised)
            log.info("Escritorio %s: %d widgets %s", "mostrado" if raised else "tapado de nuevo",
                     len(handles), "encima" if raised else "al fondo")  # fmt: skip
            self.raised_changed.emit(raised)
        elif raised:
            for hwnd in self._handles():  # something may have pushed one down: put it back
                if not self.api.is_topmost(hwnd):
                    self.api.set_topmost(hwnd, True)
        if self.hide_icons:
            self._hide_icons_now(wait=False)
        if self.replace_taskbar:
            if self.peeking:
                self._watch_peek()
            else:
                self._hide_taskbar_now()  # Explorer brings it back now and then

    def _on_foreground(self) -> None:
        for delay in FOLLOW_UP_MS:
            QTimer.singleShot(delay, self.check)

    # ------------------------------------------------------------------ icons
    def set_hide_icons(self, enabled: bool, *, wait: bool = False) -> None:
        """Hide (or give back) the icons of the Windows desktop."""
        self.hide_icons = enabled and self.api.available
        if self.hide_icons:
            self._hide_icons_now(wait=wait)
        elif self._hid_icons:
            self._hid_icons = False
            # Give them back only if Windows itself is set to show them.
            if self.api.windows_shows_icons():
                self.api.show_window(self.api.icons_view(), True, HIDE_WAIT_MS if wait else 0)

    def _hide_icons_now(self, *, wait: bool) -> None:
        view = self.api.icons_view()
        if not view:
            return
        if self.api.is_visible(view):
            self.api.show_window(view, False, HIDE_WAIT_MS if wait else 0)
            if not self._hid_icons:
                log.info("Iconos de Windows ocultos mientras Lienzo esté abierto")
            self._hid_icons = True
        elif not self._hid_icons and self.api.windows_shows_icons():
            # Hidden although Windows is set to show them: left like that by a Lienzo that died.
            self._hid_icons = True

    @property
    def icons_hidden(self) -> bool:
        return self._hid_icons

    # ---------------------------------------------------------------- taskbar
    def set_replace_taskbar(self, enabled: bool) -> None:
        """Hide the Windows taskbar (or give it back)."""
        self.replace_taskbar = enabled and self.api.available
        if self.replace_taskbar:
            self._hide_taskbar_now()
            return
        was_peeking, self.peeking = self.peeking, False
        if self._hid_taskbar:
            self._hid_taskbar = False
            self._show_taskbar_now()
        if was_peeking:
            self.peek_changed.emit(False)

    @property
    def taskbar_hidden(self) -> bool:
        """True while our bar should stand in for the Windows one."""
        return self.replace_taskbar and self._hid_taskbar and not self.peeking

    def _hide_taskbar_now(self) -> None:
        """Hidden *and* invisible: when Explorer shows it again (it does), nothing flashes on screen."""
        windows = self.api.taskbar_windows()
        for hwnd in windows:
            if not self.api.is_ghost(hwnd):
                self.api.set_ghost(hwnd, True)
            if self.api.is_visible(hwnd):
                self.api.show_window(hwnd, False)
                self._taskbar_hides += 1
                if self._taskbar_hides == 1:
                    log.info("Barra de tareas de Windows oculta mientras Lienzo esté abierto (invisible: %s)", self.api.is_ghost(hwnd))
                elif self._taskbar_hides in (5, 50, 500):  # how often Explorer brings it back, without flooding the log
                    log.info("Windows ha vuelto a mostrar su barra %d veces; se oculta de nuevo", self._taskbar_hides)
        if windows:
            # Also when it was already hidden (a previous Lienzo that died): it is ours to give back.
            self._hid_taskbar = True

    def _show_taskbar_now(self) -> None:
        for hwnd in self.api.taskbar_windows():
            self.api.set_ghost(hwnd, False)
            self.api.show_window(hwnd, True)

    def peek_taskbar(self) -> None:
        """Show the Windows taskbar until the cursor has been away from it for a moment."""
        if not self.replace_taskbar or self.peeking:
            return
        self.peeking = True
        self._peek_away_ms = 0
        self._show_taskbar_now()
        self.peek_changed.emit(True)

    def end_peek(self) -> None:
        if not self.peeking:
            return
        self.peeking = False
        if self.replace_taskbar:
            self._hide_taskbar_now()
        self.peek_changed.emit(False)

    def _watch_peek(self) -> None:
        x, y = self.api.cursor_pos()
        for hwnd in self.api.taskbar_windows():
            left, top, width, height = self.api.window_rect(hwnd)
            if left <= x < left + width and top <= y < top + height:
                self._peek_away_ms = 0
                return
        self._peek_away_ms += self._timer.interval()
        if self._peek_away_ms >= PEEK_LINGER_MS:
            self.end_peek()


def _set_frozen(frozen: bool) -> None:
    from .panel import WidgetWindow

    WidgetWindow.z_frozen = frozen
