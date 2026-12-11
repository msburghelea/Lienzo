"""Keyboard shortcuts for the whole system (Windows: RegisterHotKey).

Why Alt + Space did nothing before: a hotkey registered without a window
arrives as a *thread* message, and Qt hands those to native event filters as
``windows_dispatcher_MSG``, not ``windows_generic_MSG``. Both are accepted now.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication

log = logging.getLogger("lienzo")

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
VK_SPACE = 0x20
NONE = "ninguno"

# The shortcuts a user can choose: key -> (what the user reads, modifiers, virtual key)
HOTKEYS: dict[str, tuple[str, int, int]] = {
    "alt+espacio": ("Alt + Espacio", MOD_ALT, VK_SPACE),
    "ctrl+espacio": ("Ctrl + Espacio", MOD_CONTROL, VK_SPACE),
    "ctrl+alt+espacio": ("Ctrl + Alt + Espacio", MOD_CONTROL | MOD_ALT, VK_SPACE),
    "win+alt+espacio": ("Win + Alt + Espacio", MOD_WIN | MOD_ALT, VK_SPACE),
    "alt+q": ("Alt + Q", MOD_ALT, ord("Q")),
    "ctrl+alt+r": ("Ctrl + Alt + R", MOD_CONTROL | MOD_ALT, ord("R")),
    "ctrl+shift+espacio": ("Ctrl + Mayús + Espacio", MOD_CONTROL | MOD_SHIFT, VK_SPACE),
    NONE: ("Sin atajo", 0, 0),
}
EVENT_TYPES = (b"windows_generic_MSG", b"windows_dispatcher_MSG")


def hotkey_name(key: str) -> str:
    return HOTKEYS.get(key, HOTKEYS[NONE])[0]


def valid_hotkey(value: object, default: str) -> str:
    return value if isinstance(value, str) and value in HOTKEYS else default


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, manager: "HotkeyManager") -> None:
        super().__init__()
        self.manager = manager

    def nativeEventFilter(self, event_type, message):  # noqa: N802, ANN001, ANN201
        if bytes(event_type) in EVENT_TYPES and message:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and self.manager.fire(int(msg.wParam)):
                return True, 0
        return False, 0


class HotkeyManager:
    """Several named shortcuts; each can be changed or removed on its own."""

    BASE_ID = 0x4C50  # "LP"

    def __init__(self) -> None:
        self._ids: dict[str, int] = {}
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._filter: _Filter | None = None
        self._next = self.BASE_ID
        self.failed: set[str] = set()  # names whose shortcut another program holds

    def _user32(self):  # noqa: ANN202
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        return user32

    def set(self, name: str, key: str, callback: Callable[[], None]) -> bool:
        """Use ``key`` (one of HOTKEYS) for ``name``. False if Windows refused it (another program has it)."""
        self.remove(name)
        self.failed.discard(name)
        if key == NONE or key not in HOTKEYS:
            return True
        _, mods, vk = HOTKEYS[key]
        ident = self._next
        self._next += 1
        if not self._user32().RegisterHotKey(None, ident, mods | MOD_NOREPEAT, vk):
            log.warning("El atajo %s ya lo usa otro programa", hotkey_name(key))
            self.failed.add(name)
            return False
        if self._filter is None:
            self._filter = _Filter(self)
            QApplication.instance().installNativeEventFilter(self._filter)
        self._ids[name] = ident
        self._callbacks[ident] = callback
        log.info("Atajo %s registrado para %s", hotkey_name(key), name)
        return True

    def remove(self, name: str) -> None:
        ident = self._ids.pop(name, None)
        if ident is not None:
            self._user32().UnregisterHotKey(None, ident)
            self._callbacks.pop(ident, None)

    def fire(self, ident: int) -> bool:
        callback = self._callbacks.get(ident)
        if callback is None:
            return False
        callback()
        return True

    def clear(self) -> None:
        for name in list(self._ids):
            self.remove(name)
        if self._filter is not None:
            QApplication.instance().removeNativeEventFilter(self._filter)
            self._filter = None


def make_hotkeys() -> HotkeyManager | None:
    return HotkeyManager() if sys.platform == "win32" else None
