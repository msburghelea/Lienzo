"""Default arrangement of the widgets for a given screen."""

from __future__ import annotations

from .config import WidgetConfig
from .geometry import EDGE_MARGIN, Rect, keep_inside

CLOCK, SYSTEM, NOTES, DOCK, PORTAL, DESKTOP = "reloj", "sistema", "notas", "dock", "portal", "escritorio"
KINDS = (DESKTOP, CLOCK, SYSTEM, NOTES, DOCK)  # one of each; portals are as many as the user wants
CALENDAR, POMODORO, CLIPBOARD, NETWORK, DISKS, FORECAST = "calendario", "pomodoro", "portapapeles", "red", "discos", "prevision"
RECYCLE, MUSIC, ANALOG, WORLD, COUNTDOWN, QUOTE = "papelera", "musica", "analogico", "mundial", "cuenta", "frase"
HABITS, WATER, POWER, PHOTOS, LAUNCHER = "habitos", "agua", "energia", "fotos", "lanzador"
CATALOG = (
    CALENDAR, FORECAST, POMODORO, CLIPBOARD, NETWORK, DISKS,
    RECYCLE, MUSIC, ANALOG, WORLD, COUNTDOWN, QUOTE, HABITS, WATER, POWER, PHOTOS, LAUNCHER,
)  # optional: off until the user turns them on  # fmt: skip
NAMES = {
    CLOCK: "Reloj y fecha", SYSTEM: "Monitor del sistema", NOTES: "Notas", DOCK: "Dock",
    PORTAL: "Portal de carpeta", DESKTOP: "Ventana del escritorio",
    CALENDAR: "Calendario", POMODORO: "Pomodoro", CLIPBOARD: "Portapapeles", NETWORK: "Red",
    DISKS: "Discos", FORECAST: "Previsión del tiempo",
    RECYCLE: "Papelera", MUSIC: "Música", ANALOG: "Reloj de agujas", WORLD: "Reloj mundial", COUNTDOWN: "Cuenta atrás",
    QUOTE: "Frase del día", HABITS: "Hábitos", WATER: "Agua", POWER: "Energía", PHOTOS: "Marco de fotos", LAUNCHER: "Accesos directos",
}  # fmt: skip

# Size of each widget at 100 %. The dock grows with its icons; this is its empty size.
SIZES: dict[str, tuple[int, int]] = {
    CLOCK: (320, 172),
    SYSTEM: (320, 204),
    NOTES: (320, 232),
    DOCK: (320, 76),
    PORTAL: (250, 64),
    DESKTOP: (600, 440),  # its starting size: it can be resized
    CALENDAR: (300, 296),
    POMODORO: (320, 212),
    CLIPBOARD: (320, 268),
    NETWORK: (300, 168),
    DISKS: (300, 212),
    FORECAST: (360, 176),
    RECYCLE: (260, 176),
    MUSIC: (340, 168),
    ANALOG: (230, 230),
    WORLD: (320, 220),
    COUNTDOWN: (300, 172),
    QUOTE: (360, 160),
    HABITS: (360, 200),
    WATER: (300, 170),
    POWER: (360, 112),
    PHOTOS: (340, 240),
    LAUNCHER: (340, 210),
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
        (DESKTOP, ax + EDGE_MARGIN, ay + EDGE_MARGIN),  # the left, where the Windows icons were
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
    return [w for w in widgets if w.kind in KINDS or w.kind in CATALOG or w.kind == PORTAL] + missing


def free_spot(size: tuple[int, int], taken: list[Rect], area: Rect, step: int = 16) -> tuple[int, int]:
    """The first place where a widget of ``size`` fits without touching the others.

    It looks from the right edge towards the left, top to bottom, because the
    widgets live on the right (the left is for the desktop window and portals).
    If the screen is full, the centre.
    """
    ax, ay, aw, ah = area
    width, height = size
    padding = GAP // 2

    def clear(x: int, y: int) -> bool:
        return all(x + width + padding <= tx or tx + tw + padding <= x or y + height + padding <= ty or ty + th + padding <= y
                   for tx, ty, tw, th in taken)  # fmt: skip

    right = ax + aw - EDGE_MARGIN - width
    for x in range(right, ax + EDGE_MARGIN - 1, -step):
        for y in range(ay + EDGE_MARGIN, ay + ah - EDGE_MARGIN - height + 1, step):
            if clear(x, y):
                return x, y
    return keep_inside(ax + (aw - width) // 2, ay + (ah - height) // 2, width, height, area)


def portal_spot(existing: int, area: Rect, start_x: int | None = None) -> tuple[int, int]:
    """Where a new portal goes: down the left side (or from ``start_x``, right of the desktop window)."""
    ax, ay, aw, ah = area
    width, height = SIZES[PORTAL]
    per_column = max(1, (ah - 2 * EDGE_MARGIN + GAP // 2) // (height + GAP // 2))
    column, row = divmod(existing, per_column)
    left = start_x if start_x is not None else ax + EDGE_MARGIN
    x = left + column * (width + GAP)
    y = ay + EDGE_MARGIN + row * (height + GAP // 2)
    return keep_inside(x, y, width, height, area)
