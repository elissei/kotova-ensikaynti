"""CRM-adapteri: komponentin ainoa yhteys asiakas- ja henkilöstötietoihin.

Lukee ja kirjoittaa vain CRM:n HTTP-rajapinnan kautta (httpx). Demossa CRM on samassa
prosessissa, joten kutsut kulkevat ASGITransportin läpi. Oikeaan järjestelmään liitettäessä
asetetaan `CRM_BASE_URL` ja `CRM_API_TOKEN`, eikä muuta koodia tarvitse muuttaa.
Vain tämä moduuli tuntee rajapinnan JSON-muodon. Muu komponentti käsittelee domain-olioita.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date

import httpx

from . import config
from .domain import Absence, Booking, Cleaner, Substitution


class CrmError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class CrmConflict(CrmError):
    def __init__(self, detail: str, conflicts: list[dict], kind: str = "version"):
        super().__init__(409, detail)
        self.conflicts = conflicts
        self.kind = kind


class CrmUnavailable(CrmError):
    """CRM ei vastannut (aikakatkaisu, yhteysvirhe)."""
    def __init__(self, detail: str = "CRM ei vastaa juuri nyt. Yritä hetken päästä uudelleen."):
        super().__init__(503, detail)


# Rajapinnan kenttien nimet käyttäjälle (validointivirheet).
FIELD_LABELS = {"name": "asiakkaan nimi", "address": "osoite", "phone": "puhelin", "goals": "tavoitteet",
                "specifics": "erityispiirteet", "dont": "älä tee", "area": "alue", "area_m2": "neliöt",
                "message": "viesti tekijälle", "service": "palvelu"}


def friendly_detail(detail) -> str:
    """Muuttaa rajapinnan virheen (myös pydanticin listamuodon) selkokieliseksi."""
    if isinstance(detail, list):
        parts = []
        for e in detail:
            loc = [str(x) for x in e.get("loc", []) if x != "body"]
            field = FIELD_LABELS.get(loc[-1] if loc else "", loc[-1] if loc else "tieto")
            limit = (e.get("ctx") or {}).get("max_length")
            if e.get("type") == "string_too_long" and limit:
                parts.append(f"{field} on liian pitkä (enintään {limit} merkkiä)")
            elif e.get("type") in ("missing", "string_too_short"):
                parts.append(f"{field} puuttuu")
            else:
                parts.append(f"{field} on virheellinen")
        return "Tarkista tiedot: " + ", ".join(parts) + "."
    return str(detail)


@dataclass
class Snapshot:
    cleaners: list[Cleaner]
    absences: list[Absence]
    bookings: list[Booking]

    def versions(self) -> dict[int, int]:
        return {c.id: c.version for c in self.cleaners}


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def to_cleaner(j: dict) -> Cleaner:
    wt, emp = j["work_time"], j["employment"]
    return Cleaner(id=j["id"], name=j["name"], home_area=j["home_area"], travel_mode=j["travel_mode"],
                   skills=frozenset(j["skills"]), pet_allergy=j["pet_allergy"], employment=emp["type"],
                   start=_d(emp["start"]), end=_d(emp["end"]), weekly_hours=float(wt["weekly_hours"]),
                   workdays=tuple(wt["workdays"]), day_start=_hm(wt["day_start"]), day_end=_hm(wt["day_end"]),
                   version=j["version"], environments=frozenset(j.get("work_environments") or ["koti"]))


def to_absence(j: dict) -> Absence:
    return Absence(cleaner_id=j["cleaner_id"], start=_d(j["start"]), end=_d(j["end"]), kind=j["kind"])


def to_booking(j: dict) -> Booking:
    return Booking(id=j["id"], cleaner_id=j["cleaner_id"], weekday=j["weekday"], start_min=j["start_min"],
                   duration_min=j["duration_min"], step_weeks=j["step_weeks"], first_date=_d(j["first_date"]),
                   end_date=_d(j["end_date"]), customer=j.get("customer_name", ""),
                   substitutions=tuple(Substitution(_d(s["date"]), s["cleaner_id"]) for s in j["substitutions"]),
                   gap_dates=tuple(_d(x) for x in j.get("gap_dates", [])),
                   customer_area=j.get("customer_area", ""), pets=bool(j.get("customer_pets")),
                   windows=bool(j.get("customer_windows")), service=j.get("service", "kotisiivous"),
                   version=j.get("version", 0))


class CrmClient:
    def __init__(self, base_url: str, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self._base_url = base_url
        self._token = token
        self._transport = transport

    @classmethod
    def for_app(cls, app) -> "CrmClient":
        if config.CRM_BASE_URL:
            return cls(config.CRM_BASE_URL, config.CRM_API_TOKEN)
        # app.state.crm_transport: testit voivat simuloida verkkovirheitä
        transport = getattr(app.state, "crm_transport", None) or httpx.ASGITransport(app=app)
        return cls("http://crm.local", config.CRM_API_TOKEN, transport)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self._base_url, transport=self._transport, timeout=10,
                                 headers={"Authorization": f"Bearer {self._token}"})

    @staticmethod
    def _check(r: httpx.Response) -> dict:
        try:
            j = r.json()
        except ValueError:
            j = None
        if r.status_code == 409 and isinstance(j, dict):
            raise CrmConflict(j.get("detail", "Versioristiriita"), j.get("conflicts", []), j.get("kind", "version"))
        if r.status_code >= 500:
            raise CrmUnavailable()
        if r.status_code >= 400:
            detail = j.get("detail", r.text) if isinstance(j, dict) else r.text
            raise CrmError(r.status_code, friendly_detail(detail))
        if not isinstance(j, dict):
            raise CrmUnavailable("CRM palautti odottamattoman vastauksen.")
        return j

    async def snapshot(self, start: date, end: date) -> Snapshot:
        rng = {"from": start.isoformat(), "to": end.isoformat()}
        try:
            async with self._client() as c:
                # Varaukset ilman ylärajaa: myös tarkistetun jakson jälkeen alkavat, koska uusi varaus
                # jatkuu toistaiseksi ja törmäisi niihin myöhemmin.
                rc, ra, rb = await asyncio.gather(c.get("/crm/api/cleaners"),
                                                  c.get("/crm/api/absences", params=rng),
                                                  c.get("/crm/api/bookings", params={"from": start.isoformat()}))
        except httpx.HTTPError:
            raise CrmUnavailable()
        # CRM palauttaa oletuksena vain voimassa olevat; perutut suodatetaan varmuuden vuoksi myös tässä,
        # jotta peruttu varaus ei koskaan kuormita kalenteria.
        return Snapshot(cleaners=[to_cleaner(x) for x in self._check(rc)["cleaners"]],
                        absences=[to_absence(x) for x in self._check(ra)["absences"]],
                        bookings=[to_booking(x) for x in self._check(rb)["bookings"]
                                  if x.get("status", "voimassa") == "voimassa"])

    async def list_bookings(self, source: str | None = None, status: str = "kaikki") -> list[dict]:
        """Varauslista (myös perutut, jos status=kaikki). Ei käytetä kalenterin laskentaan."""
        params = {"status": status} | ({"source": source} if source else {})
        try:
            async with self._client() as c:
                r = await c.get("/crm/api/bookings", params=params)
        except httpx.HTTPError:
            raise CrmUnavailable()
        return self._check(r)["bookings"]

    async def get_booking(self, booking_id: int) -> dict:
        try:
            async with self._client() as c:
                r = await c.get(f"/crm/api/bookings/{booking_id}")
        except httpx.HTTPError:
            raise CrmUnavailable()
        return self._check(r)

    async def create_booking(self, payload: dict, retries: int = 1) -> dict:
        """Uusi varaus. Jos yhteys katkeaa ja kutsussa on idempotenssiavain, yritetään kerran
        uudelleen: CRM palauttaa saman varauksen, jos ensimmäinen kutsu ehti perille."""
        attempts = 1 + (retries if payload.get("idempotency_key") else 0)
        for i in range(attempts):
            try:
                async with self._client() as c:
                    r = await c.post("/crm/api/bookings", json=payload)
                return self._check(r)
            except httpx.HTTPError:
                if i == attempts - 1:
                    raise CrmUnavailable("CRM ei vastannut. Varaus voi olla kesken: yritä uudelleen samalla "
                                         "lomakkeella, niin tuplavarausta ei synny.")
        raise CrmUnavailable()

    async def record_gap(self, booking_id: int, payload: dict, retries: int = 1) -> dict:
        """Tuuraus tai avoin tehtävä yhdelle käynnille. Sama uudelleenyritys kuin varauksessa."""
        attempts = 1 + (retries if payload.get("idempotency_key") else 0)
        for i in range(attempts):
            try:
                async with self._client() as c:
                    r = await c.post(f"/crm/api/bookings/{booking_id}/substitutions", json=payload)
                return self._check(r)
            except httpx.HTTPError:
                if i == attempts - 1:
                    raise CrmUnavailable("CRM ei vastannut. Kirjaus voi olla kesken: yritä uudelleen, "
                                         "niin tuurausta ei kirjata kahdesti.")
        raise CrmUnavailable()

    async def cancel_booking(self, booking_id: int, payload: dict, retries: int = 1) -> dict:
        """Varauksen peruminen. Sama uudelleenyritys kuin uudessa varauksessa: idempotenssiavaimen
        kanssa CRM palauttaa saman tuloksen, jos ensimmäinen kutsu ehti perille."""
        attempts = 1 + (retries if payload.get("idempotency_key") else 0)
        for i in range(attempts):
            try:
                async with self._client() as c:
                    r = await c.post(f"/crm/api/bookings/{booking_id}/cancel", json=payload)
                return self._check(r)
            except httpx.HTTPError:
                if i == attempts - 1:
                    raise CrmUnavailable("CRM ei vastannut. Peruminen voi olla kesken: yritä uudelleen, "
                                         "niin varaus perutaan vain kerran.")
        raise CrmUnavailable()
