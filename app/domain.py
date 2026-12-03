"""Komponentin oma tietomalli. Adapteri muuntaa CRM-rajapinnan JSONin näiksi olioiksi.

Hakulogiikka (search.py) käsittelee vain näitä luokkia, joten se ei tiedä mitään
CRM:n tietokannasta eikä HTTP:stä.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass(frozen=True)
class Cleaner:
    id: int
    name: str
    home_area: str
    travel_mode: str                 # "auto" | "julkinen"
    skills: frozenset[str]
    pet_allergy: bool
    employment: str                  # "toistaiseksi" | "maaraaikainen"
    start: date
    end: date | None
    weekly_hours: float              # tuntitoive h/vko (asiakastyö)
    workdays: tuple[int, ...]        # 0 = ma
    day_start: int                   # minuutteja keskiyöstä
    day_end: int
    version: int = 0
    # sopimuksen työympäristöt: "koti" (kotitaloudet) ja/tai "liike" (liike- ja toimitilat)
    environments: frozenset[str] = frozenset({"koti", "liike"})

    def employed_on(self, d: date) -> bool:
        return self.start <= d and (self.end is None or d <= self.end)


@dataclass(frozen=True)
class Absence:
    cleaner_id: int
    start: date
    end: date
    kind: str                        # "vuosiloma" | "talviloma" | "vapaa"

    def covers(self, d: date) -> bool:
        return self.start <= d <= self.end


@dataclass(frozen=True)
class Substitution:
    date: date
    cleaner_id: int


@dataclass(frozen=True)
class Booking:
    id: int
    cleaner_id: int
    weekday: int
    start_min: int                   # aloitus minuutteina keskiyöstä
    duration_min: int
    step_weeks: int                  # 1, 2 tai 4
    first_date: date
    end_date: date | None = None
    customer: str = ""
    substitutions: tuple[Substitution, ...] = field(default_factory=tuple)
    # Käynnit, joilla vakiotekijä ei ole paikalla (tuurattu tai avoin tehtävä).
    gap_dates: tuple[date, ...] = field(default_factory=tuple)
    # Asiakkaan tiedot tuuraajan kovia ehtoja varten (aukkojen ennakointi).
    customer_area: str = ""
    pets: bool = False
    windows: bool = False
    service: str = "kotisiivous"
    version: int = 0
    # Ilmainen arviointikäynti ennen sarjaa: vakiotekijän kertakäynti (päivä, alku min, kesto min).
    assessment: tuple[date, int, int] | None = None

    def occurs_on(self, d: date) -> bool:
        if d.weekday() != self.weekday or d < self.first_date:
            return False
        if self.end_date is not None and d > self.end_date:
            return False
        return (d - self.first_date).days % (7 * self.step_weeks) == 0

    def assignee_on(self, d: date) -> int | None:
        """Kuka tekee käynnin: tuuraaja, vakiotekijä tai ei kukaan (avoin tehtävä)."""
        for s in self.substitutions:
            if s.date == d:
                return s.cleaner_id
        return None if d in self.gap_dates else self.cleaner_id


@dataclass(frozen=True)
class Query:
    area: str
    rhythm: int                      # 4 = viikoittain, 2 = joka 2. viikko, 1 = joka 4. viikko
    phase: int                       # monesko viikko alkaen ensimmäinen käynti on (0..väli-1)
    duration_min: int
    horizon_months: int
    first_monday: date
    windows: bool = False            # asiakas haluaa ikkunanpesun
    pets: bool = False               # kotona lemmikki → eläinallergia estää
    service: str = "kotisiivous"     # config.SERVICES, vain toistuvat

    @property
    def environment(self) -> str:
        """Työympäristö, joka tekijän sopimukseen pitää kuulua (koti | liike)."""
        from . import config
        return config.SERVICES[self.service]["env"]


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())
