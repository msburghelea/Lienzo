"""The logic of the second batch of widgets, without Qt (easy to test).

World clock, countdown, saying of the day, habits, water, what music is
playing, photo frame and launcher.
"""

from __future__ import annotations

import ntpath
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]
    ZoneInfoNotFoundError = Exception  # type: ignore[assignment,misc]

# ---------------------------------------------------------------- world clock
CITIES: dict[str, str] = {
    "Madrid": "Europe/Madrid", "Barcelona": "Europe/Madrid", "Canarias": "Atlantic/Canary", "Lisboa": "Europe/Lisbon",
    "Londres": "Europe/London", "París": "Europe/Paris", "Berlín": "Europe/Berlin", "Roma": "Europe/Rome",
    "Ginebra": "Europe/Zurich", "Bucarest": "Europe/Bucharest", "Atenas": "Europe/Athens", "Moscú": "Europe/Moscow",
    "Estambul": "Europe/Istanbul", "Dubái": "Asia/Dubai", "Bombay": "Asia/Kolkata", "Bangkok": "Asia/Bangkok",
    "Pekín": "Asia/Shanghai", "Seúl": "Asia/Seoul", "Tokio": "Asia/Tokyo", "Sídney": "Australia/Sydney",
    "Auckland": "Pacific/Auckland", "Nueva York": "America/New_York", "Chicago": "America/Chicago",
    "Denver": "America/Denver", "Los Ángeles": "America/Los_Angeles", "Ciudad de México": "America/Mexico_City",
    "Bogotá": "America/Bogota", "Lima": "America/Lima", "Caracas": "America/Caracas", "Santiago": "America/Santiago",
    "Buenos Aires": "America/Argentina/Buenos_Aires", "São Paulo": "America/Sao_Paulo", "El Cairo": "Africa/Cairo",
    "Lagos": "Africa/Lagos", "Johannesburgo": "Africa/Johannesburg", "Honolulu": "Pacific/Honolulu",
}  # fmt: skip
DEFAULT_CITIES = ["Nueva York", "Londres", "Tokio"]


@dataclass(frozen=True)
class CityTime:
    city: str
    time: datetime
    day_shift: int  # -1 yesterday, 0 today, 1 tomorrow (compared with here)
    hours: float  # difference with here


def city_time(city: str, now: datetime) -> CityTime | None:
    """The time in ``city`` when it is ``now`` (aware) here. ``None`` if the zone is unknown."""
    zone = CITIES.get(city)
    if zone is None or ZoneInfo is None:
        return None
    try:
        there = now.astimezone(ZoneInfo(zone))
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None
    shift = (there.date() - now.date()).days
    offset_here = now.utcoffset() or timedelta()
    offset_there = there.utcoffset() or timedelta()
    return CityTime(city, there, max(-1, min(1, shift)), (offset_there - offset_here).total_seconds() / 3600)


def offset_text(hours: float) -> str:
    if abs(hours) < 0.01:
        return "misma hora"
    whole = int(abs(hours))
    minutes = round((abs(hours) - whole) * 60)
    text = f"{whole} h" + (f" {minutes} min" if minutes else "")
    return ("+" if hours > 0 else "−") + text


def local_now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


# ------------------------------------------------------------------ countdown
def days_until(target: date, today: date) -> int:
    return (target - today).days


def countdown_text(target: date, today: date) -> tuple[str, str]:
    """(big number or word, line below)."""
    days = days_until(target, today)
    if days == 0:
        return "¡Hoy!", "es el día"
    if days == 1:
        return "1", "día · mañana"
    if days > 0:
        weeks = f" · {days // 7} semanas" if days >= 14 else ""
        return str(days), f"días{weeks}"
    return str(-days), "días desde entonces"


def next_new_year(today: date) -> date:
    return date(today.year + 1, 1, 1)


def parse_date(text: object) -> date | None:
    if not isinstance(text, str):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


# ----------------------------------------------------------- saying of the day
# Traditional Spanish sayings: centuries old, nobody's copyright.
SAYINGS: tuple[str, ...] = (
    "No por mucho madrugar amanece más temprano.",
    "Más vale tarde que nunca.",
    "Poco a poco se va lejos.",
    "A quien madruga, Dios le ayuda.",
    "Quien siembra, recoge.",
    "Más vale paso que dure que trote que canse.",
    "No hay mal que por bien no venga.",
    "Al mal tiempo, buena cara.",
    "El que la sigue, la consigue.",
    "Donde una puerta se cierra, otra se abre.",
    "Querer es poder.",
    "Sin prisa, pero sin pausa.",
    "Lo que bien empieza, bien acaba.",
    "Haz bien y no mires a quién.",
    "Más vale prevenir que curar.",
    "Hoy por ti, mañana por mí.",
    "En la variedad está el gusto.",
    "No dejes para mañana lo que puedas hacer hoy.",
    "La práctica hace al maestro.",
    "Agua que no has de beber, déjala correr.",
    "Cada maestrillo tiene su librillo.",
    "Camarón que se duerme, se lo lleva la corriente.",
    "De noche, todos los gatos son pardos.",
    "El saber no ocupa lugar.",
    "Quien tiene un amigo, tiene un tesoro.",
    "Ojos que no ven, corazón que no siente.",
    "A buen entendedor, pocas palabras bastan.",
    "Dime con quién andas y te diré quién eres.",
    "Más sabe el diablo por viejo que por diablo.",
    "Las cuentas claras y el chocolate espeso.",
    "Vísteme despacio, que tengo prisa.",
    "Cría fama y échate a dormir.",
    "Zapatero, a tus zapatos.",
    "Mañana será otro día.",
    "Gota a gota se llena la bota.",
    "El hábito no hace al monje.",
    "Quien busca, encuentra.",
    "Paso a paso se hace el camino.",
    "Una golondrina no hace verano.",
    "En boca cerrada no entran moscas.",
)


