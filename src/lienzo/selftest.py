"""``Lienzo.exe --self-test``: check a packaged build without opening anything.

Exit code 0 = OK. Details on failure go to %TEMP%/lienzo-selftest.log.
"""

from __future__ import annotations

import sys
import tempfile
import traceback
from importlib import resources
from pathlib import Path

LOG = Path(tempfile.gettempdir()) / "lienzo-selftest.log"


def main() -> int:
    try:
        import psutil  # noqa: F401
        from PySide6 import QtNetwork, QtWidgets  # noqa: F401

        from .app import Lienzo  # noqa: F401

        data = resources.files("lienzo.data")
        for name in ("icon.png", "icon.ico", "fonts/SpaceGrotesk-Medium.ttf", "fonts/SpaceGrotesk-Bold.ttf"):
            if not (data / name).is_file():
                raise FileNotFoundError(name)
        from zoneinfo import ZoneInfo

        ZoneInfo("Asia/Tokyo")  # the world clock (tzdata inside the .exe)
        if sys.platform == "win32":
            from .core.peek_win32 import FolderFinder

            FolderFinder(list)._automation()  # the folder preview: comtypes and its UI Automation wrapper
    except Exception:
        LOG.write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    LOG.write_text("OK\n", encoding="utf-8")
    return 0
