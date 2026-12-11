"""Talking to the Windows desktop: "Show desktop", z-order and the icons.

Everything here goes through ``ctypes`` and only works on Windows. The logic
that decides *what* to do lives in ``ui/desktop_layer.py`` and receives one of
these objects, so it can be tested with a fake desktop.

How "Show desktop" (Win + D) works, and how widgets survive it, follows what
Rainmeter does (``Library/System.cpp``): Windows minimises what can be
minimised and then *raises the window that holds the desktop icons* above
everything that is left. A widget is a window that cannot be minimised, so it
ends up covered. The way out is to notice that the icons window has been
raised and, while it stays up, keep the widgets in the "always on top" band.

Since Windows 11 24H2 the icons live in ``Progman``; before, in a ``WorkerW``.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

WM_WINDOWPOSCHANGING = 0x0046
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0004, 0x0010
SWP_NOOWNERZORDER, SWP_NOSENDCHANGING = 0x0200, 0x0400
# Only the z-order changes, and the window is not asked for its opinion (Qt would say "bottom").
ZPOS_FLAGS = SWP_NOMOVE | SWP_NOSIZE | SWP_NOOWNERZORDER | SWP_NOACTIVATE | SWP_NOSENDCHANGING
HWND_BOTTOM, HWND_TOPMOST, HWND_NOTOPMOST = 1, -1, -2
GW_HWNDNEXT = 2
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW = 0x00000008, 0x00000080
WS_POPUP, WS_DISABLED = 0x80000000, 0x08000000
SW_HIDE, SW_MINIMIZE, SW_SHOWNA, SW_RESTORE = 0, 6, 8, 9
GW_OWNER = 4
WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x00040000, 0x08000000
WS_EX_TRANSPARENT, WS_EX_LAYERED = 0x00000020, 0x00080000
LWA_ALPHA = 0x2
MONITOR_DEFAULTTOPRIMARY, MONITOR_DEFAULTTONEAREST = 1, 2
WM_CLOSE = 0x0010
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
KEYEVENTF_KEYUP = 0x0002
VK_MENU, VK_LWIN = 0x12, 0x5B
TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
# Windows that are part of the shell, not programs the user opened.
# Lienzo's own windows in the bar show its icon (not the Python one)
LIENZO_ICON = str(Path(__file__).resolve().parent.parent / "data" / "icon.ico")
NOT_PROGRAMS = {"Progman", "WorkerW", *TASKBAR_CLASSES, "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"}
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND = 0x0016, 0x0017
EVENT_OBJECT_SHOW, EVENT_OBJECT_HIDE, EVENT_OBJECT_LOCATIONCHANGE = 0x8002, 0x8003, 0x800B
OBJID_WINDOW = 0
WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS = 0x0000, 0x0002
MAX_Z_WALK = 5000


class WINDOWPOS(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("hwndInsertAfter", wintypes.HWND),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
        ("flags", wintypes.UINT),
    ]


def freeze_z_order(msg_address: int) -> bool:
    """Given the address of a Windows ``MSG``: if it proposes a new z-order, cancel that part.

    Used while the desktop is raised: any attempt to restack a widget (a click
    activates it, Qt sends it to the bottom...) would hide it behind the desktop.
    Returns True if the message was changed.
    """
    if not msg_address:
        return False
    msg = wintypes.MSG.from_address(msg_address)
    if msg.message != WM_WINDOWPOSCHANGING or not msg.lParam:
        return False
    pos = WINDOWPOS.from_address(msg.lParam)
    if pos.flags & SWP_NOZORDER:
        return False
    pos.flags |= SWP_NOZORDER
    return True


@dataclass(frozen=True)
class WindowInfo:
    """A window of a program, as the taskbar would list it."""

    hwnd: int
    title: str
    exe: str  # full path of the program, "" if Windows would not say
    minimized: bool = False
    maximized: bool = False  # fills the main screen (down to the taskbar strip)


class NoDesktop:
    """Used outside Windows: nothing to detect, nothing to do."""

    available = False

    def create_sentinel(self) -> int:
        return 0

    def destroy_window(self, hwnd: int) -> None:
        pass

    def icons_host(self) -> int:
        return 0

    def icons_view(self) -> int:
        return 0

    def is_visible(self, hwnd: int) -> bool:
        return False

    def is_behind(self, hwnd: int, other: int) -> bool:
        return False

    def is_topmost(self, hwnd: int) -> bool:
        return False

    def set_topmost(self, hwnd: int, enabled: bool) -> None:
        pass

    def send_to_bottom(self, hwnd: int) -> None:
        pass

    def show_window(self, hwnd: int, visible: bool, wait_ms: int = 0) -> None:
        pass

    def windows_shows_icons(self) -> bool:
        return True

    def watch_foreground(self, callback: Callable[[], None]) -> None:
        pass

    def watch_window_changes(self, callback: Callable[[], None]) -> None:
        pass

    def unwatch_foreground(self) -> None:
        pass

    def taskbar_windows(self) -> list[int]:
        return []

    def broadcast_taskbar_created(self) -> None:
        pass

    def set_ghost(self, hwnd: int, enabled: bool) -> None:
        pass

    def is_ghost(self, hwnd: int) -> bool:
        return False

    def window_rect(self, hwnd: int) -> tuple[int, int, int, int]:
        return (0, 0, 0, 0)

    def cursor_pos(self) -> tuple[int, int]:
        return (0, 0)

    def list_windows(self) -> list[WindowInfo]:
        return []

    def foreground_window(self) -> int:
        return 0

    def activate(self, hwnd: int) -> None:
        pass

    def minimize(self, hwnd: int) -> None:
        pass

    def close_window(self, hwnd: int) -> None:
        pass

    def press_keys(self, *keys: int) -> None:
        pass

    def describe(self) -> str:
        return "sin escritorio de Windows"


class Win32Desktop:
    """The real thing. Every method is a thin wrapper over one or two Win32 calls."""

    available = True

    def __init__(self) -> None:
        self._user32 = user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        self._kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        hwnd, dword = wintypes.HWND, wintypes.DWORD
        user32.GetShellWindow.restype = hwnd
        user32.GetShellWindow.argtypes = []
        user32.FindWindowExW.restype = hwnd
        user32.FindWindowExW.argtypes = [hwnd, hwnd, wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.GetWindow.restype = hwnd
        user32.GetWindow.argtypes = [hwnd, wintypes.UINT]
        user32.IsWindow.argtypes = [hwnd]
        user32.IsWindowVisible.argtypes = [hwnd]
        user32.GetWindowLongW.argtypes = [hwnd, ctypes.c_int]
        user32.GetWindowLongW.restype = wintypes.LONG
        user32.GetWindowThreadProcessId.argtypes = [hwnd, ctypes.POINTER(dword)]
        user32.GetWindowThreadProcessId.restype = dword
        user32.SetWindowPos.argtypes = [hwnd, hwnd, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.ShowWindowAsync.argtypes = [hwnd, ctypes.c_int]
        user32.CreateWindowExW.restype = hwnd
        user32.CreateWindowExW.argtypes = [
            dword, wintypes.LPCWSTR, wintypes.LPCWSTR, dword,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            hwnd, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]  # fmt: skip
        user32.DestroyWindow.argtypes = [hwnd]
        user32.IsIconic.argtypes = [hwnd]
        user32.IsZoomed.argtypes = [hwnd]
        user32.SetWindowLongW.argtypes = [hwnd, ctypes.c_int, wintypes.LONG]
        user32.SetWindowLongW.restype = wintypes.LONG
        user32.SetLayeredWindowAttributes.argtypes = [hwnd, wintypes.COLORREF, ctypes.c_ubyte, dword]
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        user32.MonitorFromWindow.argtypes = [hwnd, dword]
        user32.MonitorFromPoint.restype = wintypes.HANDLE
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, dword]
        self._added_layered: set[int] = set()
        user32.GetForegroundWindow.restype = hwnd
        user32.GetForegroundWindow.argtypes = []
        user32.SetForegroundWindow.argtypes = [hwnd]
        user32.GetWindowTextW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextLengthW.argtypes = [hwnd]
        user32.GetClassNameW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowRect.argtypes = [hwnd, ctypes.POINTER(wintypes.RECT)]
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.PostMessageW.argtypes = [hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, dword, ctypes.c_void_p]
        user32.keybd_event.restype = None
        self._enum_type = ctypes.WINFUNCTYPE(wintypes.BOOL, hwnd, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [self._enum_type, wintypes.LPARAM]
        self._dwmapi = ctypes.windll.dwmapi  # type: ignore[attr-defined]
        self._dwmapi.DwmGetWindowAttribute.argtypes = [hwnd, dword, ctypes.c_void_p, dword]
        kernel32 = self._kernel32
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [dword, wintypes.BOOL, dword]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, dword, wintypes.LPWSTR, ctypes.POINTER(dword)]
        kernel32.GetCurrentProcessId.restype = dword
        self._own_pid = kernel32.GetCurrentProcessId()
        self._exe_by_pid: dict[int, str] = {}
        self._hook_type = ctypes.WINFUNCTYPE(
            None, wintypes.HANDLE, dword, hwnd, wintypes.LONG, wintypes.LONG, dword, dword
        )
        user32.SetWinEventHook.restype = wintypes.HANDLE
        user32.SetWinEventHook.argtypes = [dword, dword, wintypes.HMODULE, self._hook_type, dword, dword, dword]
        user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
        self._hook = None
        self._hook_proc = None  # keeps the callback alive: Windows holds a raw pointer to it
        self._window_hooks: list = []
        self._window_proc = None
        # Windows 11 24H2 moved the icons into Progman; this function appeared in the same release.
        self.icons_in_progman = hasattr(user32, "GetCurrentMonitorTopologyId")

    # --------------------------------------------------------------- windows
    def create_sentinel(self) -> int:
        """An invisible window that stays at the bottom: the reference to know if the desktop went up."""
        hwnd = self._user32.CreateWindowExW(
            WS_EX_TOOLWINDOW, "Static", "LienzoSentinel", WS_POPUP | WS_DISABLED, 0, 0, 0, 0, None, None, None, None
        )
        return hwnd or 0

    def destroy_window(self, hwnd: int) -> None:
        if hwnd:
            self._user32.DestroyWindow(hwnd)

    def _find(self, parent: int | None, after: int | None, class_name: str) -> int:
        return self._user32.FindWindowExW(parent or None, after or None, class_name, None) or 0

    def _same_process(self, a: int, b: int) -> bool:
        pid_a, pid_b = wintypes.DWORD(), wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(a, ctypes.byref(pid_a))
        self._user32.GetWindowThreadProcessId(b, ctypes.byref(pid_b))
        return pid_a.value != 0 and pid_a.value == pid_b.value

    def _icon_workerw(self, shell: int) -> int:
        """The visible WorkerW of the shell that holds the icons (before 24H2), or 0."""
        worker = 0
        for _ in range(64):
            worker = self._find(None, worker, "WorkerW")
            if not worker:
                return 0
            if self._user32.IsWindowVisible(worker) and self._same_process(shell, worker) and self._find(worker, None, "SHELLDLL_DefView"):
                return worker
        return 0

    def icons_host(self) -> int:
        """The top-level window "Show desktop" raises: the one that holds the icons. 0 if there is none."""
        shell = self._user32.GetShellWindow() or 0
        if not shell:
            return 0
        if self.icons_in_progman:
            return shell if self._find(shell, None, "SHELLDLL_DefView") else 0
        return self._icon_workerw(shell)

    def icons_view(self) -> int:
        """The list that draws the desktop icons (``SysListView32``), or 0."""
        shell = self._user32.GetShellWindow() or 0
        if not shell:
            return 0
        view = self._find(shell, None, "SHELLDLL_DefView")
        if not view:
            worker = self._icon_workerw(shell)
            view = self._find(worker, None, "SHELLDLL_DefView") if worker else 0
        return self._find(view, None, "SysListView32") if view else 0

    def is_visible(self, hwnd: int) -> bool:
        return bool(hwnd) and bool(self._user32.IsWindowVisible(hwnd))

    def is_behind(self, hwnd: int, other: int) -> bool:
        """True if ``hwnd`` is somewhere below ``other`` in the z-order."""
        current = other
        for _ in range(MAX_Z_WALK):
            current = self._user32.GetWindow(current, GW_HWNDNEXT) or 0
            if not current:
                return False
            if current == hwnd:
                return True
        return False

    def is_topmost(self, hwnd: int) -> bool:
        return bool(self._user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)

    def set_topmost(self, hwnd: int, enabled: bool) -> None:
        if enabled:
            self._user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, ZPOS_FLAGS)
        else:
            self._user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, ZPOS_FLAGS)
            self._user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, ZPOS_FLAGS)

    def send_to_bottom(self, hwnd: int) -> None:
        self._user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, ZPOS_FLAGS)

    def show_window(self, hwnd: int, visible: bool, wait_ms: int = 0) -> None:
        """Show or hide a window of another program without getting stuck if it does not answer."""
        if not hwnd:
            return
        self._user32.ShowWindowAsync(hwnd, SW_SHOWNA if visible else SW_HIDE)
        waited = 0
        while waited < wait_ms and bool(self._user32.IsWindowVisible(hwnd)) != visible:
            self._kernel32.Sleep(10)
            waited += 10
        if wait_ms:
            self._kernel32.Sleep(60)  # a couple of frames for the change to reach the screen

    # --------------------------------------------------------------- taskbar
    def taskbar_windows(self) -> list[int]:
        """The Windows taskbar on every monitor."""
        found = []
        for class_name in TASKBAR_CLASSES:
            current = 0
            for _ in range(16):
                current = self._find(None, current, class_name)
                if not current:
                    break
                if self._pid(current) != self._own_pid:  # Lienzo's own tray window has the same class
                    found.append(current)
        return found

    def broadcast_taskbar_created(self) -> None:
        from .tray_win32 import broadcast_taskbar_created

        broadcast_taskbar_created()

    def set_ghost(self, hwnd: int, enabled: bool) -> None:
        """Make a window invisible and let clicks through it (or undo that), without hiding it.

        Explorer shows its taskbar again whenever it feels like it (a program
        starts, a notification arrives). A hidden window that is shown again
        flashes on screen; a ghost that is shown again is still a ghost.
        """
        if not hwnd:
            return
        style = self._user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enabled:
            if not style & WS_EX_LAYERED:
                self._added_layered.add(hwnd)
            self._user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
            self._user32.SetLayeredWindowAttributes(hwnd, 0, 0, LWA_ALPHA)
        elif style & WS_EX_TRANSPARENT or hwnd in self._added_layered:
            if style & WS_EX_LAYERED:
                self._user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
            style &= ~WS_EX_TRANSPARENT
            if hwnd in self._added_layered:  # it was not layered before us: leave it exactly as it was
                self._added_layered.discard(hwnd)
                style &= ~WS_EX_LAYERED
            self._user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)

    def is_ghost(self, hwnd: int) -> bool:
        style = self._user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        return bool(style & WS_EX_TRANSPARENT) and bool(style & WS_EX_LAYERED)

    def window_rect(self, hwnd: int) -> tuple[int, int, int, int]:
        """``(x, y, width, height)`` in physical pixels."""
        rect = wintypes.RECT()
        if not hwnd or not self._user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (0, 0, 0, 0)
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def cursor_pos(self) -> tuple[int, int]:
        point = wintypes.POINT()
        self._user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    # -------------------------------------------------------------- programs
    def _pid(self, hwnd: int) -> int:
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _exe_of(self, pid: int) -> str:
        if pid in self._exe_by_pid:
            return self._exe_by_pid[pid]
        path = ""
        handle = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            try:
                size = wintypes.DWORD(1024)
                buffer = ctypes.create_unicode_buffer(size.value)
                if self._kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    path = buffer.value
            finally:
                self._kernel32.CloseHandle(handle)
        if len(self._exe_by_pid) > 400:  # process ids are reused: do not remember them forever
            self._exe_by_pid.clear()
        self._exe_by_pid[pid] = path
        return path

    def _is_program_window(self, hwnd: int) -> bool:
        """Roughly the rule of the taskbar: visible, with a title, not a tool or helper window."""
        user32 = self._user32
        if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) == 0:
            return False
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not ex_style & WS_EX_APPWINDOW:
            if ex_style & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) or user32.GetWindow(hwnd, GW_OWNER):
                return False
        cloaked = wintypes.DWORD()
        if self._dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
            return False  # suspended store apps, windows on another virtual desktop
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, name, 256)
        return name.value not in NOT_PROGRAMS

    def list_windows(self) -> list[WindowInfo]:
        """The windows of the programs the user has open, front to back."""
        handles: list[int] = []

        def visit(hwnd, _lparam):  # noqa: ANN001, ANN202
            handles.append(hwnd)
            return True

        self._user32.EnumWindows(self._enum_type(visit), 0)
        primary = self._user32.MonitorFromPoint(wintypes.POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
        windows = []
        for hwnd in handles:
            pid = self._pid(hwnd)
            own = pid == self._own_pid
            if own and not self._is_lienzo_window(hwnd):
                continue  # Lienzo's widgets, bar and tray are not programs; its control panel is
            if not self._is_program_window(hwnd):
                continue
            title = ctypes.create_unicode_buffer(512)
            self._user32.GetWindowTextW(hwnd, title, 512)
            minimized = bool(self._user32.IsIconic(hwnd))
            maximized = (
                not minimized
                and bool(self._user32.IsZoomed(hwnd))
                and self._user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) == primary
            )
            exe = LIENZO_ICON if own else self._exe_of(pid)
            windows.append(WindowInfo(hwnd, title.value, exe, minimized, maximized))
        return windows

    def _is_lienzo_window(self, hwnd: int) -> bool:
        """One of Lienzo's own normal windows (the control panel), not a widget or a popup."""
        name = ctypes.create_unicode_buffer(256)
        self._user32.GetClassNameW(hwnd, name, 256)
        return name.value.startswith("Qt") and "Tool" not in name.value and "Popup" not in name.value

    def foreground_window(self) -> int:
        return self._user32.GetForegroundWindow() or 0

    def activate(self, hwnd: int) -> None:
        """Bring a window to the front, restoring it if it was minimised."""
        if self._user32.IsIconic(hwnd):
            self._user32.ShowWindowAsync(hwnd, SW_RESTORE)
        if not self._user32.SetForegroundWindow(hwnd):
            # Windows refuses when it thinks we are not the program in use; a tap on Alt convinces it.
            self.press_keys(VK_MENU)
            self._user32.SetForegroundWindow(hwnd)

    def minimize(self, hwnd: int) -> None:
        self._user32.ShowWindowAsync(hwnd, SW_MINIMIZE)

    def close_window(self, hwnd: int) -> None:
        """Ask the window to close, as its × would (it may ask to save first)."""
        self._user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    def press_keys(self, *keys: int) -> None:
        """Press the keys together and release them: ``press_keys(VK_LWIN)`` opens Start."""
        for key in keys:
            self._user32.keybd_event(key, 0, 0, None)
        for key in reversed(keys):
            self._user32.keybd_event(key, 0, KEYEVENTF_KEYUP, None)

    # -------------------------------------------------------------- settings
    def windows_shows_icons(self) -> bool:
        """What the user chose in "View > Show desktop icons" (True if unknown)."""
        import winreg

        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced")
            with key:
                value, _ = winreg.QueryValueEx(key, "HideIcons")
            return int(value) == 0
        except (OSError, ValueError, TypeError):
            return True

    # ----------------------------------------------------------------- events
    def watch_foreground(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` whenever another program's window comes to the front."""
        if self._hook:
            return

        def on_event(_hook, _event, _hwnd, _object, _child, _thread, _time) -> None:  # noqa: ANN001
            try:
                callback()
            except Exception:  # noqa: BLE001  (an exception must never travel back into Windows)
                pass

        self._hook_proc = self._hook_type(on_event)
        self._hook = self._user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, self._hook_proc, 0, 0,
            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
        )  # fmt: skip

    def unwatch_foreground(self) -> None:
        if self._hook:
            self._user32.UnhookWinEvent(self._hook)
        self._hook = None
        self._hook_proc = None

    def watch_window_changes(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` when a window is minimised, restored, maximised, moved, opened or closed.

        Only top-level windows count (not the many small parts inside them),
        and ``callback`` must be cheap: during a drag it is called often.
        """
        if self._window_hooks:
            return

        def on_event(_hook, _event, hwnd, id_object, id_child, _thread, _time) -> None:  # noqa: ANN001
            if id_object != OBJID_WINDOW or id_child != 0 or not hwnd:
                return
            try:
                callback()
            except Exception:  # noqa: BLE001  (an exception must never travel back into Windows)
                pass

        self._window_proc = self._hook_type(on_event)
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
        for first, last in (
            (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
            (EVENT_OBJECT_SHOW, EVENT_OBJECT_HIDE),
            (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE),
        ):
            hook = self._user32.SetWinEventHook(first, last, None, self._window_proc, 0, 0, flags)
            if hook:
                self._window_hooks.append(hook)

    def describe(self) -> str:
        version = sys.getwindowsversion()  # type: ignore[attr-defined]
        where = "Progman" if self.icons_in_progman else "WorkerW"
        return f"Windows {version.major}.{version.minor} compilación {version.build}; iconos en {where}; anfitrión {self.icons_host():#x}"


def make_desktop() -> NoDesktop | Win32Desktop:
    """The desktop of this machine. Never raises: without Windows (or on any failure) a harmless stand-in."""
    if sys.platform != "win32":
        return NoDesktop()
    try:
        return Win32Desktop()
    except Exception:  # noqa: BLE001
        return NoDesktop()
