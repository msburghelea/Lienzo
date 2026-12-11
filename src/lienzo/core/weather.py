"""The weather of the bar, from Open-Meteo (free, no account or key).

The place is either the city the user typed in the control panel or, if
there is none, an approximate one worked out from the internet connection.
Everything here is plain data in, plain data out; the downloading happens
in ``fetch_json`` so tests can replace it.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date

TIMEOUT = 8
USER_AGENT = "Lienzo (https://github.com/msburghelea/Lienzo)"
GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
IP_LOCATION = "https://ipapi.co/json/"

SUN, MOON, PARTLY_DAY, PARTLY_NIGHT, CLOUD, FOG, RAIN, SNOW, STORM = (
    "sol", "luna", "nubes-sol", "nubes-luna", "nubes", "niebla", "lluvia", "nieve", "tormenta",
)  # fmt: skip

# WMO weather codes, as Open-Meteo uses them: (description, glyph by day, glyph by night)
_CODES: list[tuple[tuple[int, ...], str, str, str]] = [
    ((0,), "Despejado", SUN, MOON),
    ((1,), "Poco nuboso", PARTLY_DAY, PARTLY_NIGHT),
    ((2,), "Parcialmente nublado", PARTLY_DAY, PARTLY_NIGHT),
    ((3,), "Nublado", CLOUD, CLOUD),
    ((45, 48), "Niebla", FOG, FOG),
    ((51, 53, 55, 56, 57), "Llovizna", RAIN, RAIN),
    ((61, 63, 65, 66, 67), "Lluvia", RAIN, RAIN),
    ((80, 81, 82), "Chubascos", RAIN, RAIN),
    ((71, 73, 75, 77, 85, 86), "Nieve", SNOW, SNOW),
    ((95, 96, 99), "Tormenta", STORM, STORM),
]


def describe(code: int, is_day: bool = True) -> tuple[str, str]:
    """``(text, glyph)`` for a WMO weather code."""
    for codes, text, day, night in _CODES:
        if code in codes:
            return text, day if is_day else night
    return "Tiempo", CLOUD


@dataclass(frozen=True)
class Place:
    latitude: float
    longitude: float
    name: str


@dataclass(frozen=True)
class Day:
    """One day of the forecast."""

    day: date
    code: int
    high: float
    low: float

    @property
    def glyph(self) -> str:
        return describe(self.code, True)[1]

    @property
    def text(self) -> str:
        return describe(self.code, True)[0]


@dataclass(frozen=True)
class Weather:
    temperature: float
    code: int
    is_day: bool
    place: str
    days: tuple[Day, ...] = ()

    @property
    def text(self) -> str:
        return describe(self.code, self.is_day)[0]

    @property
    def glyph(self) -> str:
        return describe(self.code, self.is_day)[1]

    @property
    def degrees(self) -> str:
        value = round(self.temperature)
        return f"{0 if value == 0 else value} °C"  # never "-0 °C"


def fetch_json(url: str) -> object:
    """Download and decode a JSON document. Raises ``OSError`` or ``ValueError`` on failure."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310  (fixed https URLs)
        return json.loads(response.read().decode("utf-8"))


def geocoding_url(city: str) -> str:
    query = urllib.parse.urlencode({"name": city.strip(), "count": 1, "language": "es", "format": "json"})
    return f"{GEOCODING}?{query}"


def forecast_url(place: Place) -> str:
    query = urllib.parse.urlencode(
        {
            "latitude": f"{place.latitude:.4f}",
            "longitude": f"{place.longitude:.4f}",
            "current": "temperature_2m,weather_code,is_day",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min",
            "forecast_days": 5,
            "timezone": "auto",
        }
    )
    return f"{FORECAST}?{query}"


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def parse_geocoding(data: object) -> Place | None:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list) or not data["results"]:
        return None
    first = data["results"][0]
    if not isinstance(first, dict):
        return None
    latitude, longitude = _number(first.get("latitude")), _number(first.get("longitude"))
    if latitude is None or longitude is None:
        return None
    return Place(latitude, longitude, str(first.get("name") or ""))


def parse_ip_location(data: object) -> Place | None:
    if not isinstance(data, dict) or data.get("error"):
        return None
    latitude, longitude = _number(data.get("latitude")), _number(data.get("longitude"))
    if latitude is None or longitude is None:
        return None
    return Place(latitude, longitude, str(data.get("city") or ""))


def parse_forecast(data: object, place: str = "") -> Weather | None:
    if not isinstance(data, dict) or not isinstance(data.get("current"), dict):
        return None
    current = data["current"]
    temperature = _number(current.get("temperature_2m"))
    code = _number(current.get("weather_code"))
    if temperature is None or code is None:
        return None
    is_day = current.get("is_day")
    return Weather(temperature=temperature, code=int(code), is_day=is_day != 0, place=place, days=parse_daily(data.get("daily")))


def parse_daily(data: object) -> tuple[Day, ...]:
    """The days of the forecast; any day with missing data is left out."""
    if not isinstance(data, dict):
        return ()
    columns = [data.get(key) for key in ("time", "weather_code", "temperature_2m_max", "temperature_2m_min")]
    if not all(isinstance(column, list) for column in columns):
        return ()
    days = []
    for when, code, high, low in zip(*columns):
        values = (_number(code), _number(high), _number(low))
        if not isinstance(when, str) or None in values:
            continue
        try:
            day = date.fromisoformat(when)
        except ValueError:
            continue
        days.append(Day(day, int(values[0]), values[1], values[2]))
    return tuple(days)


def locate(city: str, fetch=fetch_json) -> Place | None:  # noqa: ANN001
    """Where to ask the weather for: the city typed by the user, or the connection's location."""
    if city.strip():
        return parse_geocoding(fetch(geocoding_url(city)))
    return parse_ip_location(fetch(IP_LOCATION))


def current_weather(place: Place, fetch=fetch_json) -> Weather | None:  # noqa: ANN001
    return parse_forecast(fetch(forecast_url(place)), place.name)
