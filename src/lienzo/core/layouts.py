"""Default arrangement of the widgets for a given screen."""

from __future__ import annotations

from .config import WidgetConfig
from .geometry import EDGE_MARGIN, Rect, keep_inside

CLOCK, SYSTEM, NOTES, DOCK, PORTAL = "reloj", "sistema", "notas", "dock", "portal"
KINDS = (CLOCK, SYSTEM, NOTES, DOCK)  # one of each; portals are as many as the user wants
NAMES = {CLOCK: "Reloj y fecha", SYSTEM: "Monitor del sistema", NOTES: "Notas", DOCK: "Dock", PORTAL: "Portal de carpeta"}

# Size of each widget at 100 %. The dock grows with its icons; this is its empty size.
SIZES: dict[str, tuple[int, int]] = {
    CLOCK: (320, 172),
    SYSTEM: (320, 204),
    NOTES: (320, 232),
    DOCK: (320, 76),
    PORTAL: (250, 64),
}
GAP = 20


def default_layout(area: Rect) -> list[WidgetConfig]:
    """Right-hand column (clock, notes, system) and the dock centred at the bottom.

    The left side is left free because that is where Windows puts the icons.
    """
    ax, ay, aw, ah = area

    def right(kind: str) -> int:
        return ax + aw - EDGE_MARGIN - SIZES[kind][0]

    clock_y = ay + EDGE_MARGIN
    notes_y = clock_y + SIZES[CLOCK][1] + GAP
    system_y = ay + ah - EDGE_MARGIN - SIZES[SYSTEM][1]
    dock_w, dock_h = SIZES[DOCK]
    placed = [
        (CLOCK, right(CLOCK), clock_y),
        (NOTES, right(NOTES), notes_y),
        (SYSTEM, right(SYSTEM), system_y),
        (DOCK, ax + (aw - dock_w) // 2, ay + ah - 16 - dock_h),
    ]
    widgets = []
    for kind, x, y in placed:
        x, y = keep_inside(x, y, *SIZES[kind], area)
        widgets.append(WidgetConfig(id=kind, kind=kind, x=x, y=y))
    return widgets


def ensure_all_kinds(widgets: list[WidgetConfig], area: Rect) -> list[WidgetConfig]:
    """Add any widget the config does not know yet (new in this version)."""
    known = {w.kind for w in widgets}
    missing = [w for w in default_layout(area) if w.kind not in known]
    return [w for w in widgets if w.kind in KINDS or w.kind == PORTAL] + missing


def portal_spot(existing: int, area: Rect) -> tuple[int, int]:
    """Where a new portal goes: down the left side, where the Windows icons used to be."""
    ax, ay, aw, ah = area
    width, height = SIZES[PORTAL]
    per_column = max(1, (ah - 2 * EDGE_MARGIN + GAP // 2) // (height + GAP // 2))
    column, row = divmod(existing, per_column)
    x = ax + EDGE_MARGIN + column * (width + GAP)
    y = ay + EDGE_MARGIN + row * (height + GAP // 2)
    return keep_inside(x, y, width, height, area)
