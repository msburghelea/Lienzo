"""The Windows side of the folder preview.

* ``MouseWatcher`` puts a low-level mouse hook on its own thread. It only looks
  at button presses: when one is the preview gesture over an Explorer window
  or the Windows desktop (and not over Lienzo itself), it reports the point.
  Ctrl + click and Alt + click still reach Explorer as usual; the middle
  button is kept from Explorer there, because Windows 11 would open the folder
  in a new tab.
* ``folder_at`` then works out, on the Qt thread, which folder is under that
  point: UI Automation gives the name of the item, and the Shell gives the
  folder the Explorer window is showing (or the desktop folders).

Nothing here is imported on other systems; tests use fakes.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from .peek import DESKTOP_CLASSES, EXPLORER_CLASSES, LEFT, MIDDLE_BUTTON, matches, target_folder

log = logging.getLogger("lienzo")

WH_MOUSE_LL = 14
WM_QUIT = 0x0012
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_RBUTTONDOWN = 0x0204
VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
GA_ROOT = 2
LIST_ITEM = 50007  # UIA_ListItemControlTypeId

LRESULT = ctypes.c_ssize_t
_FUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
HOOKPROC = _FUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]  # fmt: skip


def _user32():
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    return user32


def root_window_at(user32, x: int, y: int) -> tuple[int, str, int]:
    """(top-level window, its class, its process) under a screen point."""
    hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
    root = user32.GetAncestor(hwnd, GA_ROOT) if hwnd else None
    if not root:
        return 0, "", 0
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(root, name, 64)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    return int(root), name.value, pid.value


class MouseWatcher:
    """Reports the preview gesture over Explorer or the desktop: ``on_gesture(x, y, hwnd, class)``.

    ``on_gesture`` is called on the hook's thread and must only hand the work over
    (emit a queued Qt signal): a slow hook makes the whole mouse stutter.
    """

    def __init__(self, gesture: Callable[[], str | None], on_gesture: Callable[[int, int, int, str], None],
                 on_press: Callable[[int, int], None] | None = None) -> None:  # fmt: skip
        self.gesture = gesture
        self.on_gesture = on_gesture
        self.on_press = on_press  # every other press, anywhere (also only to be handed over)
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._swallow_up = False
        self._own_pid = os.getpid()
        self._proc = HOOKPROC(self._hook)  # kept alive as long as the hook

    def start(self) -> bool:
        if self._thread is not None:
            return True
        self._thread = threading.Thread(target=self._run, name="lienzo-raton", daemon=True)
        self._thread.start()
        self._ready.wait(2)
        return self._thread_id != 0

    def stop(self) -> None:
        if self._thread is None:
            return
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)  # type: ignore[attr-defined]
        self._thread.join(1)
        self._thread = None
        self._thread_id = 0
        self._ready.clear()

    def _run(self) -> None:
        user32 = self._user32 = _user32()
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            log.warning("No se ha podido vigilar el ratón: la vista previa solo funcionará dentro de Lienzo")
            self._ready.set()
            return
        self._thread_id = kernel32.GetCurrentThreadId()
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(hook)

    def _hook(self, code: int, wparam: int, lparam: int) -> int:
        user32 = self._user32
        try:
            if code >= 0:
                if wparam == WM_MBUTTONUP and self._swallow_up:
                    self._swallow_up = False
                    return 1
                if wparam in (WM_LBUTTONDOWN, WM_MBUTTONDOWN, WM_RBUTTONDOWN):
                    info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    if wparam != WM_RBUTTONDOWN and self._check(user32, wparam, info):
                        if wparam == WM_MBUTTONDOWN:
                            self._swallow_up = True
                            return 1
                    elif self.on_press is not None:
                        self.on_press(info.pt.x, info.pt.y)
        except Exception:  # noqa: BLE001 - an error must never break the mouse of the whole system
            log.exception("Error en la vigilancia del ratón")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _check(self, user32, wparam: int, info: MSLLHOOKSTRUCT) -> bool:
        def down(key: int) -> bool:
            return bool(user32.GetAsyncKeyState(key) & 0x8000)

        button = LEFT if wparam == WM_LBUTTONDOWN else MIDDLE_BUTTON
        if not matches(self.gesture(), button, ctrl=down(VK_CONTROL), alt=down(VK_MENU), shift=down(VK_SHIFT)):
            return False
        root, cls, pid = root_window_at(user32, info.pt.x, info.pt.y)
        if not root or pid == self._own_pid or cls not in EXPLORER_CLASSES | DESKTOP_CLASSES:
            return False
        self.on_gesture(info.pt.x, info.pt.y, root, cls)
        return True


# ------------------------------------------------------------------ resolving
class FolderFinder:
    """Which folder is under a point of an Explorer window or the desktop. Qt thread only."""

    def __init__(self, desktop_folders: Callable[[], list[Path]]) -> None:
        self.desktop_folders = desktop_folders
        self._uia = None
        self._walker = None
        self._point = None
        self._shell = None

    def _automation(self):
        if self._uia is None:
            import comtypes.client  # noqa: PLC0415 - Windows only, loaded when first needed

            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as uia  # noqa: PLC0415

            self._uia = comtypes.client.CreateObject(uia.CUIAutomation._reg_clsid_, interface=uia.IUIAutomation)
            self._walker = self._uia.ControlViewWalker
            self._point = uia.tagPOINT
        return self._uia

    def item_name(self, x: int, y: int) -> str | None:
        """Name of the list item (file or folder icon) under the point, if any."""
        uia = self._automation()
        element = uia.ElementFromPoint(self._point(x, y))
        for _ in range(6):
            if not element:
                return None
            if element.CurrentControlType == LIST_ITEM:
                return element.CurrentName or None
            element = self._walker.GetParentElement(element)
        return None

    def explorer_folders(self, hwnd: int) -> list[tuple[Path, str, str | None]]:
        """(folder shown, focused item's name, focused item's path if it is a folder) for each tab of a window."""
        if self._shell is None:
            import comtypes.client  # noqa: PLC0415

            self._shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
        found = []
        windows = self._shell.Windows()
        for index in range(windows.Count):
            try:
                window = windows.Item(index)
                if window is None or int(window.HWND) != hwnd:
                    continue
                document = window.Document
                folder = Path(document.Folder.Self.Path)
                focused = document.FocusedItem
                name = focused.Name if focused is not None else ""
                path = focused.Path if focused is not None and focused.IsFolder else None
                found.append((folder, name, path))
            except Exception:  # noqa: BLE001 - a window closing or not a folder view
                continue
        return found

    def folder_at(self, x: int, y: int, hwnd: int, cls: str) -> Path | None:
        try:
            name = self.item_name(x, y)
        except Exception:  # noqa: BLE001
            log.exception("UI Automation no responde")
            return None
        if not name:
            return None
        if cls in DESKTOP_CLASSES:
            return target_folder(name, self.desktop_folders())
        try:
            tabs = self.explorer_folders(hwnd)
        except Exception:  # noqa: BLE001
            log.exception("No se ha podido preguntar al Explorador qué carpeta muestra")
            return None
        for _folder, focused_name, focused_path in tabs:
            if focused_path and focused_name == name and Path(focused_path).is_dir():
                return Path(focused_path)  # covers names Windows translates, like "Documentos"
        return target_folder(name, [folder for folder, _, _ in tabs])


def make_mouse_watcher(gesture: Callable[[], str | None], on_gesture: Callable[[int, int, int, str], None],
                       on_press: Callable[[int, int], None] | None = None) -> MouseWatcher | None:  # fmt: skip
    if sys.platform != "win32":
        return None
    try:
        import comtypes  # noqa: F401, PLC0415
    except ImportError:
        log.warning("Falta comtypes: la vista previa solo funcionará dentro de Lienzo (pip install comtypes)")
        return None
    return MouseWatcher(gesture, on_gesture, on_press)
