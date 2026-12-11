"""The logic of the catalog widgets, without Qt: calendar, pomodoro, clipboard, network, disks."""

from __future__ import annotations

import calendar as _calendar
import string
import sys
from collections import deque
from dataclasses import dataclass, field
from datetime import date, timedelta

from .textos import decimal

# ------------------------------------------------------------------ calendar
WEEKDAYS = ("L", "M", "X", "J", "V", "S", "D")  # Spanish weeks start on Monday
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
          "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")  # fmt: skip


def month_grid(year: int, month: int) -> list[list[tuple[date, bool]]]:
    """Six weeks of ``(day, belongs to the month)``, Monday first, as a wall calendar shows them."""
    first = date(year, month, 1)
    start = first - timedelta(days=first.weekday())
    return [[(start + timedelta(days=7 * week + day), (start + timedelta(days=7 * week + day)).month == month)
             for day in range(7)] for week in range(6)]  # fmt: skip


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def month_title(year: int, month: int) -> str:
    return f"{MONTHS[month - 1]} {year}"


def days_in_month(year: int, month: int) -> int:
    return _calendar.monthrange(year, month)[1]


# ------------------------------------------------------------------ pomodoro
FOCUS, BREAK = "concentracion", "descanso"
PHASE_NAMES = {FOCUS: "Concentración", BREAK: "Descanso"}


@dataclass
class Pomodoro:
    """A focus / break timer that only needs to be told the time (so it can be tested)."""

    focus_minutes: int = 25
    break_minutes: int = 5
    phase: str = FOCUS
    running: bool = False
    rounds: int = 0  # focus periods completed
    _left: float = field(default=0.0, repr=False)
    _since: float = field(default=0.0, repr=False)

    def __post_init__(self) -> None:
        self._left = self.length()

    def length(self, phase: str | None = None) -> float:
        return 60.0 * (self.focus_minutes if (phase or self.phase) == FOCUS else self.break_minutes)

    def remaining(self, now: float) -> float:
        if self.running:
            return max(0.0, self._left - (now - self._since))
        return self._left

    def progress(self, now: float) -> float:
        """0 at the start of the phase, 1 at the end."""
        return 1.0 - self.remaining(now) / self.length()

    def start(self, now: float) -> None:
        if not self.running:
            self.running, self._since = True, now

    def pause(self, now: float) -> None:
        if self.running:
            self._left, self.running = self.remaining(now), False

    def toggle(self, now: float) -> None:
        self.pause(now) if self.running else self.start(now)

    def reset(self) -> None:
        self.phase, self.running, self._left = FOCUS, False, self.length(FOCUS)

    def skip(self, now: float) -> str:
        """Go to the next phase right away (it starts running). Returns the new phase."""
        if self.phase == FOCUS:
            self.rounds += 1
        self.phase = BREAK if self.phase == FOCUS else FOCUS
        self._left, self._since, self.running = self.length(), now, True
        return self.phase

    def tick(self, now: float) -> str | None:
        """Call often; returns the new phase when one has just finished."""
        if self.running and self.remaining(now) <= 0:
            return self.skip(now)
        return None


def clock_text(seconds: float) -> str:
    whole = int(seconds + 0.999)  # 24:59.2 shows as 25:00, like any countdown
    return f"{whole // 60:02d}:{whole % 60:02d}"


# ----------------------------------------------------------------- clipboard
class ClipboardHistory:
    """The last texts copied, newest first, without repeats."""

    def __init__(self, limit: int = 8) -> None:
        self.limit = limit
        self.items: list[str] = []

    def add(self, text: str) -> bool:
        if not text or not text.strip() or len(text) > 100_000:
            return False
        if self.items and self.items[0] == text:
            return False
        if text in self.items:
            self.items.remove(text)
        self.items.insert(0, text)
        del self.items[self.limit :]
        return True

    def clear(self) -> None:
        self.items.clear()


def one_line(text: str, width: int = 60) -> str:
    """A copied text as it fits on one line: spaces collapsed, cut with an ellipsis."""
    flat = " ".join(text.split())
    return flat if len(flat) <= width else flat[: width - 1].rstrip() + "…"


# ------------------------------------------------------------------- network
class RateMeter:
    """Bytes per second from a counter that only grows, with a short history for a little chart."""

    def __init__(self, history: int = 60) -> None:
        self.history: deque[float] = deque([0.0] * history, maxlen=history)
        self._last: tuple[float, int] | None = None
        self.rate = 0.0

    def update(self, now: float, counter: int) -> float:
        if self._last is not None:
            elapsed = now - self._last[0]
            grown = counter - self._last[1]
            if elapsed > 0:
                self.rate = max(0.0, grown / elapsed) if grown >= 0 else 0.0  # counters restart with the adapter
                self.history.append(self.rate)
        self._last = (now, counter)
        return self.rate


def speed(bytes_per_second: float) -> str:
    """``1536`` -> ``"1,5 KB/s"``, in the units a person expects."""
    value = float(bytes_per_second)
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if value < 1000 or unit == "GB/s":
            return f"{decimal(value, 1 if value < 100 and unit != 'B/s' else 0)} {unit}"
        value /= 1024
    return ""


# --------------------------------------------------------------------- disks
@dataclass(frozen=True)
class Disk:
    name: str  # "C:" on Windows, the mount point elsewhere
    used: int
    total: int

    @property
    def free(self) -> int:
        return max(0, self.total - self.used)

    @property
    def percent(self) -> float:
        return 100 * self.used / self.total if self.total else 0.0


def list_disks(psutil_module=None, limit: int = 4) -> list[Disk]:  # noqa: ANN001
    """The fixed drives of the computer (no CD drives, no network or virtual ones)."""
    if psutil_module is None:
        try:
            import psutil as psutil_module  # noqa: PLC0415
        except ImportError:
            return []
    disks: list[Disk] = []
    seen: set[str] = set()
    try:
        partitions = psutil_module.disk_partitions(all=False)
    except (OSError, RuntimeError):
        return []
    for part in partitions:
        options = (part.opts or "").lower()
        if "cdrom" in options or "remote" in options or not part.fstype:
            continue
        if sys.platform != "win32" and not (part.mountpoint == "/" or part.mountpoint.startswith(("/home", "/mnt", "/media"))):
            continue
        name = part.mountpoint.rstrip("\\") if sys.platform == "win32" else part.mountpoint
        if name in seen:
            continue
        try:
            usage = psutil_module.disk_usage(part.mountpoint)
        except (OSError, PermissionError):
            continue
        if usage.total < 1024**3:  # tiny system or recovery partitions
            continue
        seen.add(name)
        disks.append(Disk(name, int(usage.used), int(usage.total)))
    disks.sort(key=lambda d: (not d.name.upper().startswith("C"), d.name))
    return disks[:limit]


def drive_letters() -> list[str]:
    return [f"{letter}:" for letter in string.ascii_uppercase]
