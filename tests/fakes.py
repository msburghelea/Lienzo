"""A pretend Windows desktop, to test what Lienzo does when "Show desktop" is used."""

from __future__ import annotations


class FakeDesktop:
    """Models just enough of Windows: a stack of windows, an "always on top" band and the icons."""

    available = True
    HOST, VIEW = 100, 101  # the window that holds the desktop icons, and the icon list inside it
    TASKBAR = 102

    def __init__(self) -> None:
        self.host = self.HOST
        self.desktop_raised = False
        self.normal = [self.HOST]  # top -> bottom; the desktop is always last... until it is raised
        self.topmost: list[int] = []
        self.visible = {self.HOST: True, self.VIEW: True, self.TASKBAR: True}
        self.ghosts: set[int] = set()  # windows made invisible and click-through
        self.windows: list = []  # WindowInfo of the open programs, front to back
        self.foreground = 0
        self.cursor = (0, 0)
        self.keys: list[tuple[int, ...]] = []
        self.done: list[tuple[str, int]] = []  # ("activate" | "minimize" | "close", hwnd)
        self.windows_setting_shows_icons = True
        self.callback = None
        self.destroyed: list[int] = []
        self._next = 500

    # ------------------------------------------------- what the user / Windows does
    def raise_desktop(self) -> None:  # Win + D
        self.desktop_raised = True
        self.normal.remove(self.HOST)
        self.normal.insert(0, self.HOST)

    def lower_desktop(self) -> None:  # Win + D again, or opening a window
        self.desktop_raised = False
        self.normal.remove(self.HOST)
        self.normal.append(self.HOST)

    def open_window(self) -> int:
        self._next += 1
        self.normal.insert(0, self._next)
        return self._next

    # ----------------------------------------------------- what Lienzo can ask
    def create_sentinel(self) -> int:
        return self.open_window()

    def destroy_window(self, hwnd: int) -> None:
        self._forget(hwnd)
        self.destroyed.append(hwnd)

    def icons_host(self) -> int:
        return self.host

    def icons_view(self) -> int:
        return self.VIEW if self.host else 0

    def is_visible(self, hwnd: int) -> bool:
        return self.visible.get(hwnd, True)

    def is_behind(self, hwnd: int, other: int) -> bool:
        order = self.topmost + self.normal
        return hwnd in order and other in order and order.index(hwnd) > order.index(other)

    def is_topmost(self, hwnd: int) -> bool:
        return hwnd in self.topmost

    def set_topmost(self, hwnd: int, enabled: bool) -> None:
        self._forget(hwnd)
        if enabled:
            self.topmost.insert(0, hwnd)
        else:
            self._to_bottom(hwnd)

    def send_to_bottom(self, hwnd: int) -> None:
        self._forget(hwnd)
        self._to_bottom(hwnd)

    def show_window(self, hwnd: int, visible: bool, wait_ms: int = 0) -> None:
        if hwnd:
            self.visible[hwnd] = visible

    def windows_shows_icons(self) -> bool:
        return self.windows_setting_shows_icons

    def watch_foreground(self, callback) -> None:  # noqa: ANN001
        self.callback = callback

    def unwatch_foreground(self) -> None:
        self.callback = None

    def watch_window_changes(self, callback) -> None:  # noqa: ANN001
        self.window_callback = callback

    def taskbar_windows(self) -> list[int]:
        return [self.TASKBAR]

    def broadcast_taskbar_created(self) -> None:
        self.broadcasts = getattr(self, "broadcasts", 0) + 1

    def set_ghost(self, hwnd: int, enabled: bool) -> None:
        (self.ghosts.add if enabled else self.ghosts.discard)(hwnd)

    def is_ghost(self, hwnd: int) -> bool:
        return hwnd in self.ghosts

    def on_screen(self, hwnd: int) -> bool:
        """What the user actually sees: shown and not a ghost."""
        return self.visible.get(hwnd, True) and hwnd not in self.ghosts

    def window_rect(self, hwnd: int) -> tuple[int, int, int, int]:
        return (0, 1032, 1920, 48) if hwnd == self.TASKBAR else (0, 0, 0, 0)

    def cursor_pos(self) -> tuple[int, int]:
        return self.cursor

    def list_windows(self) -> list:
        return list(self.windows)

    def foreground_window(self) -> int:
        return self.foreground

    def activate(self, hwnd: int) -> None:
        self.done.append(("activate", hwnd))
        self.foreground = hwnd

    def minimize(self, hwnd: int) -> None:
        self.done.append(("minimize", hwnd))
        self.foreground = 0

    def close_window(self, hwnd: int) -> None:
        self.done.append(("close", hwnd))
        self.windows = [w for w in self.windows if w.hwnd != hwnd]

    def press_keys(self, *keys: int) -> None:
        self.keys.append(keys)

    def describe(self) -> str:
        return "escritorio de pruebas"

    # ---------------------------------------------------------------- helpers
    def _forget(self, hwnd: int) -> None:
        for band in (self.topmost, self.normal):
            if hwnd in band:
                band.remove(hwnd)

    def _to_bottom(self, hwnd: int) -> None:
        # While the desktop is in its place it stays last: "bottom" means just above it.
        if self.desktop_raised:
            self.normal.append(hwnd)
        else:
            self.normal.insert(self.normal.index(self.HOST), hwnd)


class FakeTrayHost:
    """Stands in for the Windows notification area host."""

    def __init__(self, icons=None) -> None:  # noqa: ANN001
        from lienzo.core.tray import TrayModel

        self.model = TrayModel()
        self.on_change = lambda: None
        self.anchor = (0, 0, 0, 0)
        self.started = False
        self.stopped = 0
        self.clicks: list = []
        self.kept_on_top = 0
        self.tidied = 0
        for icon in icons or []:
            self.model.apply(icon)

    def start(self) -> bool:
        self.started = True
        return True

    def stop(self) -> None:
        self.started = False
        self.stopped += 1

    def keep_on_top(self) -> None:
        self.kept_on_top += 1

    def tidy(self) -> None:
        self.tidied += 1

    def icons(self) -> list:
        return self.model.visible()

    def click(self, icon, button, x, y) -> None:  # noqa: ANN001
        self.clicks.append((icon.key, button, x, y))
