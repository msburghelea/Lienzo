"""Lienzo's menu: everything you can open or do, grouped in sections.

The same menu can be shown in several ways (a wheel, an SAO-style column,
a full-screen grid, a command palette, a side panel): the shapes live in
``ui/navigators.py``; here is only what they show.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Callable

# How the menu looks
WHEEL, SAO, GRID, PALETTE, SIDE = "rueda", "sao", "cuadricula", "paleta", "lateral"
NAV_STYLES: dict[str, tuple[str, str]] = {
    WHEEL: ("Rueda", "Un círculo alrededor del ratón: secciones, y dentro de cada una sus cosas"),
    SAO: ("Columna SAO", "Como en Sword Art Online: una columna de botones redondos que cae, con la lista al lado"),
    GRID: ("Cuadrícula", "A pantalla completa, como el Launchpad de macOS, con pestañas y búsqueda"),
    PALETTE: ("Paleta de comandos", "Una caja para escribir: todo Lienzo y tus apps, filtrado mientras tecleas"),
    SIDE: ("Panel lateral", "Un panel que sale del borde derecho con las secciones desplegables"),
}
DEFAULT_NAV = WHEEL

# Where the mouse can open it
NO_CORNER = "ninguna"
CORNERS: dict[str, str] = {
    NO_CORNER: "Ninguna",
    "arriba-izquierda": "Arriba a la izquierda",
    "arriba-derecha": "Arriba a la derecha",
    "abajo-izquierda": "Abajo a la izquierda",
}


@dataclass
class NavEntry:
    name: str
    run: Callable[[], None]
    icon: str = ""  # a file to take the picture from ("" = initials)
    checked: bool | None = None  # an on/off thing: a widget, the style in use
    confirm: bool = False  # ask with a second click first (shut down…)
    detail: str = ""


@dataclass
class NavSection:
    key: str  # apps, carpetas, widgets, estilo, lienzo, sistema
    name: str
    entries: list[NavEntry] = field(default_factory=list)


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def search(sections: list[NavSection], text: str) -> list[tuple[NavSection, NavEntry]]:
    """Every entry whose name (or section) has all the words typed; names that start with them first."""
    words = fold(text).split()
    found = []
    for section in sections:
        for entry in section.entries:
            haystack = fold(f"{entry.name} {entry.detail}")
            section_name = fold(section.name)
            if all(word in haystack or section_name.startswith(word) for word in words):
                starts = fold(entry.name).startswith(words[0]) if words else False
                found.append((not starts, section, entry))
    found.sort(key=lambda item: item[0])
    return [(section, entry) for _, section, entry in found]


def corner_hit(pos: tuple[int, int], screen: tuple[int, int, int, int], corner: str, margin: int = 2) -> bool:
    """Whether the mouse is pushed into ``corner`` of the screen."""
    x, y = pos
    sx, sy, sw, sh = screen
    left, right = x <= sx + margin, x >= sx + sw - 1 - margin
    top, bottom = y <= sy + margin, y >= sy + sh - 1 - margin
    return {"arriba-izquierda": left and top, "arriba-derecha": right and top, "abajo-izquierda": left and bottom}.get(corner, False)
