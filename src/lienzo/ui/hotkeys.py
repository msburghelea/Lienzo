"""Keyboard shortcuts for the whole system (Windows: RegisterHotKey).

The shortcuts live on a thread of their own with its own message loop: the
hotkey messages never depend on how Qt's event loop hands over thread
messages (that is what kept Alt + Space from opening anything). When one is
pressed, the thread emits a queued Qt signal and the callback runs on the Qt
thread.

If the shortcut wanted is taken by another program, the menu falls back to the
next free one (``FALLBACKS``), so it is never left without a shortcut.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import threading
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QObject, Qt, Signal

log = logging.getLogger("lienzo")

WM_HOTKEY, WM_QUIT, WM_APP = 0x0312, 0x0012, 0x8000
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
# What to try, in order, when the shortcut chosen is taken by another program
FALLBACKS: dict[str, tuple[str, ...]] = {
    "buscar": ("alt+espacio", "win+alt+espacio", "ctrl+shift+espacio", "alt+q"),
    "rueda": ("ctrl+alt+espacio", "win+alt+espacio", "alt+q", "ctrl+alt+r"),
}


def hotkey_name(key: str) -> str:
    return HOTKEYS.get(key, HOTKEYS[NONE])[0]


def valid_hotkey(value: object, default: str) -> str:
    return value if isinstance(value, str) and value in HOTKEYS else default


class _Bridge(QObject):
    pressed = Signal(str)


class HotkeyManager:
    """Several named shortcuts; each can be changed or removed on its own."""

    BASE_ID = 0x4C50  # "LP"

    def __init__(self, register: Callable[[int, int, int], bool] | None = None,
                 unregister: Callable[[int], None] | None = None) -> None:  # fmt: skip
        # ``register``/``unregister`` replace the Windows calls in tests
        self._register_fn = register
        self._unregister_fn = unregister
        self._ids: dict[str, int] = {}
        self._keys: dict[str, str] = {}  # name -> the key that really got registered
        self._callbacks: dict[str, Callable[[], None]] = {}
        self._next = self.BASE_ID
        self.failed: set[str] = set()  # names left without a shortcut
        self._bridge = _Bridge()
        self._bridge.pressed.connect(self._fire, Qt.QueuedConnection)
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._jobs: queue.Queue = queue.Queue()
        if register is None:
            self._start_thread()

    # ------------------------------------------------------------ the thread
    def _start_thread(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="lienzo-atajos", daemon=True)
        self._thread.start()
        self._ready.wait(2)

    def _loop(self) -> None:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()  # type: ignore[attr-defined]
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # creates the message queue of this thread
        self._ready.set()
        names: dict[int, str] = {}
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                name = names.get(int(msg.wParam))
                if name:
                    self._bridge.pressed.emit(name)
            elif msg.message == WM_APP:
                while not self._jobs.empty():
                    job, args, done = self._jobs.get()
                    if job == "registrar":
                        ident, mods, vk, name = args
                        done["ok"] = bool(user32.RegisterHotKey(None, ident, mods | MOD_NOREPEAT, vk))
                        if done["ok"]:
                            names[ident] = name
                    elif job == "quitar":
                        user32.UnregisterHotKey(None, args)
                        names.pop(args, None)
                    done["event"].set()
        for ident in list(names):
            user32.UnregisterHotKey(None, ident)

    def _call(self, job: str, args) -> bool:  # noqa: ANN001
        done = {"event": threading.Event(), "ok": False}
        self._jobs.put((job, args, done))
        ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_APP, 0, 0)  # type: ignore[attr-defined]
        done["event"].wait(2)
        return done["ok"]

    def _register(self, ident: int, mods: int, vk: int, name: str) -> bool:
        if self._register_fn is not None:
            return self._register_fn(ident, mods, vk)
        return self._call("registrar", (ident, mods, vk, name))

    def _unregister(self, ident: int) -> None:
        if self._unregister_fn is not None:
            self._unregister_fn(ident)
        elif self._thread_id:
            self._call("quitar", ident)

    # --------------------------------------------------------------- the API
    def set(self, name: str, key: str, callback: Callable[[], None], *, fallback: bool = False) -> bool:
        """Use ``key`` for ``name``. With ``fallback``, if it is taken, the first free one of FALLBACKS.

        False if no shortcut could be had. ``active(name)`` says which one is in use.
        """
        self.remove(name)
        self.failed.discard(name)
        self._callbacks[name] = callback
        if key == NONE or key not in HOTKEYS:
            return True
        candidates = [key, *[k for k in FALLBACKS.get(name, ()) if k != key]] if fallback else [key]
        for candidate in candidates:
            if candidate in self._keys.values():
                continue  # Lienzo already uses it for something else
            _, mods, vk = HOTKEYS[candidate]
            ident = self._next
            self._next += 1
            if self._register(ident, mods, vk, name):
                self._ids[name], self._keys[name] = ident, candidate
                if candidate != key:
                    log.warning("%s ya lo usa otro programa: %s usa %s", hotkey_name(key), name, hotkey_name(candidate))
                else:
                    log.info("Atajo %s registrado para %s", hotkey_name(candidate), name)
                return True
            log.warning("El atajo %s ya lo usa otro programa", hotkey_name(candidate))
        self.failed.add(name)
        return False

    def active(self, name: str) -> str | None:
        """The key really in use for ``name`` (it may be a fallback), or None."""
        return self._keys.get(name)

    def remove(self, name: str) -> None:
        ident = self._ids.pop(name, None)
        self._keys.pop(name, None)
        if ident is not None:
            self._unregister(ident)

    def _fire(self, name: str) -> None:
        callback = self._callbacks.get(name)
        log.info("Atajo pulsado: %s", name)
        if callback is not None:
            try:
                callback()
            except Exception:  # noqa: BLE001 - a shortcut must never take Lienzo down
                log.exception("Error al atender el atajo %s", name)

    def clear(self) -> None:
        for name in list(self._ids):
            self.remove(name)
        if self._thread is not None and self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)  # type: ignore[attr-defined]
            self._thread.join(1)
            self._thread = None


def make_hotkeys() -> HotkeyManager | None:
    return HotkeyManager() if sys.platform == "win32" else None
