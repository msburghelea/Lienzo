"""Locate the user's special folders.

On Windows the Desktop is often redirected to OneDrive
(``C:\\Users\\X\\OneDrive\\Escritorio``), so building the path by hand is not
enough: we ask Windows for the real location.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_FOLDER_IDS = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "public_desktop": "{C4AA340D-F20F-4863-AFEF-F87EF2E6BA25}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
}
_FALLBACK_NAMES = {"desktop": "Desktop", "downloads": "Downloads", "documents": "Documents", "pictures": "Pictures"}


def _windows_known_folder(folder_id: str) -> Path | None:
    import ctypes
    from ctypes import wintypes
    from uuid import UUID

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", wintypes.BYTE * 8),
        ]

        def __init__(self, uuid_str: str) -> None:
            super().__init__()
            u = UUID(uuid_str)
            self.Data1, self.Data2, self.Data3 = u.fields[0], u.fields[1], u.fields[2]
            for i, byte in enumerate(u.bytes[8:]):
                self.Data4[i] = byte

    path_ptr = ctypes.c_wchar_p()
    shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
    hresult = shell32.SHGetKnownFolderPath(ctypes.byref(GUID(folder_id)), 0, None, ctypes.byref(path_ptr))
    try:
        if hresult != 0 or not path_ptr.value:
            return None
        return Path(path_ptr.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path_ptr)  # type: ignore[attr-defined]


def special_folder(name: str) -> Path:
    """Return the real path of 'desktop', 'downloads', 'documents' or 'public_desktop'."""
    if name not in _FOLDER_IDS:
        raise ValueError(f"Carpeta desconocida: {name}")
    if sys.platform == "win32":
        try:
            found = _windows_known_folder(_FOLDER_IDS[name])
            if found:
                return found
        except OSError:
            pass
    if name == "public_desktop":
        return Path(os.environ.get("PUBLIC", "C:/Users/Public")) / "Desktop"
    return Path.home() / _FALLBACK_NAMES[name]

