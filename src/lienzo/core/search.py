"""Quick search (Alt + Space): find a program, a shortcut or a file of the desktop, by a few letters.

Also does small sums ("12*7") and offers to search the web.
"""

from __future__ import annotations

import ast
import operator
import os
import sys
import unicodedata
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from .shortcuts import display_name

PROGRAM, FILE, FOLDER, WEB, RESULT = "programa", "archivo", "carpeta", "web", "resultado"
LAUNCHABLE = (".lnk", ".url", ".exe", ".appref-ms")
SKIP_WORDS = ("uninstall", "desinstalar", "readme", "léame", "help", "ayuda", "license", "licencia")
WEB_SEARCH = "https://www.google.com/search?q="


@dataclass(frozen=True)
class SearchItem:
    name: str
    path: str
    kind: str
    folder: str = ""  # where it lives, to tell two "Steam" apart

    @property
    def key(self) -> str:
        return fold(self.name)


def fold(text: str) -> str:
    """Lower case, no accents: what the comparison uses."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def start_menu_folders() -> list[Path]:
    if sys.platform != "win32":
        return []
    folders = []
    for variable in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(variable)
        if base:
            folders.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return folders


def build_index(program_folders: list[Path], other_folders: list[Path], extra: list[str] | None = None) -> list[SearchItem]:
    """Programs from the Start menu folders (recursively) and everything in ``other_folders`` (the desktop)."""
    items: dict[str, SearchItem] = {}
    for folder in program_folders:
        if not folder.is_dir():
            continue
        for path in folder.rglob("*"):
            if path.suffix.lower() not in LAUNCHABLE or not path.is_file():
                continue
            name = display_name(path)
            if any(word in fold(name) for word in SKIP_WORDS):
                continue
            items.setdefault(fold(name), SearchItem(name, str(path), PROGRAM, path.parent.name))
    for folder in other_folders:
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            if path.name.startswith(".") or path.name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            kind = FOLDER if path.is_dir() else PROGRAM if path.suffix.lower() in LAUNCHABLE else FILE
            items.setdefault(fold(display_name(path)) + ("" if kind == PROGRAM else "\0" + kind),
                             SearchItem(display_name(path), str(path), kind, folder.name))  # fmt: skip
    for path in extra or []:
        name = display_name(path)
        items.setdefault(fold(name), SearchItem(name, str(path), PROGRAM, Path(path).parent.name))
    return sorted(items.values(), key=lambda item: item.key)


def score(item: SearchItem, words: list[str]) -> int:
    """How well ``item`` matches; 0 means it does not. Starts of words count most."""
    name = item.key
    parts = name.replace("-", " ").replace("_", " ").replace(".", " ").split()
    small = {"of", "the", "de", "del", "la", "el", "y", "and", "for", "para"}
    initials = "".join(part[0] for part in parts if part and part not in small)
    total = 0
    for word in words:
        if name.startswith(word):
            total += 100
        elif any(part.startswith(word) for part in parts):
            total += 60
        elif len(word) >= 2 and initials.startswith(word):  # "ll" -> League of Legends
            total += 50
        elif word in name:
            total += 25
        else:
            return 0
    if item.kind == PROGRAM:
        total += 5  # programs first when the rest is equal
    return total - min(len(name), 40) // 8  # shorter names first


def rank(items: list[SearchItem], query: str, limit: int = 8) -> list[SearchItem]:
    words = fold(query).split()
    if not words:
        return []
    scored = [(score(item, words), item) for item in items]
    return [item for points, item in sorted(scored, key=lambda pair: (-pair[0], pair[1].key)) if points > 0][:limit]


_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
}  # fmt: skip


def calculate(text: str) -> str | None:
    """The result of a simple sum like ``"(12+3)*2"`` or ``"7,5 / 3"``; ``None`` if it is not one."""
    expression = text.strip().replace(",", ".").replace("x", "*").replace("×", "*").replace("÷", "/").replace("^", "**")
    if not expression or not any(ch.isdigit() for ch in expression) or not any(ch in "+-*/%" for ch in expression):
        return None
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        return None

    def value(node):  # noqa: ANN001, ANN202
        if isinstance(node, ast.Expression):
            return value(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = value(node.operand)
            return -inner if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
            left, right = value(node.left), value(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 64:
                raise ValueError("demasiado grande")
            return _OPERATORS[type(node.op)](left, right)
        raise ValueError("no es una cuenta")

    try:
        result = value(tree)
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if isinstance(result, float):
        if result != result or result in (float("inf"), float("-inf")):
            return None
        result = round(result, 10)
        if result.is_integer():
            result = int(result)
    text_result = str(result)
    return text_result.replace(".", ",")


def web_item(query: str) -> SearchItem:
    return SearchItem(f"Buscar «{query.strip()}» en la web", WEB_SEARCH + urllib.parse.quote_plus(query.strip()), WEB)
