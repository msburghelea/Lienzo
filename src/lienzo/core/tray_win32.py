"""Lienzo's own notification area on Windows.

How it works (the same idea as RetroBar and other taskbar replacements):

1. Lienzo creates an invisible window of class ``Shell_TrayWnd`` and keeps it
   in the "always on top" band, so that it is the first one Windows finds.
2. It tells every program "the taskbar was (re)created" (``TaskbarCreated``):
   each one adds its icon again, now to Lienzo.
3. Clicks on an icon in Lienzo's bar are posted to the program exactly as the
   Windows taskbar would post them.
4. Questions that are not about icons (``SHAppBarMessage``: where is the
   taskbar, is it set to hide...) are passed on to the real taskbar.
5. On exit the window is destroyed and ``TaskbarCreated`` is sent again, so
   every icon goes back to the Windows taskbar.

Nothing here can be tested away from Windows; the decoding is in ``tray.py``.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from ctypes import wintypes
from dataclasses import replace
from typing import Callable

from .tray import (
    COPYDATA_APPBAR,
    COPYDATA_ICON_RECT,
    COPYDATA_NOTIFY,
    TrayIcon,
    TrayModel,
    click_messages,
    message_key,
    parse_icon_rect_request,
    parse_notify,
)

log = logging.getLogger("lienzo")

WM_COPYDATA = 0x004A
WS_POPUP = 0x80000000
WS_EX_TOOLWINDOW, WS_EX_TOPMOST = 0x00000080, 0x00000008
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
HWND_BROADCAST = 0xFFFF
SMTO_ABORTIFHUNG = 0x0002
CLASS_NAME = "Shell_TrayWnd"
REANNOUNCE_SECONDS = 4.0
MAX_ANNOUNCES = 60  # an hour of Explorer fighting back every minute; after that, stop bothering programs

LRESULT = ctypes.c_ssize_t
_FUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)  # so the module can be imported (not used) elsewhere
WNDPROC = _FUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class COPYDATASTRUCT(ctypes.Structure):
    _fields_ = [("dwData", ctypes.c_size_t), ("cbData", wintypes.DWORD), ("lpData", ctypes.c_void_p)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


def broadcast_taskbar_created() -> None:
    """Ask every program to add its tray icon again (to whichever ``Shell_TrayWnd`` comes first)."""
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.SendNotifyMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    message = user32.RegisterWindowMessageW("TaskbarCreated")
    if message:
        user32.SendNotifyMessageW(HWND_BROADCAST, message, 0, 0)


class Win32TrayHost:
    """Receives the tray icons of every program while Lienzo runs."""

    def __init__(self) -> None:
        self.on_change: Callable[[], None] = lambda: None
        self.anchor: tuple[int, int, int, int] = (0, 0, 0, 0)  # where the tray button is (physical pixels)
        self.hwnd = 0
        self.model = TrayModel(release=self._destroy_icon)
        self._user32 = user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        hwnd = wintypes.HWND
        user32.DefWindowProcW.argtypes = [hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        user32.CreateWindowExW.restype = hwnd
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            hwnd, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]  # fmt: skip
        user32.DestroyWindow.argtypes = [hwnd]
        user32.SetWindowPos.argtypes = [hwnd, hwnd, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.FindWindowW.restype = hwnd
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowExW.restype = hwnd
        user32.FindWindowExW.argtypes = [hwnd, hwnd, wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.IsWindow.argtypes = [hwnd]
        user32.PostMessageW.argtypes = [hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageTimeoutW.argtypes = [
            hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)
        ]
        user32.SendMessageTimeoutW.restype = LRESULT
        user32.GetWindowThreadProcessId.argtypes = [hwnd, ctypes.POINTER(wintypes.DWORD)]
        user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
        user32.CopyIcon.argtypes = [wintypes.HICON]
        user32.CopyIcon.restype = wintypes.HICON
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        self._instance = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._window_proc)  # kept alive: Windows holds a raw pointer to it
        self._own_pid = os.getpid()
        self._displaced = 0  # how often another window got in front of ours
        self._announces = 0
        self._last_announce = 0.0

    # ------------------------------------------------------------- life cycle
    def start(self) -> bool:
        wndclass = WNDCLASSW()
        wndclass.lpfnWndProc = self._proc
        wndclass.hInstance = self._instance
        wndclass.lpszClassName = CLASS_NAME
        if not self._user32.RegisterClassW(ctypes.byref(wndclass)):
            log.warning("No se ha podido registrar la clase de la bandeja")
            return False
        self.hwnd = self._user32.CreateWindowExW(
            WS_EX_TOOLWINDOW | WS_EX_TOPMOST, CLASS_NAME, "", WS_POPUP, 0, 0, 0, 0, None, None, self._instance, None
        ) or 0
        if not self.hwnd:
            log.warning("No se ha podido crear la ventana de la bandeja")
            self._user32.UnregisterClassW(CLASS_NAME, self._instance)
            return False
        for _ in range(5):  # be the first Shell_TrayWnd before asking the programs to look for one
            self._raise()
            if self.is_first():
                break
        self._announce()
        log.info("Bandeja propia activa (primera: %s): los programas vuelven a registrar sus iconos", self.is_first())
        return True

    def stop(self) -> None:
        if not self.hwnd:
            return
        self._user32.DestroyWindow(self.hwnd)
        self._user32.UnregisterClassW(CLASS_NAME, self._instance)
        self.hwnd = 0
        self.model.clear()
        broadcast_taskbar_created()  # every icon goes back to the Windows taskbar
        log.info("Bandeja propia cerrada: los iconos vuelven a la barra de Windows")

    def is_first(self) -> bool:
        return bool(self.hwnd) and self._user32.FindWindowW(CLASS_NAME, None) == self.hwnd

    def _raise(self) -> None:
        self._user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _announce(self) -> None:
        self._announces += 1
        self._last_announce = time.monotonic()
        broadcast_taskbar_created()

    def keep_on_top(self) -> None:
        """Make sure our window is still the first ``Shell_TrayWnd`` Windows finds.

        Explorer puts its own taskbar back on top now and then. Icons added or
        changed in that moment go to Explorer, so after putting ours back in
        front the programs are asked again (not more than every few seconds).
        """
        if not self.hwnd or self.is_first():
            return
        self._displaced += 1
        self._raise()
        if self._displaced in (1, 10, 100, 1000):
            log.info("La barra de Windows se ha puesto delante de la bandeja de Lienzo (%d veces)", self._displaced)
        if time.monotonic() - self._last_announce >= REANNOUNCE_SECONDS and self._announces < MAX_ANNOUNCES:
            self._announce()

    def tidy(self) -> None:
        """Forget icons whose program closed without removing them."""
        if self.model.remove_dead(lambda hwnd: bool(self._user32.IsWindow(hwnd))):
            self.on_change()

    # ----------------------------------------------------------------- icons
    def icons(self) -> list[TrayIcon]:
        return self.model.visible()

    def click(self, icon: TrayIcon, button: str, x: int, y: int) -> None:
        current = self.model.find(icon.key)
        if current is None or not current.callback:
            return
        if not self._user32.IsWindow(current.hwnd):
            self.tidy()
            return
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(current.hwnd, ctypes.byref(pid))
        self._user32.AllowSetForegroundWindow(pid.value)  # so its menu or window can come to the front
        for wparam, lparam in click_messages(current, button, x, y):
            self._user32.PostMessageW(current.hwnd, current.callback, wparam, lparam)

    def _destroy_icon(self, handle: int) -> None:
        if handle:
            self._user32.DestroyIcon(handle)

    # -------------------------------------------------------------- messages
    def _window_proc(self, hwnd, message, wparam, lparam):  # noqa: ANN001, ANN202
        try:
            if message == WM_COPYDATA and lparam:
                return self._on_copydata(hwnd, wparam, lparam)
        except Exception:  # noqa: BLE001  (an exception must never travel back into Windows)
            log.exception("Error atendiendo un mensaje de la bandeja")
            return 0
        return self._user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _on_copydata(self, hwnd, wparam, lparam) -> int:  # noqa: ANN001
        data = COPYDATASTRUCT.from_address(lparam)
        if data.dwData == COPYDATA_NOTIFY:
            raw = ctypes.string_at(data.lpData, data.cbData) if data.lpData and data.cbData else b""
            message = parse_notify(raw)
            if message is None:
                return 0
            if message.hicon:  # the program may destroy its icon at any time: keep our own copy
                message = replace(message, hicon=self._user32.CopyIcon(message.hicon) or 0)
            accepted = self.model.apply(message)
            kept = self.model.find(message_key(message))
            if message.hicon and (kept is None or kept.hicon != message.hicon):
                self._destroy_icon(message.hicon)  # our copy was not kept
            self.on_change()
            return 1 if accepted else 0
        if data.dwData == COPYDATA_ICON_RECT:
            raw = ctypes.string_at(data.lpData, data.cbData) if data.lpData and data.cbData else b""
            request = parse_icon_rect_request(raw)
            if request is None:
                return 0
            left, top, width, height = self.anchor
            x, y = (left, top) if request[0] == 1 else (left + width, top + height)
            return ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        if data.dwData == COPYDATA_APPBAR:
            return self._forward(wparam, lparam)
        return 0

    def _forward(self, wparam, lparam) -> int:  # noqa: ANN001
        """Pass an appbar question on to the real taskbar of Explorer."""
        target = 0
        current = 0
        for _ in range(16):
            current = self._user32.FindWindowExW(None, current, CLASS_NAME, None) or 0
            if not current:
                break
            pid = wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(current, ctypes.byref(pid))
            if pid.value != self._own_pid:
                target = current
                break
        if not target:
            return 0
        result = ctypes.c_size_t(0)
        self._user32.SendMessageTimeoutW(target, WM_COPYDATA, wparam, lparam, SMTO_ABORTIFHUNG, 1000, ctypes.byref(result))
        return result.value


def make_tray_host() -> Win32TrayHost | None:
    """The tray host of this machine, or ``None`` away from Windows or if it cannot be built."""
    if sys.platform != "win32":
        return None
    try:
        return Win32TrayHost()
    except Exception:  # noqa: BLE001
        log.exception("No se ha podido preparar la bandeja propia")
        return None
