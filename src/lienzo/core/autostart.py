"""Start Lienzo with Windows (HKCU\\...\\Run, no admin rights needed)."""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Lienzo"
STARTUP_FLAG = "--inicio"  # tells Lienzo it was launched at login: wait for the wallpaper to load


def launch_command() -> str:
    """The command Windows should run at login."""
    if getattr(sys, "frozen", False):  # the packaged .exe
        return f'"{sys.executable}" {STARTUP_FLAG}'
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # no console window
    interpreter = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{interpreter}" -m lienzo {STARTUP_FLAG}'


def is_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE)
            return True
    except OSError:
        return False


def set_enabled(enabled: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, VALUE)
            except FileNotFoundError:
                pass
