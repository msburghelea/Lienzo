"""Keeps the weather of the bar up to date, without ever blocking the interface."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from ..core import weather as weather_module
from ..core.weather import Place, Weather, current_weather, locate

log = logging.getLogger("lienzo")

REFRESH_MS = 20 * 60 * 1000  # Open-Meteo updates every 15 minutes
RETRY_MS = 2 * 60 * 1000


class WeatherService(QObject):
    updated = Signal(object)  # Weather | None
    _finished = Signal(object, object, str)  # weather, place, problem: from the worker thread to the interface

    def __init__(self, fetch: Callable[[str], object] | None = None, *, threaded: bool = True) -> None:
        super().__init__()
        self._fetch = fetch
        self._threaded = threaded
        self.city = ""
        self.place: Place | None = None
        self.weather: Weather | None = None
        self.problem = ""
        self.busy = False
        self._timer = QTimer(self, timeout=self.refresh)
        self._finished.connect(self._on_finished)

    def start(self, city: str = "") -> None:
        self.city = city.strip()
        self.refresh()

    def stop(self) -> None:
        self._timer.stop()

    def set_city(self, city: str) -> None:
        city = city.strip()
        if city == self.city and self.place is not None:
            return
        self.city, self.place, self.weather = city, None, None
        self.updated.emit(None)
        self.refresh()

    def refresh(self) -> None:
        if self.busy:
            return
        self.busy = True
        if self._threaded:
            threading.Thread(target=self._work, name="lienzo-tiempo", daemon=True).start()
        else:
            self._work()

    def _work(self) -> None:
        fetch = self._fetch or weather_module.fetch_json  # looked up now, so tests can replace it
        place, found, problem = self.place, None, ""
        try:
            if place is None:
                place = locate(self.city, fetch)
                if place is None:
                    problem = f"No se encuentra «{self.city}»" if self.city else "No se ha podido saber tu ubicación"
            if place is not None:
                found = current_weather(place, fetch)
                if found is None:
                    problem = "Respuesta del tiempo no válida"
        except (OSError, ValueError) as exc:
            problem = f"Sin conexión con el servicio del tiempo ({exc.__class__.__name__})"
        self._finished.emit(found, place, problem)

    def _on_finished(self, found: Weather | None, place: Place | None, problem: str) -> None:
        self.busy = False
        self.place = place
        self.problem = problem
        if found is not None:
            self.weather = found
            self.updated.emit(found)
        elif problem:
            log.info("Tiempo: %s", problem)
        self._timer.start(REFRESH_MS if found is not None else RETRY_MS)
