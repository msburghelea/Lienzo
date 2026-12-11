"""Placing widgets: snapping while dragging and keeping them on screen.

Rectangles are plain ``(x, y, w, h)`` tuples so this stays free of Qt.
"""

from __future__ import annotations

Rect = tuple[int, int, int, int]

GRID = 8
EDGE_MARGIN = 32  # the gap a widget keeps from the screen edge when it snaps to it
SNAP_DISTANCE = 14


def snap_to_grid(value: int, grid: int = GRID) -> int:
    return int(round(value / grid)) * grid


def keep_inside(x: int, y: int, w: int, h: int, area: Rect) -> tuple[int, int]:
    """Move the rectangle the minimum needed so it is fully inside ``area``."""
    ax, ay, aw, ah = area
    x = min(max(x, ax), max(ax, ax + aw - w))
    y = min(max(y, ay), max(ay, ay + ah - h))
    return x, y


def snap_position(x: int, y: int, w: int, h: int, area: Rect) -> tuple[int, int]:
    """Where a widget lands when dropped at ``(x, y)``.

    Close to an edge it sticks to the edge margin; close to the horizontal
    centre it centres; otherwise it follows the grid. It never leaves ``area``.
    """
    ax, ay, aw, ah = area
    targets_x = (ax + EDGE_MARGIN, ax + aw - EDGE_MARGIN - w, ax + (aw - w) // 2)
    targets_y = (ay + EDGE_MARGIN, ay + ah - EDGE_MARGIN - h)
    x = _snap_axis(x, targets_x)
    y = _snap_axis(y, targets_y)
    return keep_inside(x, y, w, h, area)


def _snap_axis(value: int, targets: tuple[int, ...]) -> int:
    nearest = min(targets, key=lambda t: abs(t - value))
    if abs(nearest - value) <= SNAP_DISTANCE:
        return nearest
    return snap_to_grid(value)


PORTAL_MIN = (280, 240)


def open_rect(tile: Rect, size: tuple[int, int], area: Rect) -> Rect:
    """Where a portal unfolds: from the tile's corner, right and down, or left and up near the edges.

    The open size is kept between a minimum and the screen, and the result
    is always fully inside ``area``.
    """
    tx, ty, tw, th = tile
    ax, ay, aw, ah = area
    width = max(PORTAL_MIN[0], min(size[0], aw - 16))
    height = max(PORTAL_MIN[1], min(size[1], ah - 16))
    x = tx if tx + width <= ax + aw else tx + tw - width  # grow left near the right edge
    y = ty if ty + height <= ay + ah else ty + th - height  # grow up near the bottom
    x, y = keep_inside(x, y, width, height, area)
    return x, y, width, height
