"""Desktop templates: a style, a set of widgets and where they go, in one click.

Lienzo brings a few ready-made ones; the user can save the desktop as it is now
as a template of their own and come back to it later. Applying one can always
be undone (the previous desktop is kept).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .geometry import EDGE_MARGIN, Rect
from .layouts import (
    ANALOG, CALENDAR, CLIPBOARD, CLOCK, COUNTDOWN, DESKTOP, DISKS, FORECAST, HABITS, LAUNCHER, MUSIC, NETWORK, NOTES,
    PHOTOS, POMODORO, POWER, QUOTE, RECYCLE, SIZES, SYSTEM, WATER, WORLD,
)  # fmt: skip

GAP = 20
USER_PREFIX = "mia-"


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    description: str
    style: str
    widgets: tuple[str, ...]  # the widgets shown, the most important first
    nav_style: str = "rueda"
    places: dict[str, tuple[int, int]] = field(default_factory=dict)  # fixed places (the user's templates)
    dim_with_apps: bool = False


BUILTIN: tuple[Template, ...] = (
    Template("productividad", "Productividad", "El día organizado: calendario, notas con tareas, pomodoro, hábitos y el tiempo.",
             "macos", (DESKTOP, CLOCK, CALENDAR, NOTES, POMODORO, HABITS, FORECAST), nav_style="paleta"),  # fmt: skip
    Template("gaming", "Gaming", "Tu equipo a la vista: sistema, red, discos, música y accesos a tus juegos.",
             "neon", (CLOCK, SYSTEM, NETWORK, DISKS, MUSIC, LAUNCHER), nav_style="sao"),  # fmt: skip
    Template("minimal", "Minimalista", "Solo la hora y tus archivos. Nada más.",
             "tipografico", (DESKTOP, CLOCK), nav_style="paleta", dim_with_apps=True),  # fmt: skip
    Template("estudio", "Estudio", "Concentración: pomodoro, cuenta atrás al examen, notas, agua y una frase para seguir.",
             "papel", (DESKTOP, CLOCK, POMODORO, COUNTDOWN, NOTES, WATER, QUOTE), nav_style="lateral"),  # fmt: skip
    Template("hacker", "Terminal", "Pantalla de operaciones: procesador, red, discos, hora y notas en monoespaciada.",
             "terminal", (SYSTEM, NETWORK, DISKS, CLOCK, NOTES, CLIPBOARD), nav_style="paleta"),  # fmt: skip
    Template("viajero", "Viajero", "Medio mundo a la vista: relojes de otras ciudades, previsión, fotos y la cuenta atrás al viaje.",
             "aurora", (WORLD, FORECAST, CLOCK, PHOTOS, COUNTDOWN), nav_style="cuadricula"),  # fmt: skip
    Template("bienestar", "Bienestar", "Cuidarse un poco: agua, hábitos, una frase y un reloj tranquilo.",
             "macos-claro", (ANALOG, WATER, HABITS, QUOTE, POMODORO), nav_style="rueda", dim_with_apps=True),  # fmt: skip
    Template("retro", "Retro 95", "Como en los noventa: reloj de agujas, sistema, notas, papelera y accesos.",
             "retro", (DESKTOP, ANALOG, SYSTEM, NOTES, RECYCLE, LAUNCHER), nav_style="lateral"),  # fmt: skip
    Template("creativo", "Creativo", "Para diseñar: marco de fotos, accesos a tus programas, portapapeles y notas.",
             "brutalista", (PHOTOS, LAUNCHER, CLIPBOARD, NOTES, CLOCK, MUSIC), nav_style="cuadricula"),  # fmt: skip
    Template("control", "Centro de control", "Todo a mano: energía, papelera, discos, red, música y calendario.",
             "mica", (POWER, RECYCLE, DISKS, NETWORK, MUSIC, CALENDAR, CLOCK), nav_style="sao"),  # fmt: skip
)


def builtin(template_id: str) -> Template | None:
    return next((t for t in BUILTIN if t.id == template_id), None)


def arrange(kinds: tuple[str, ...] | list[str], area: Rect, sizes: dict[str, tuple[int, int]] | None = None) -> dict[str, tuple[int, int]]:
    """Places for ``kinds`` on the screen, neat and without overlaps.

    The desktop window goes top left, where the Windows icons used to be. The
    rest fill columns from the right edge, top to bottom, the first ones in the
    list nearest the corner; a widget that does not fit starts a new column to
    the left. Columns are aligned to their right side.
    """
    sizes = sizes or SIZES
    ax, ay, aw, ah = area
    places: dict[str, tuple[int, int]] = {}
    left_limit = ax + EDGE_MARGIN
    if DESKTOP in kinds:
        places[DESKTOP] = (ax + EDGE_MARGIN, ay + EDGE_MARGIN)
        left_limit = ax + EDGE_MARGIN + sizes[DESKTOP][0] + GAP
    right = ax + aw - EDGE_MARGIN
    top, bottom = ay + EDGE_MARGIN, ay + ah - EDGE_MARGIN
    column: list[str] = []
    y = top

    def close_column() -> int:
        width = max((sizes[k][0] for k in column), default=0)
        for kind in column:
            places[kind] = (right - sizes[kind][0], places[kind][1])
        return width

    for kind in kinds:
        if kind == DESKTOP or kind not in sizes:
            continue
        w, h = sizes[kind]
        if column and y + h > bottom:
            right -= close_column() + GAP
            column, y = [], top
        places[kind] = (right - w, y)
        column.append(kind)
        y += h + GAP
    close_column()
    # whatever ended up too far left (a very small screen) is pulled back inside
    for kind, (x, py) in places.items():
        if kind != DESKTOP and x < left_limit and kind in sizes:
            places[kind] = (max(ax + EDGE_MARGIN, x), py)
    return places


def to_dict(template: Template) -> dict:
    return {
        "id": template.id, "name": template.name, "description": template.description, "style": template.style,
        "widgets": list(template.widgets), "nav_style": template.nav_style, "dim_with_apps": template.dim_with_apps,
        "places": {k: list(v) for k, v in template.places.items()},
    }  # fmt: skip


def from_dict(data: object) -> Template | None:
    """A user's template from the config file; ``None`` if it is not one (odd values are left out)."""
    if not isinstance(data, dict):
        return None
    ident, name = data.get("id"), data.get("name")
    if not isinstance(ident, str) or not ident.startswith(USER_PREFIX) or not isinstance(name, str) or not name.strip():
        return None
    widgets = tuple(k for k in data.get("widgets", []) if isinstance(k, str) and k in SIZES) if isinstance(data.get("widgets"), list) else ()
    places = {}
    raw = data.get("places") if isinstance(data.get("places"), dict) else {}
    for kind, value in raw.items():
        if kind in widgets and isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) for v in value):
            places[kind] = (value[0], value[1])
    return Template(
        id=ident, name=name.strip()[:40], description=str(data.get("description", ""))[:200],
        style=str(data.get("style", "cristal")), widgets=widgets, nav_style=str(data.get("nav_style", "rueda")),
        places=places, dim_with_apps=data.get("dim_with_apps") is True,
    )  # fmt: skip