def saying_of_the_day(day: date, offset: int = 0) -> str:
    return SAYINGS[(day.toordinal() + offset) % len(SAYINGS)]


# --------------------------------------------------------------------- habits
DEFAULT_HABITS = ["Agua", "Ejercicio", "Leer"]


def week_days(today: date) -> list[date]:
    """Monday to Sunday of this week."""
    monday = today - timedelta(days=today.weekday())
    return [monday + timedelta(days=i) for i in range(7)]


def toggle_day(done: list[str], day: date) -> list[str]:
    key = day.isoformat()
    return sorted(d for d in done if d != key) if key in done else sorted({*done, key})


def streak(done: list[str], today: date) -> int:
    """Days in a row up to today (or up to yesterday, if today is not ticked yet)."""
    days = {d for d in done if parse_date(d)}
    current = today if today.isoformat() in days else today - timedelta(days=1)
    count = 0
    while current.isoformat() in days:
        count += 1
        current -= timedelta(days=1)
    return count


def clean_habits(raw: object) -> dict[str, list[str]]:
    if not isinstance(raw, dict):
        return {name: [] for name in DEFAULT_HABITS}
    habits = {}
    for name, days in list(raw.items())[:6]:
        if isinstance(name, str) and name.strip():
            habits[name.strip()[:24]] = sorted({d for d in days if isinstance(d, str) and parse_date(d)}) if isinstance(days, list) else []
    return habits


# ---------------------------------------------------------------------- water
WATER_GOAL = 8


def water_today(options: dict, today: date) -> int:
    """Glasses of today (yesterday's count is not carried over)."""
    if options.get("fecha") != today.isoformat():
        return 0
    value = options.get("vasos")
    return max(0, min(30, value)) if isinstance(value, int) else 0


# ---------------------------------------------------------------------- music
@dataclass(frozen=True)
class Playing:
    title: str
    artist: str
    source: str  # Spotify, YouTube…


_BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi")
_IDLE_TITLES = {"spotify", "spotify premium", "spotify free", ""}


def now_playing(windows: list) -> Playing | None:  # noqa: ANN001 - WindowInfo-like (title, exe)
    """What music is on, read from window titles (Spotify shows «Artist - Song» while playing)."""
    for window in windows:
        exe = ntpath.basename(window.exe or "").lower()
        title = (window.title or "").strip()
        if exe == "spotify.exe" and title.lower() not in _IDLE_TITLES and " - " in title:
            artist, song = title.split(" - ", 1)
            return Playing(song.strip(), artist.strip(), "Spotify")
    for window in windows:
        exe = ntpath.basename(window.exe or "").lower()
        title = (window.title or "").strip()
        if not exe.startswith(_BROWSERS):
            continue
        title = re.sub(r"\s+[-—]\s+(Google Chrome|Microsoft​? ?Edge|Mozilla Firefox|Brave|Opera|Vivaldi)$", "", title)
        title = re.sub(r"\s+y \d+ páginas? más$|\s+and \d+ more pages?$", "", title)
        if title.endswith(" - YouTube Music"):
            song = title[: -len(" - YouTube Music")]
            return Playing(song, "", "YouTube Music")
        if title.endswith(" - YouTube"):
            return Playing(title[: -len(" - YouTube")].lstrip("(0123456789) "), "", "YouTube")
    return None


VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB3
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF

# ---------------------------------------------------------------- photo frame
PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}


def pictures_in(folder: Path, limit: int = 500) -> list[Path]:
    """The pictures of a folder (and its subfolders, up to ``limit``), in a stable order."""
    found: list[Path] = []
    try:
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() in PICTURE_SUFFIXES and path.is_file():
                found.append(path)
                if len(found) >= limit:
                    break
    except OSError:
        pass
    return found


def cover_rect(image: tuple[int, int], box: tuple[int, int]) -> tuple[float, float, float, float]:
    """The part of an image that fills ``box`` without stretching (like CSS «cover»)."""
    iw, ih = image
    bw, bh = box
    if iw <= 0 or ih <= 0 or bw <= 0 or bh <= 0:
        return 0, 0, max(iw, 0), max(ih, 0)
    scale = max(bw / iw, bh / ih)
    w, h = bw / scale, bh / scale
    return (iw - w) / 2, (ih - h) / 2, w, h
