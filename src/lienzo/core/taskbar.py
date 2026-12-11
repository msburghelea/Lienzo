"""What the bar shows: pinned apps and open programs, merged like a taskbar.

Pure logic. The list of open windows comes from ``core.desktop``; here it is
matched against the pinned shortcuts and turned into the entries to draw, and
a click on an entry is turned into "launch", "bring to front" or "minimise".
"""

from __future__ import annotations

import ntpath
import re
from dataclasses import dataclass
from pathlib import Path

from .desktop import WindowInfo
from .shortcuts import LnkInfo, display_name, read_lnk

LAUNCH, ACTIVATE, MINIMIZE = "abrir", "traer", "minimizar"
FRIENDLY_NAMES = {
    "explorer": "Explorador de archivos",
    "applicationframehost": "Aplicación",
    "windowsterminal": "Terminal",
    "code": "Visual Studio Code",
    "msedge": "Microsoft Edge",
}


@dataclass(frozen=True)
class Entry:
    """One icon of the bar."""

    key: str  # stable identity while the program is open or pinned
    path: str  # what to launch, and where the icon comes from
    name: str
    pinned: bool
    windows: tuple[WindowInfo, ...] = ()

    @property
    def running(self) -> bool:
        return bool(self.windows)

    def tooltip(self) -> str:
        if len(self.windows) == 1 and self.windows[0].title:
            return self.windows[0].title
        if len(self.windows) > 1:
            return f"{self.name} · {len(self.windows)} ventanas"
        return self.name


def exe_key(path: str) -> str:
    """Two spellings of the same program path compare equal."""
    return ntpath.normcase(ntpath.normpath(path)) if path else ""


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def program_name(exe: str) -> str:
    """A readable name for a program we only know by its file: ``chrome.exe`` -> ``Chrome``."""
    stem = ntpath.splitext(ntpath.basename(exe))[0]
    if not stem:
        return "Programa"
    if exe.replace("\\", "/").lower().endswith("lienzo/data/icon.ico"):
        return "Lienzo"  # its own windows (the control panel)
    return FRIENDLY_NAMES.get(stem.lower(), stem[:1].upper() + stem[1:])


@dataclass(frozen=True)
class Pinned:
    path: str
    name: str
    target: str  # exe_key of the program it opens, "" if unknown
    hints: frozenset[str]  # other program names that mean "this is me" (see matches)

    def matches(self, window: WindowInfo) -> bool:
        """Is ``window`` the program this shortcut opens?

        Many shortcuts start a launcher that then starts the real program
        (Discord's ``Update.exe --processStart Discord.exe``), so besides the
        exact path we accept a program called like the shortcut, or named in
        its arguments.
        """
        if not window.exe:
            return False
        if self.target and exe_key(window.exe) == self.target:
            return True
        stem = _letters(ntpath.splitext(ntpath.basename(window.exe))[0])
        return bool(stem) and stem in self.hints


def describe_pinned(path: str, lnk: LnkInfo | None = None) -> Pinned:
    name = display_name(path)
    suffix = Path(path).suffix.lower()
    target, hints = "", {_letters(name)}
    if suffix == ".lnk":
        info = lnk if lnk is not None else read_lnk(path)
        expanded = ntpath.expandvars(info.target)
        if expanded.lower().endswith(".exe"):
            target = exe_key(expanded)
        hints.update(_letters(ntpath.splitext(word)[0]) for word in re.findall(r"[\w.\-]+\.exe", info.arguments, re.IGNORECASE))
    elif suffix == ".exe":
        target = exe_key(path)
    hints.discard("")
    return Pinned(path=path, name=name, target=target, hints=frozenset(hints))


def build_entries(pinned: list[Pinned], windows: list[WindowInfo], order: list[str]) -> list[Entry]:
    """Pinned apps first (with their windows), then the other open programs.

    ``order`` remembers in which order the other programs appeared, so their
    icons do not jump around when the focus changes. It is updated in place.
    """
    remaining = list(windows)
    entries: list[Entry] = []
    for item in pinned:
        mine = tuple(w for w in remaining if item.matches(w))
        remaining = [w for w in remaining if w not in mine]
        entries.append(Entry(key="pin:" + item.path, path=item.path, name=item.name, pinned=True, windows=mine))

    groups: dict[str, list[WindowInfo]] = {}
    for window in remaining:
        groups.setdefault(exe_key(window.exe) or f"hwnd:{window.hwnd}", []).append(window)
    order[:] = [key for key in order if key in groups] + [key for key in groups if key not in order]
    for key in order:
        group = groups[key]
        exe = group[0].exe
        name = program_name(exe) if exe else (group[0].title or "Programa")
        entries.append(Entry(key="exe:" + key, path=exe, name=name, pinned=False, windows=tuple(group)))
    return entries


def click_action(entry: Entry, foreground: int) -> tuple[str, int]:
    """What a click on ``entry`` does, given the window the user is working in.

    Not open: launch. Open and in front: minimise (or go to its next window).
    Open but behind: bring it to the front.
    """
    if not entry.windows:
        return LAUNCH, 0
    handles = sorted(w.hwnd for w in entry.windows)
    if foreground in handles:
        if len(handles) == 1:
            return MINIMIZE, foreground
        return ACTIVATE, handles[(handles.index(foreground) + 1) % len(handles)]
    return ACTIVATE, entry.windows[0].hwnd  # the list comes front to back: the one used last
