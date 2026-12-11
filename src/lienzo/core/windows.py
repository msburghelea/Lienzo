"""Which windows are covering the desktop right now (Windows only).

Lienzo reads the colours of the background from a screenshot, because that is
the only thing that works with animated wallpapers. A screenshot also contains
whatever windows are open, so we ask Windows where they are and leave those
zones out.
"""

from __future__ import annotations

import os
import sys

from .geometry import Rect

# The desktop itself and the taskbar are not "windows covering the desktop".
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x00000020  # click-through overlays (NVIDIA, Discord...) are invisible
_DWMWA_CLOAKED = 14


def visible_window_rects() -> list[Rect]:
    """Rectangles (physical pixels) of the visible windows of other programs.

    Returns an empty list on other systems or if anything goes wrong: failing
    here must never stop the app.
    """
    if sys.platform != "win32":
        return []
    try:
        return _enumerate()
    except Exception:  # noqa: BLE001  (ctypes can fail in many ways; none matters here)
        return []


def _enumerate() -> list[Rect]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    dwmapi = ctypes.windll.dwmapi  # type: ignore[attr-defined]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    own_pid = os.getpid()
    rects: list[Rect] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _lparam):  # noqa: ANN001
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own_pid:
            return True
        if user32.GetWindowLongW(hwnd, _GWL_EXSTYLE) & _WS_EX_TRANSPARENT:
            return True
        cloaked = wintypes.DWORD()
        result = dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if result == 0 and cloaked.value:
            return True  # exists but is not drawn (suspended store apps, other virtual desktops)
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, name, 256)
        if name.value in _SHELL_CLASSES:
            return True
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width > 0 and height > 0:
            rects.append((rect.left, rect.top, width, height))
        return True

    user32.EnumWindows(visit, 0)
    return rects


def covers(rects: list[Rect], x: float, y: float) -> bool:
    return any(rx <= x < rx + rw and ry <= y < ry + rh for rx, ry, rw, rh in rects)


def coverage(rects: list[Rect], area: Rect, *, cols: int = 48, rows: int = 27) -> float:
    """Share of ``area`` (0-1) hidden behind ``rects``, measured on a grid of points."""
    if not rects:
        return 0.0
    ax, ay, aw, ah = area
    hidden = 0
    for row in range(rows):
        y = ay + (row + 0.5) * ah / rows
        for col in range(cols):
            if covers(rects, ax + (col + 0.5) * aw / cols, y):
                hidden += 1
    return hidden / (cols * rows)
