"""The Recycle Bin: send files to it, see what is in it, empty it.

On Windows this is the real Recycle Bin (SHFileOperation with undo, so the
files can be restored from Explorer). Elsewhere a folder stands in for it, so
the rest of Lienzo can be tested.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

FO_DELETE = 0x0003
FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 0x0004, 0x0010, 0x0040, 0x0400
SHERB_NOCONFIRMATION, SHERB_NOPROGRESSUI, SHERB_NOSOUND = 0x1, 0x2, 0x4
WINDOWS = sys.platform == "win32"  # tests turn this off: they never touch the real Recycle Bin


@dataclass(frozen=True)
class BinInfo:
    items: int
    size: int


def _fallback_bin() -> Path:
    return Path(os.environ.get("LIENZO_TRASH") or Path.home() / ".local" / "share" / "Trash" / "files")


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]  # fmt: skip


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


def recycle(paths: list[Path]) -> list[tuple[Path, str]]:
    """Send ``paths`` to the Recycle Bin. Returns the ones that could not go, with why."""
    paths = [Path(p) for p in paths if Path(p).exists()]
    if not paths:
        return []
    if WINDOWS:
        op = _SHFILEOPSTRUCTW()
        op.wFunc = FO_DELETE
        op.pFrom = "\0".join(str(p.resolve()) for p in paths) + "\0\0"  # double-null terminated list
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))  # type: ignore[attr-defined]
        if result != 0 or op.fAnyOperationsAborted:
            return [(p, "Windows no lo ha podido mandar a la papelera") for p in paths if p.exists()]
        return []
    failed = []
    target = _fallback_bin()
    target.mkdir(parents=True, exist_ok=True)
    for path in paths:
        try:
            destination = target / path.name
            counter = 1
            while destination.exists():
                destination = target / f"{path.stem} ({counter}){path.suffix}"
                counter += 1
            shutil.move(str(path), str(destination))
        except OSError as exc:
            failed.append((path, exc.strerror or str(exc)))
    return failed


def info() -> BinInfo | None:
    """How many things are in the Recycle Bin and how much they take. ``None`` if unknown."""
    if WINDOWS:
        query = _SHQUERYRBINFO()
        query.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(query)) != 0:  # type: ignore[attr-defined]
            return None
        return BinInfo(int(query.i64NumItems), int(query.i64Size))
    folder = _fallback_bin()
    if not folder.is_dir():
        return BinInfo(0, 0)
    items = list(folder.iterdir())
    size = 0
    for item in items:
        try:
            size += item.stat().st_size if item.is_file() else sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
        except OSError:
            pass
    return BinInfo(len(items), size)


def empty() -> bool:
    """Empty the Recycle Bin for good (the caller asks first)."""
    if WINDOWS:
        flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
        result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)  # type: ignore[attr-defined]
        return result in (0, -2147418113)  # S_OK, or E_UNEXPECTED when it was already empty
    folder = _fallback_bin()
    if folder.is_dir():
        for item in folder.iterdir():
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    return True


def open_bin() -> None:
    """Show the Recycle Bin in Explorer (to restore something)."""
    if WINDOWS:
        os.startfile("shell:RecycleBinFolder")  # type: ignore[attr-defined]  # noqa: S606
