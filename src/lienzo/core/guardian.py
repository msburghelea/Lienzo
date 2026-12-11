"""A second, tiny process that gives Windows its taskbar and icons back if Lienzo dies.

Lienzo hides the Windows taskbar while it runs. If it is closed properly it
restores it itself; but if it crashes or is killed, nobody would. So Lienzo
starts this guardian, which does nothing but wait for Lienzo to end and then
restore everything. Restoring twice is harmless.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

FLAG = "--guardian"
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF
DETACHED_PROCESS, CREATE_NO_WINDOW = 0x00000008, 0x08000000


def command(pid: int) -> list[str]:
    """How to start the guardian for the Lienzo process ``pid``."""
    if getattr(sys, "frozen", False):  # the packaged .exe
        return [sys.executable, FLAG, str(pid)]
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # no console window
    interpreter = pythonw if pythonw.exists() else Path(sys.executable)
    return [str(interpreter), "-m", "lienzo", FLAG, str(pid)]


def start(pid: int) -> bool:
    """Launch the guardian. False (and nothing else) if it cannot be started."""
    if sys.platform != "win32":
        return False
    try:
        subprocess.Popen(command(pid), creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW, close_fds=True)  # noqa: S603
        return True
    except OSError:
        return False


def restore(desktop) -> None:  # noqa: ANN001
    """Put the Windows taskbar and icons back."""
    for hwnd in desktop.taskbar_windows():
        desktop.set_ghost(hwnd, False)
        desktop.show_window(hwnd, True)
    if desktop.windows_shows_icons():
        desktop.show_window(desktop.icons_view(), True)
    desktop.broadcast_taskbar_created()  # tray icons that were in Lienzo's bar go back to Windows


def wait_for_exit(pid: int) -> None:
    """Block until the process ``pid`` ends (returns at once if it is already gone)."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return
    try:
        kernel32.WaitForSingleObject(handle, INFINITE)
    finally:
        kernel32.CloseHandle(handle)


def main(argv: list[str]) -> int:
    """``lienzo --guardian <pid>``"""
    from .desktop import make_desktop

    try:
        pid = int(argv[0])
    except (IndexError, ValueError):
        return 2
    if sys.platform == "win32":
        wait_for_exit(pid)
    restore(make_desktop())
    return 0
