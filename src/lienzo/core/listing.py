"""Read a folder's content (no Qt here, so it is easy to test)."""

from __future__ import annotations

import os
import shutil
import stat
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

_HIDDEN_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}


@dataclass(frozen=True)
class Entry:
    path: Path
    is_dir: bool
    size: int
    modified: datetime

    @property
    def name(self) -> str:
        return self.path.name


def _is_hidden(entry: os.DirEntry, st: os.stat_result) -> bool:
    if entry.name.startswith(".") or entry.name.lower() in _HIDDEN_NAMES:
        return True
    attrs = getattr(st, "st_file_attributes", 0)  # Windows only
    return bool(attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def list_folder(folder: Path, *, show_hidden: bool = False) -> list[Entry]:
    """Folders first, then files, both alphabetically (like Explorer)."""
    entries: list[Entry] = []
    with os.scandir(folder) as items:
        for item in items:
            try:
                st = item.stat(follow_symlinks=False)
                is_dir = item.is_dir()
            except OSError:
                continue
            if not show_hidden and _is_hidden(item, st):
                continue
            entries.append(Entry(Path(item.path), is_dir, 0 if is_dir else st.st_size, datetime.fromtimestamp(st.st_mtime)))
    return sorted(entries, key=lambda e: (not e.is_dir, e.name.lower()))


def _fold(text: str) -> str:
    """Lower-case without accents, so «cancion» finds «canción»."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def filter_entries(entries: list[Entry], text: str) -> list[Entry]:
    words = _fold(text).split()
    if not words:
        return list(entries)
    return [e for e in entries if all(word in _fold(e.name) for word in words)]


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}".replace(".", ",")
        value /= 1024
    return f"{size} B"


def drop_into(sources: list[Path], folder: Path) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Put dropped files into ``folder`` like Explorer does: move on the same
    drive, copy across drives. Never overwrites (adds « (1)» to the name).

    Returns (created paths, [(source, problem)]).
    """
    done: list[Path] = []
    failed: list[tuple[Path, str]] = []
    for source in sources:
        try:
            if source.parent.resolve() == folder.resolve():
                continue  # dropped where it already is
            if source.is_dir() and folder.resolve().is_relative_to(source.resolve()):
                failed.append((source, "no se puede meter una carpeta dentro de sí misma"))
                continue
            target = _free_name(folder / source.name, source.is_dir())
            if _same_drive(source, folder):
                shutil.move(str(source), str(target))
            elif source.is_dir():
                shutil.copytree(source, target)
            else:
                shutil.copy2(source, target)
            done.append(target)
        except OSError as exc:
            failed.append((source, exc.strerror or str(exc)))
    return done, failed


def _same_drive(a: Path, b: Path) -> bool:
    return os.path.splitdrive(str(a.resolve()))[0].lower() == os.path.splitdrive(str(b.resolve()))[0].lower()


def _free_name(path: Path, is_dir: bool) -> Path:
    candidate, counter = path, 1
    while candidate.exists():
        if is_dir:
            candidate = path.with_name(f"{path.name} ({counter})")
        else:
            candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        counter += 1
    return candidate


# ------------------------------------------------------------- create, rename
_FORBIDDEN = set('<>:"/\\|?*')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def name_problem(name: str) -> str | None:
    """Why ``name`` cannot be a file name on Windows, or ``None`` if it can."""
    stripped = name.strip()
    if not stripped or stripped in (".", ".."):
        return "el nombre está vacío"
    if any(ch in _FORBIDDEN or ord(ch) < 32 for ch in stripped):
        return 'un nombre no puede llevar \\ / : * ? " < > |'
    if stripped.rstrip(".") != stripped:
        return "un nombre no puede acabar en punto"
    if stripped.split(".")[0].lower() in _RESERVED:
        return "Windows reserva ese nombre"
    if len(stripped) > 200:
        return "el nombre es demasiado largo"
    return None


def new_folder(parent: Path, name: str = "Nueva carpeta") -> Path:
    target = _free_name(parent / name, True)
    target.mkdir()
    return target


def new_text_file(parent: Path, name: str = "Nuevo documento de texto.txt") -> Path:
    target = _free_name(parent / name, False)
    target.write_text("", encoding="utf-8")
    return target


def rename(path: Path, new_name: str) -> Path:
    """Rename keeping it in its folder. Raises ``ValueError`` with the reason, or ``OSError``."""
    new_name = new_name.strip()
    problem = name_problem(new_name)
    if problem:
        raise ValueError(problem)
    target = path.with_name(new_name)
    if target == path:
        return path
    if target.exists() and target.resolve() != path.resolve():  # a change of case alone is allowed
        raise ValueError(f"ya hay algo llamado «{new_name}»")
    path.rename(target)
    return target


def paste_into(sources: list[Path], folder: Path) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Paste copied files: always a copy (Explorer's Ctrl + V), never over an existing one."""
    done: list[Path] = []
    failed: list[tuple[Path, str]] = []
    for source in sources:
        try:
            target = _free_name(folder / source.name, source.is_dir())
            if source.is_dir():
                if folder.resolve().is_relative_to(source.resolve()):
                    failed.append((source, "no se puede copiar una carpeta dentro de sí misma"))
                    continue
                shutil.copytree(source, target)
            else:
                shutil.copy2(source, target)
            done.append(target)
        except OSError as exc:
            failed.append((source, exc.strerror or str(exc)))
    return done, failed
