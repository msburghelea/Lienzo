"""Folder preview: a gesture on a folder shows what is inside without opening it.

Only the pure parts live here (which gesture, which folder, where the window
goes), so they can be tested anywhere; the Windows side is in peek_win32.py.
"""

from __future__ import annotations

from pathlib import Path

CTRL, ALT, MIDDLE = "ctrl", "alt", "medio"
GESTURES = (CTRL, ALT, MIDDLE)
DEFAULT_GESTURE = CTRL
GESTURE_NAMES = {CTRL: "Ctrl + clic", ALT: "Alt + clic", MIDDLE: "Clic con la rueda"}

LEFT, MIDDLE_BUTTON = "left", "middle"

# Top-level windows where the gesture means something: Explorer windows and the
# desktop of Windows (when its own icons are shown).
EXPLORER_CLASSES = frozenset({"CabinetWClass", "ExploreWClass"})
DESKTOP_CLASSES = frozenset({"Progman", "WorkerW"})


def valid_gesture(value: object) -> str:
    return value if value in GESTURES else DEFAULT_GESTURE


def matches(gesture: str | None, button: str, *, ctrl: bool, alt: bool, shift: bool = False) -> bool:
    """Whether a click is the preview gesture. Any other combination is left alone."""
    if gesture is None or shift:
        return False
    if gesture == MIDDLE:
        return button == MIDDLE_BUTTON and not ctrl and not alt
    if button != LEFT:
        return False
    if gesture == CTRL:
        return ctrl and not alt
    if gesture == ALT:
        return alt and not ctrl
    return False


def target_folder(name: str, folders: list[Path]) -> Path | None:
    """The folder called ``name`` inside one of ``folders`` (the first that has it)."""
    name = (name or "").strip()
    if not name or name in (".", "..") or any(sep in name for sep in ("/", "\\", ":")):
        return None
    for folder in folders:
        candidate = Path(folder) / name
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return None


def popup_rect(cursor: tuple[int, int], size: tuple[int, int], screen: tuple[int, int, int, int], gap: int = 14) -> tuple[int, int, int, int]:
    """Where the preview goes: beside the cursor, flipped or pushed so it stays on screen."""
    cx, cy = cursor
    w, h = size
    sx, sy, sw, sh = screen
    w, h = min(w, sw), min(h, sh)
    x = cx + gap if cx + gap + w <= sx + sw else cx - gap - w
    y = cy + gap if cy + gap + h <= sy + sh else cy - gap - h
    x = max(sx, min(x, sx + sw - w))
    y = max(sy, min(y, sy + sh - h))
    return x, y, w, h
