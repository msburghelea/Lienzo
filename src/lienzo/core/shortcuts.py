"""What the dock launches: shortcuts, programs, folders and files."""

from __future__ import annotations

import configparser
import ntpath
import os
import re
import stat
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SHORTCUT_SUFFIXES = (".lnk", ".url")
MAX_DEFAULT_ITEMS = 9
_COPY_SUFFIX = re.compile(r"\s*-\s*(acceso directo|shortcut)(\s*\(\d+\))?$", re.IGNORECASE)


def display_name(path: str | Path) -> str:
    """``"Discord - Acceso directo.lnk"`` -> ``"Discord"``."""
    full = re.split(r"[\\/]", str(path).rstrip("\\/"))[-1]  # also splits Windows paths when run elsewhere
    stem, suffix = ntpath.splitext(full)
    name = stem if suffix.lower() in (*SHORTCUT_SUFFIXES, ".exe") else full
    return _COPY_SUFFIX.sub("", name).strip() or full


def initials(name: str) -> str:
    """One or two letters to show when there is no icon: ``"League of Legends"`` -> ``"LL"``."""
    words = [w for w in re.split(r"[\s\-_.]+", name) if w and w[0].isalnum()]
    small = {"of", "the", "de", "del", "la", "el", "y", "and"}
    main = [w for w in words if w.lower() not in small] or words
    if not main:
        return "?"
    if len(main) == 1:
        return main[0][:2].capitalize() if len(main[0]) > 1 else main[0].upper()
    return (main[0][0] + main[1][0]).upper()


def desktop_shortcuts(folders: list[Path], limit: int = MAX_DEFAULT_ITEMS) -> list[str]:
    """The shortcuts found on the desktop, to fill the dock the first time."""
    found: dict[str, str] = {}
    for folder in folders:
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if entry.suffix.lower() in SHORTCUT_SUFFIXES and entry.is_file():
                found.setdefault(display_name(entry).lower(), str(entry))
    return [found[key] for key in sorted(found)][:limit]


def desktop_items(folders: list[Path]) -> list[str]:
    """Everything the Windows desktop shows: folders first, then the rest, by name.

    Hidden and system files (``desktop.ini``) are left out, and an item present
    in both the user's and the public desktop is listed once.
    """
    found: dict[str, tuple[bool, str]] = {}
    for folder in folders:
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
                is_dir = entry.is_dir()
            except OSError:
                continue
            attributes = getattr(info, "st_file_attributes", 0)  # Windows only
            hidden = attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)
            if hidden or entry.name.startswith(".") or entry.name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            found.setdefault(display_name(entry.path).lower(), (is_dir, entry.path))
    ordered = sorted(found.items(), key=lambda item: (not item[1][0], item[0]))
    return [path for _, (_, path) in ordered]


def url_icon_file(path: str | Path) -> str | None:
    """The ``IconFile`` of an Internet shortcut (how Steam games carry their icon)."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        parser.read_string(text)
        icon = parser.get("InternetShortcut", "IconFile", fallback="").strip()
    except (OSError, configparser.Error):
        return None
    return icon or None


@dataclass(frozen=True)
class LnkInfo:
    target: str = ""
    icon: str = ""  # IconLocation: an .ico, or an .exe/.dll that holds the icon
    icon_index: int = 0
    arguments: str = ""


_HAS_ID_LIST, _HAS_LINK_INFO, _IS_UNICODE = 0x01, 0x02, 0x80
_STRING_FLAGS = (0x04, 0x08, 0x10, 0x20, 0x40)  # name, relative path, working dir, arguments, icon


def _c_string(data: bytes, start: int, *, wide: bool) -> str:
    if wide:
        end = start
        while end + 1 < len(data) and data[end : end + 2] != b"\0\0":
            end += 2
        return data[start:end].decode("utf-16-le", errors="replace")
    end = data.find(b"\0", start)
    return data[start : end if end != -1 else len(data)].decode("latin-1", errors="replace")


def read_lnk(path: str | Path) -> LnkInfo:
    """Target and icon of a Windows shortcut, read straight from the file ([MS-SHLLINK]).

    Only the parts needed are parsed, so there is no dependency on pywin32.
    Anything unreadable gives an empty ``LnkInfo``.
    """
    try:
        data = Path(path).read_bytes()
    except OSError:
        return LnkInfo()
    if len(data) < 0x4C or struct.unpack_from("<I", data, 0)[0] != 0x4C:
        return LnkInfo()
    try:
        flags = struct.unpack_from("<I", data, 0x14)[0]
        icon_index = struct.unpack_from("<i", data, 0x38)[0]
        pos = 0x4C
        if flags & _HAS_ID_LIST:
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        target = ""
        if flags & _HAS_LINK_INFO:
            info_size, header_size, info_flags = struct.unpack_from("<III", data, pos)
            local_offset, _, suffix_offset = struct.unpack_from("<III", data, pos + 16)
            if info_flags & 0x01:  # VolumeIDAndLocalBasePath
                if header_size >= 0x24:
                    target = _c_string(data, pos + struct.unpack_from("<I", data, pos + 28)[0], wide=True)
                else:
                    target = _c_string(data, pos + local_offset, wide=False) + _c_string(data, pos + suffix_offset, wide=False)
            pos += info_size
        wide = bool(flags & _IS_UNICODE)
        strings: list[str] = []
        for flag in _STRING_FLAGS:
            if not flags & flag:
                strings.append("")
                continue
            count = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            size = count * 2 if wide else count
            strings.append(data[pos : pos + size].decode("utf-16-le" if wide else "latin-1", errors="replace"))
            pos += size
    except struct.error:
        return LnkInfo()  # truncated or unusual file
    return LnkInfo(target=target or strings[1], icon=strings[4], icon_index=icon_index, arguments=strings[3])


def icon_sources(path: str | Path) -> list[str]:
    """Files to try, in order, to get the picture of a dock item.

    A shortcut often carries its own icon (League of Legends launches the Riot
    client but shows its own logo), so that goes first; then the program it
    opens; finally the item itself, which is what Windows would show.
    """
    path = str(path)
    suffix = Path(path).suffix.lower()
    sources: list[str] = []
    if suffix == ".url":
        icon = url_icon_file(path)
        if icon:
            sources.append(ntpath.expandvars(icon))
    elif suffix == ".lnk":
        info = read_lnk(path)
        icon = ntpath.expandvars(info.icon)
        # index 0 of a program is the icon Windows gives us for that file; any other
        # index needs the shortcut itself to resolve it
        if icon and (icon.lower().endswith(".ico") or info.icon_index == 0):
            sources.append(icon)
        elif not icon and info.target:
            sources.append(ntpath.expandvars(info.target))
    sources.append(path)
    return sources


def launch(path: str) -> None:
    """Open ``path`` as a double click would. Raises ``OSError`` if it cannot."""
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606
    else:  # development on Linux/macOS
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, path])  # noqa: S603
