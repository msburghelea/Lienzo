"""Spanish date and number formatting that does not depend on the system locale."""

from __future__ import annotations

from datetime import date, datetime

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip


def fecha_larga(day: date) -> str:
    """``date(2026, 12, 10)`` -> ``"jueves, 10 de diciembre"``."""
    return f"{DIAS[day.weekday()]}, {day.day} de {MESES[day.month - 1]}"


def hora(moment: datetime, *, twelve_hours: bool = False) -> str:
    if twelve_hours:
        return f"{moment.hour % 12 or 12}:{moment.minute:02d}"
    return f"{moment.hour:02d}:{moment.minute:02d}"


def decimal(value: float, digits: int = 1) -> str:
    """Number with a decimal comma, as written in Spanish, without a useless ``,0``."""
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def gigas(size_bytes: float) -> str:
    """Bytes as GB (or TB), without useless decimals: ``"931 GB"``, ``"15,9 GB"``, ``"16 GB"``, ``"1,8 TB"``."""
    gb = size_bytes / 1024**3
    if gb >= 1000:
        return f"{decimal(gb / 1024)} TB"
    if gb >= 100:
        return f"{round(gb)} GB"
    return f"{decimal(gb)} GB"
