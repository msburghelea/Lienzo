"""Bring one of Lienzo's windows to the front, even when another program has the focus.

Windows only lets the program in use take the foreground. A menu opened from a
shortcut or a screen corner is not "in use" yet, so a plain ``activateWindow``
may fail: the window shows but gets no keyboard, or closes at once. The usual
way round it is to join the input of the program in front for a moment.
"""

from __future__ import annotations

import logging
import sys
import time

from PySide6.QtWidgets import QWidget

log = logging.getLogger("lienzo")
ASFW_ANY = -1


def bring_to_front(widget: QWidget) -> bool:
    """Show ``widget`` in front with the keyboard. True if Windows agreed (always True elsewhere)."""
    widget.raise_()
    widget.activateWindow()
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
        hwnd = int(widget.winId())
        foreground = user32.GetForegroundWindow()
        if foreground == hwnd:
            return True
        user32.AllowSetForegroundWindow(ASFW_ANY)
        ours = kernel32.GetCurrentThreadId()
        theirs = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        attached = bool(theirs and theirs != ours and user32.AttachThreadInput(ours, theirs, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(ours, theirs, False)
        if user32.GetForegroundWindow() != hwnd:
            user32.SwitchToThisWindow(hwnd, True)  # last resort
        ok = user32.GetForegroundWindow() == hwnd
        if not ok:
            log.info("Windows no ha dejado poner delante %s", type(widget).__name__)
        return ok
    except Exception:  # noqa: BLE001 - never worse than not trying
        log.exception("No se ha podido traer la ventana al frente")
        return False


class GraceMixin:
    """Ignore losing the focus for a moment after opening (Windows may bounce it while it lets us in)."""

    GRACE_S = 0.6

    def start_grace(self) -> None:
        self._opened_at = time.monotonic()

    def in_grace(self) -> bool:
        return time.monotonic() - getattr(self, "_opened_at", 0.0) < self.GRACE_S
