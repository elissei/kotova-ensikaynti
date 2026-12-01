"""Päivämäärät. Yhteinen CRM:lle ja komponentille (ei tietokantariippuvuuksia)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import config


# Testit voivat siirtää "tätä päivää" (kokeilupolku tarkistetaan usealla päivällä).
override: date | None = None


def today_local() -> date:
    return override or datetime.now(ZoneInfo(config.TZ)).date()


def now_iso() -> str:
    return datetime.now(ZoneInfo(config.TZ)).isoformat(timespec="seconds")


def first_monday(today: date) -> date:
    """Kalenterin ensimmäinen viikko: seuraava maanantai (kuluvaa viikkoa ei enää myydä)."""
    return today + timedelta(days=7 - today.weekday())
