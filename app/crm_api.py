"""Demo-CRM:n JSON-rajapinta `/crm/api/...`.

Esittää yrityksen omaa CRM:ää/ERP:tä. Token-suojattu (Authorization: Bearer ...).

Uusi varaus (POST /bookings) suojataan kolmella tavalla:
* versiotarkistus: kutsuja kertoo, minkä version kunkin tekijän kalenterista se näki
  (versio kasvaa varauksista, poissaoloista ja työsuhteen muutoksista)
* aikojen päällekkäisyyden tarkistus: tekijällä ei saa olla toista käyntiä, joka menee ajallisesti päällekkäin
* idempotenssiavain: sama avain palauttaa saman varauksen, joten uudelleenyritys ei tee tuplaa
Tarkistukset ja kirjoitus tehdään samassa `BEGIN IMMEDIATE` -transaktiossa.

Peruminen (POST /bookings/{id}/cancel) merkitsee varauksen tilaan `peruttu` aikaleimalla, eikä
riviä poisteta, jotta historia säilyy. Perutut varaukset eivät kuormita kalenteria, eivät estä
päällekkäisyystarkistuksessa eivätkä näy avoimissa tehtävissä. Perumisessa on samat suojat kuin
uudessa varauksessa: versiotarkistus (varauksen oma versio) ja idempotenssiavain.
"""
from __future__ import annotations

import hmac
import sqlite3
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import config
from .clock import now_iso
from .crm_db import get_conn
from .crm_seed import ensure_fresh
from .recurrence import Series, first_collision

MAX_PERIOD_WEEKS = 106     # jos varaukselle annetaan päättymispäivä, enintään noin kaksi vuotta
REASON_CODES = {"ei_aloittanut", "sopimus", "poissa", "varattu", "tunnit"}
ACTIVE, CANCELLED = "voimassa", "peruttu"


def require_token(authorization: str = Header("")) -> None:
    sent = authorization.removeprefix("Bearer ").strip()
    if not sent or not hmac.compare_digest(sent.encode(), config.CRM_API_TOKEN.encode()):
        raise HTTPException(401, "Puuttuva tai virheellinen API-avain", headers={"WWW-Authenticate": "Bearer"})


def maybe_reseed(conn: sqlite3.Connection = Depends(get_conn)) -> None:
    """Luo demodatan, jos kanta on tyhjä (ja viikoittain vain, jos RESEED_WEEKLY=1)."""
    ensure_fresh(conn)


router = APIRouter(prefix="/crm/api", dependencies=[Depends(require_token), Depends(maybe_reseed)], tags=["crm"])


def _hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _cleaner_json(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "home_area": r["home_area"],
        "travel_mode": r["travel_mode"],
        "skills": [s for s in r["skills"].split(",") if s],
        "pet_allergy": bool(r["pet_allergy"]),
        "work_environments": [e for e in r["work_env"].split(",") if e],
        "employment": {"type": r["employment"], "start": r["start_date"], "end": r["end_date"]},
        "work_time": {
            "type": r["work_time"],
            "weekly_hours": r["weekly_hours"],
            "workdays": [int(x) for x in r["workdays"].split(",") if x != ""],
            "day_start": _hm(r["day_start"]),
            "day_end": _hm(r["day_end"]),
        },
        "version": r["version"],
    }


@router.get("/cleaners")
def list_cleaners(conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM cleaners ORDER BY id").fetchall()
    return {"cleaners": [_cleaner_json(r) for r in rows]}


@router.get("/absences")
def list_absences(start: date | None = Query(None, alias="from"), end: date | None = Query(None, alias="to"),
                  conn: sqlite3.Connection = Depends(get_conn)):
    sql, args = "SELECT * FROM absences WHERE 1=1", []
    if start:
        sql += " AND end_date >= ?"
        args.append(start.isoformat())
    if end:
        sql += " AND start_date <= ?"
        args.append(end.isoformat())
    rows = conn.execute(sql + " ORDER BY start_date", args).fetchall()
    return {"absences": [{"id": r["id"], "cleaner_id": r["cleaner_id"], "start": r["start_date"],
                          "end": r["end_date"], "kind": r["kind"]} for r in rows]}


class AbsenceIn(BaseModel):
    cleaner_id: int
    start: date
    end: date
    kind: str = Field(pattern="^(vuosiloma|talviloma|loma|vapaa)$")


@router.delete("/absences/{absence_id}")
def delete_absence(absence_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """Poissaolon poisto (esim. loma peruttiin). Kasvattaa tekijän versiota (trigger)."""
    row = conn.execute("SELECT cleaner_id FROM absences WHERE id = ?", (absence_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Poissaoloa ei löydy")
    conn.execute("DELETE FROM absences WHERE id = ?", (absence_id,))
    version = conn.execute("SELECT version FROM cleaners WHERE id = ?", (row["cleaner_id"],)).fetchone()[0]
    return {"absence_id": absence_id, "deleted": True, "version": version}


@router.post("/absences", status_code=201)
def create_absence(body: AbsenceIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Poissaolon kirjaus (esim. HR tai esihenkilö). Kasvattaa tekijän kalenteriversiota."""
    if body.end < body.start:
        raise HTTPException(422, "Poissaolon loppu on ennen alkua")
    if conn.execute("SELECT 1 FROM cleaners WHERE id = ?", (body.cleaner_id,)).fetchone() is None:
        raise HTTPException(422, "Tuntematon tekijä")
    aid = conn.execute("INSERT INTO absences (cleaner_id, start_date, end_date, kind) VALUES (?,?,?,?)",
                       (body.cleaner_id, body.start.isoformat(), body.end.isoformat(), body.kind)).lastrowid
    version = conn.execute("SELECT version FROM cleaners WHERE id = ?", (body.cleaner_id,)).fetchone()[0]
    return {"absence_id": aid, "version": version}


def _subs(conn, booking_id: int) -> list[dict]:
    rows = conn.execute("SELECT s.visit_date, s.cleaner_id, c.name FROM substitutions s"
                        " JOIN cleaners c ON c.id = s.cleaner_id WHERE booking_id = ? ORDER BY visit_date",
                        (booking_id,)).fetchall()
    return [{"date": r["visit_date"], "cleaner_id": r["cleaner_id"], "cleaner_name": r["name"]} for r in rows]


def _gaps(conn, booking_id: int, cancelled: bool = False) -> list[dict]:
    rows = conn.execute("SELECT g.*, c.name FROM booking_gaps g LEFT JOIN cleaners c ON c.id = g.covered_by"
                        " WHERE booking_id = ? ORDER BY visit_date", (booking_id,)).fetchall()
    return [{"date": r["visit_date"], "reason_code": r["reason_code"], "reason": r["reason"],
             "covered_by": r["covered_by"], "covered_by_name": r["name"],
             "status": CANCELLED if cancelled else ("tuuraaja" if r["covered_by"] else "avoin")} for r in rows]


def _booking_json(conn, r: sqlite3.Row, full: bool = False) -> dict:
    out = {
        "id": r["id"],
        "cleaner_id": r["cleaner_id"],
        "customer_id": r["customer_id"],
        "customer_name": r["customer_name"],
        "customer_area": r["customer_area"],
        "customer_pets": bool(r["customer_pets"]),
        "customer_windows": bool(r["customer_windows"]),
        "weekday": r["weekday"],
        "start_min": r["start_min"],
        "start": _hm(r["start_min"]),
        "end": _hm(r["start_min"] + r["duration_min"]),
        "duration_min": r["duration_min"],
        "step_weeks": r["step_weeks"],
        "service": r["service"],
        "service_label": config.SERVICES.get(r["service"], {}).get("label", r["service"]),
        "first_date": r["first_date"],
        "end_date": r["end_date"],
        "source": r["source"],
        "status": r["status"],
        "cancelled_at": r["cancelled_at"],
        "version": r["version"],
        "cleaner_name": r["cleaner_name"],
        "created_at": r["created_at"],
        "substitutions": _subs(conn, r["id"]),
        # Päivät, joina vakiotekijä ei tee käyntiä (tuurattu tai avoin tehtävä). Ei kuormita vakiotekijää.
        "gap_dates": [g["visit_date"] for g in conn.execute(
            "SELECT visit_date FROM booking_gaps WHERE booking_id = ? ORDER BY visit_date", (r["id"],))],
    }
    if full:
        c = conn.execute("SELECT * FROM customers WHERE id = ?", (r["customer_id"],)).fetchone()
        main = {"name": r["cleaner_name"]}
        gaps = _gaps(conn, r["id"], cancelled=r["status"] == CANCELLED)
        out["cancel_reason"] = r["cancel_reason"]
        out["customer"] = {"id": c["id"], "name": c["name"], "area": c["area"], "address": c["address"],
                           "phone": c["phone"], "pets": bool(c["pets"]), "windows": bool(c["windows"])}
        shared = [main["name"]] + sorted({s["cleaner_name"] for s in out["substitutions"]})
        out["site_card"] = {"goals": c["card_goals"], "specifics": c["card_specifics"], "dont": c["card_dont"],
                            "area_m2": c["card_area_m2"], "message": c["card_message"], "shared_with": shared}
        out["main_employment"] = {"start": r["main_start"], "contract_end": r["main_contract_end"]}
        out["acknowledged"] = {"late_start": bool(r["ack_start"]), "contract_end": bool(r["ack_contract"]),
                               "uncovered_visits": bool(r["ack_uncovered"])}
        out["gaps"] = gaps
        out["open_tasks"] = [g for g in gaps if g["status"] == "avoin"]   # perutulla ei avoimia tehtäviä
    return out


BOOKING_SQL = ("SELECT b.*, cu.name AS customer_name, cu.area AS customer_area, cu.pets AS customer_pets,"
               " cu.windows AS customer_windows, cl.name AS cleaner_name FROM bookings b"
               " JOIN customers cu ON cu.id = b.customer_id JOIN cleaners cl ON cl.id = b.cleaner_id")


@router.get("/bookings")
def list_bookings(start: date | None = Query(None, alias="from"), end: date | None = Query(None, alias="to"),
                  status: str = Query(ACTIVE, pattern="^(voimassa|peruttu|kaikki)$"),
                  source: str | None = Query(None, max_length=40),
                  conn: sqlite3.Connection = Depends(get_conn)):
    """Toistuvat varaukset, jotka ovat voimassa annetulla välillä.

    Oletuksena vain voimassa olevat (kalenterin kuormitus). `status=kaikki` tuo myös perutut
    (esim. lista tehdyistä varauksista), ja `source` rajaa varaukset lähteen mukaan."""
    sql, args = BOOKING_SQL + " WHERE 1=1", []
    if status != "kaikki":
        sql += " AND b.status = ?"
        args.append(status)
    if source:
        sql += " AND b.source = ?"
        args.append(source)
    if start:
        sql += " AND (b.end_date IS NULL OR b.end_date >= ?)"
        args.append(start.isoformat())
    if end:
        sql += " AND b.first_date <= ?"
        args.append(end.isoformat())
    rows = conn.execute(sql + " ORDER BY b.id", args).fetchall()
    return {"bookings": [_booking_json(conn, r) for r in rows]}


@router.get("/bookings/{booking_id}")
def get_booking(booking_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    r = conn.execute(BOOKING_SQL + " WHERE b.id = ?", (booking_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "Varausta ei löydy")
    return _booking_json(conn, r, full=True)


@router.get("/open-tasks")
def open_tasks(conn: sqlite3.Connection = Depends(get_conn)):
    """Käynnit, joille ei ole tekijää: toimiston työjono."""
    rows = conn.execute(
        "SELECT g.visit_date, g.reason_code, g.reason, b.id AS booking_id, b.start_min, cu.name AS customer_name,"
        " c.name AS cleaner_name FROM booking_gaps g JOIN bookings b ON b.id = g.booking_id"
        " JOIN customers cu ON cu.id = b.customer_id JOIN cleaners c ON c.id = b.cleaner_id"
        " WHERE g.covered_by IS NULL AND b.status = 'voimassa' ORDER BY g.visit_date").fetchall()
    return {"open_tasks": [dict(r) for r in rows]}


# ------------------------------------------------------------------ uusi varaus

class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    area: str
    address: str = Field("", max_length=200)
    phone: str = Field("", max_length=40)
    pets: bool = False
    windows: bool = False


class SiteCardIn(BaseModel):
    goals: str = Field("", max_length=1000)
    specifics: str = Field("", max_length=1000)
    dont: str = Field("", max_length=1000)
    area_m2: int | None = Field(None, ge=1, le=config.MAX_AREA_M2)   # liike- ja toimitilat
    message: str = Field("", max_length=1000)                       # vapaa viesti tekijälle


class SubstitutionIn(BaseModel):
    date: date
    cleaner_id: int


class GapIn(BaseModel):
    date: date
    reason_code: str
    reason: str = Field("", max_length=200)


class BookingIn(BaseModel):
    customer: CustomerIn
    service: str = config.DEFAULT_SERVICE
    site_card: SiteCardIn = SiteCardIn()
    cleaner_id: int
    weekday: int = Field(ge=0, le=4)
    # Aloitus minuutteina keskiyöstä. CRM hyväksyy minkä tahansa 15 minuutin aloituksen.
    start_min: int = Field(ge=0, le=24 * 60 - 60)
    duration_min: int = Field(ge=60, le=180)
    step_weeks: int
    first_date: date
    substitutions: list[SubstitutionIn] = []
    # Vakiotekijän puuttuvat käynnit syineen. Käynti, jolle ei ole tuuraajaa, on avoin tehtävä.
    gaps: list[GapIn] = []
    acknowledge_start: bool = False
    acknowledge_contract: bool = False
    acknowledge_uncovered: bool = False
    # tekijän id (merkkijonona, koska JSON) → kalenterin versio, jonka kutsuja näki
    expected_versions: dict[str, int]
    # Varaus jatkuu toistaiseksi (None). Integraatio voi antaa päättymispäivän, jos asiakkuuden loppu
    # tiedetään. Päällekkäisyys tarkistetaan joka tapauksessa koko varauksen ajalta ilman ylärajaa.
    end_date: date | None = None
    idempotency_key: str | None = Field(None, min_length=8, max_length=64)


def _occurs(first: date, step: int, end: date | None, d: date) -> bool:
    return d >= first and (end is None or d <= end) and (d - first).days % (7 * step) == 0


def series_of(conn, r: sqlite3.Row) -> Series:
    """Olemassa oleva varaus sarjana: tuuraukset varaavat tuuraajan, aukkopäivinä vakiotekijä on vapaa."""
    subs = tuple((date.fromisoformat(x["visit_date"]), x["cleaner_id"]) for x in conn.execute(
        "SELECT visit_date, cleaner_id FROM substitutions WHERE booking_id = ?", (r["id"],)))
    gaps = frozenset(date.fromisoformat(g["visit_date"]) for g in conn.execute(
        "SELECT visit_date FROM booking_gaps WHERE booking_id = ?", (r["id"],)))
    return Series(date.fromisoformat(r["first_date"]), r["step_weeks"],
                  date.fromisoformat(r["end_date"]) if r["end_date"] else None, r["cleaner_id"], gaps, subs)


def overlaps(conn, weekday: int, start_min: int, duration_min: int, new: Series,
             skip_booking: int | None = None) -> list[dict]:
    """Törmääkö uusi sarja jonkin voimassa olevan varauksen kanssa: sama tekijä, sama viikonpäivä,
    ajallisesti päällekkäinen käynti. Tarkistus ilman ylärajaa (app/recurrence.py), koska varaukset
    jatkuvat toistaiseksi. Aikavälien sääntö on sama kuin hakulogiikassa (config.overlaps)."""
    rows = conn.execute("SELECT id, cleaner_id, first_date, step_weeks, end_date FROM bookings"
                        " WHERE weekday = ? AND status = 'voimassa' AND start_min < ? AND start_min + duration_min > ?",
                        (weekday, start_min + duration_min, start_min)).fetchall()
    out = []
    for r in rows:
        if r["id"] == skip_booking:
            continue
        d = first_collision(new, series_of(conn, r))
        if d is not None:
            out.append({"cleaner_id": new.worker(d), "date": d.isoformat(), "booking_id": r["id"]})
    return sorted(out, key=lambda o: o["date"])


def _validate_gaps(body: BookingIn) -> dict[date, int]:
    """Puuttuvat käynnit, tuuraajat ja vahvistukset. Palauttaa tuuraajat päivittäin."""
    gap_dates = {g.date for g in body.gaps}
    if len(gap_dates) != len(body.gaps):
        raise HTTPException(422, "Sama käynti on merkitty puuttuvaksi kahdesti")
    for g in body.gaps:
        if g.reason_code not in REASON_CODES:
            raise HTTPException(422, f"Tuntematon syykoodi {g.reason_code}")
        if not _occurs(body.first_date, body.step_weeks, body.end_date, g.date):
            raise HTTPException(422, f"{g.date} ei ole tämän varauksen käyntipäivä")
    sub_by_date = {}
    for s in body.substitutions:
        if s.date not in gap_dates or s.date in sub_by_date or s.cleaner_id == body.cleaner_id:
            raise HTTPException(422, f"Tuuraaja {s.date}: käynti ei ole vakiotekijältä puuttuva tai on jo tuurattu")
        sub_by_date[s.date] = s.cleaner_id
    codes = {g.reason_code for g in body.gaps}
    if "ei_aloittanut" in codes and not body.acknowledge_start:
        raise HTTPException(422, "Vakiotekijän työsuhde alkaa myöhemmin: vahvistus puuttuu")
    if "sopimus" in codes and not body.acknowledge_contract:
        raise HTTPException(422, "Vakiotekijän määräaikainen sopimus päättyy kesken: vahvistus puuttuu")
    if any(g.date not in sub_by_date for g in body.gaps) and not body.acknowledge_uncovered:
        raise HTTPException(422, "Osa käynneistä jää ilman tekijää: vahvistus puuttuu")

    return sub_by_date


@router.post("/bookings", status_code=201)
def create_booking(body: BookingIn, conn: sqlite3.Connection = Depends(get_conn)):
    if body.step_weeks not in (1, 2, 4):
        raise HTTPException(422, "Rytmin pitää olla 1, 2 tai 4 viikkoa")
    if body.first_date.weekday() != body.weekday:
        raise HTTPException(422, "Ensimmäinen käynti ei osu valitulle viikonpäivälle")
    if body.end_date is not None and not (
            body.first_date <= body.end_date <= body.first_date + timedelta(weeks=MAX_PERIOD_WEEKS)):
        raise HTTPException(422, "Päättymispäivä on ennen alkua tai yli kahden vuoden päässä")
    if body.start_min % 15 or body.start_min + body.duration_min > 24 * 60:
        raise HTTPException(422, "Aloitusajan pitää olla 15 minuutin välein ja käynnin saman päivän aikana")
    if body.customer.area not in config.AREAS:
        raise HTTPException(422, "Tuntematon alue")
    service = config.SERVICES.get(body.service)
    if service is None:
        raise HTTPException(422, "Tuntematon palvelu")
    if not service["recurring"]:
        raise HTTPException(422, f"{service['label']} on kertaluonteinen palvelu, eikä sitä voi varata toistuvana")
    if service["env"] == "liike" and body.site_card.area_m2 is None:
        raise HTTPException(422, "Liike- tai toimitilan neliöt puuttuvat")
    involved = {body.cleaner_id} | {s.cleaner_id for s in body.substitutions}
    missing = [i for i in involved if str(i) not in body.expected_versions]
    if missing:
        raise HTTPException(422, f"Kalenteriversio puuttuu tekijöiltä {sorted(missing)}")
    conn.execute("BEGIN IMMEDIATE")   # kirjoituslukko: tarkistukset ja kirjoitus samassa transaktiossa
    try:
        if body.idempotency_key:
            prev = conn.execute("SELECT id, customer_id FROM bookings WHERE idempotency_key = ?",
                                (body.idempotency_key,)).fetchone()
            if prev is not None:
                conn.execute("ROLLBACK")
                return JSONResponse(status_code=200, content={
                    "booking_id": prev["id"], "customer_id": prev["customer_id"], "replayed": True})
        marks = ",".join("?" * len(involved))
        rows = conn.execute(f"SELECT id, name, version, start_date, end_date, work_env FROM cleaners"
                            f" WHERE id IN ({marks})", list(involved)).fetchall()
        if len(rows) != len(involved):
            conn.execute("ROLLBACK")
            raise HTTPException(422, "Tuntematon tekijä")
        wrong_env = [r["name"] for r in rows if service["env"] not in r["work_env"].split(",")]
        if wrong_env:
            conn.execute("ROLLBACK")
            raise HTTPException(422, f"Sopimukseen ei kuulu {config.ENVIRONMENTS[service['env']]}: "
                                     f"{', '.join(sorted(wrong_env))}")
        names = {r["id"]: r["name"] for r in rows}
        conflicts = [{"cleaner_id": r["id"], "name": r["name"], "expected": body.expected_versions[str(r["id"])],
                      "current": r["version"]}
                     for r in rows if body.expected_versions[str(r["id"])] != r["version"]]
        if conflicts:
            conn.execute("ROLLBACK")
            return JSONResponse(status_code=409, content={
                "kind": "version", "conflicts": conflicts,
                "detail": "Kalenteri on muuttunut sen jälkeen, kun haku tehtiin. Hae tilanne uudelleen."})
        try:
            sub_by_date = _validate_gaps(body)
        except HTTPException:
            conn.execute("ROLLBACK")
            raise
        gap_dates = {g.date for g in body.gaps}

        # Uusi varaus sarjana: jatkuu toistaiseksi, aukkopäivinä vakiotekijä on vapaa ja tuuraaja varattu.
        new = Series(body.first_date, body.step_weeks, body.end_date, body.cleaner_id, frozenset(gap_dates),
                     tuple(sorted(sub_by_date.items())))
        found = overlaps(conn, body.weekday, body.start_min, body.duration_min, new)
        if found:
            conn.execute("ROLLBACK")
            for o in found:
                o["name"] = names[o["cleaner_id"]]
            first = found[0]
            return JSONResponse(status_code=409, content={
                "kind": "overlap", "conflicts": found,
                "detail": f"Tekijällä {first['name']} on jo käynti samaan aikaan {first['date']} alkaen "
                          f"(varaus jatkuu toistaiseksi, joten myöhemminkin alkava toinen asiakas estää)."})

        main = next(r for r in rows if r["id"] == body.cleaner_id)
        now = now_iso()
        c, sc = body.customer, body.site_card
        cust = conn.execute(
            "INSERT INTO customers (name, area, address, phone, pets, windows, card_goals, card_specifics,"
            " card_dont, card_area_m2, card_message, created_at, source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'ensikaynti')",
            (c.name.strip(), c.area, c.address.strip(), c.phone.strip(), int(c.pets), int(c.windows),
             sc.goals.strip(), sc.specifics.strip(), sc.dont.strip(), sc.area_m2, sc.message.strip(),
             now)).lastrowid
        bid = conn.execute(
            "INSERT INTO bookings (customer_id, cleaner_id, weekday, start_min, duration_min, step_weeks, first_date,"
            " end_date, created_at, source, idempotency_key, main_start, main_contract_end, ack_start,"
            " ack_contract, ack_uncovered, service) VALUES (?,?,?,?,?,?,?,?,?,'ensikaynti',?,?,?,?,?,?,?)",
            (cust, body.cleaner_id, body.weekday, body.start_min, body.duration_min, body.step_weeks,
             body.first_date.isoformat(), body.end_date.isoformat() if body.end_date else None, now, body.idempotency_key, main["start_date"], main["end_date"],
             int(body.acknowledge_start), int(body.acknowledge_contract),
             int(body.acknowledge_uncovered), body.service)).lastrowid
        for d, cid in sub_by_date.items():
            conn.execute("INSERT INTO substitutions (booking_id, visit_date, cleaner_id) VALUES (?,?,?)",
                         (bid, d.isoformat(), cid))
        for g in body.gaps:
            conn.execute("INSERT INTO booking_gaps (booking_id, visit_date, reason_code, reason, covered_by)"
                         " VALUES (?,?,?,?,?)", (bid, g.date.isoformat(), g.reason_code, g.reason,
                                                 sub_by_date.get(g.date)))
        conn.execute(f"UPDATE cleaners SET version = version + 1 WHERE id IN ({marks})", list(involved))
        versions = {str(r["id"]): r["version"] for r in conn.execute(
            f"SELECT id, version FROM cleaners WHERE id IN ({marks})", list(involved))}
        conn.execute("COMMIT")
    except HTTPException:
        raise
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {"booking_id": bid, "customer_id": cust, "versions": versions,
            "open_tasks": sum(1 for g in body.gaps if g.date not in sub_by_date)}


# ------------------------------------------------------------------ peruminen

class CancelIn(BaseModel):
    # varauksen versio, jonka kutsuja näki (GET /bookings/{id} → version)
    expected_version: int
    idempotency_key: str | None = Field(None, min_length=8, max_length=64)
    reason: str = Field("", max_length=200)


@router.post("/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: int, body: CancelIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Varauksen peruminen (soft delete): tila `peruttu`, aikaleima ja syy. Rivi, tuuraukset ja
    puuttuvat käynnit jäävät historiaan, mutta eivät enää kuormita kalenteria.

    POST eikä DELETE, koska kyse on tilasiirtymästä: varaus on olemassa perumisen jälkeenkin
    (GET palauttaa sen), ja kutsussa kulkee runko (versio, idempotenssiavain, syy), jota
    DELETE-kutsuissa ei kaikkialla tueta."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute(BOOKING_SQL + " WHERE b.id = ?", (booking_id,)).fetchone()
        if r is None:
            conn.execute("ROLLBACK")
            raise HTTPException(404, "Varausta ei löydy")
        info = {"booking_id": r["id"], "customer_name": r["customer_name"], "cleaner_name": r["cleaner_name"],
                "weekday": r["weekday"], "start_min": r["start_min"], "duration_min": r["duration_min"],
                "step_weeks": r["step_weeks"]}
        if r["status"] == CANCELLED:
            # Jo peruttu: idempotentti vastaus. Tarkistetaan ennen versiota, koska peruminen kasvattaa
            # versiota ja uudelleenyritys vanhalla versiolla saisi muuten 409:n.
            conn.execute("ROLLBACK")
            same = bool(body.idempotency_key) and body.idempotency_key == r["cancel_key"]
            return {**info, "status": CANCELLED, "cancelled_at": r["cancelled_at"], "version": r["version"],
                    "replayed": same, "already_cancelled": not same}
        if body.idempotency_key and conn.execute("SELECT 1 FROM bookings WHERE cancel_key = ?",
                                                 (body.idempotency_key,)).fetchone():
            conn.execute("ROLLBACK")
            raise HTTPException(422, "Sama perumisen tunniste on jo käytetty toisessa varauksessa")
        if r["version"] != body.expected_version:
            conn.execute("ROLLBACK")
            return JSONResponse(status_code=409, content={
                "kind": "version",
                "conflicts": [{"booking_id": r["id"], "name": r["cleaner_name"], "expected": body.expected_version,
                               "current": r["version"]}],
                "detail": "Varausta on muutettu sen jälkeen, kun se haettiin. Hae tilanne uudelleen."})
        now = now_iso()
        conn.execute("UPDATE bookings SET status = ?, cancelled_at = ?, cancel_reason = ?, cancel_key = ?"
                     " WHERE id = ?", (CANCELLED, now, body.reason.strip(), body.idempotency_key, booking_id))
        involved = {r["cleaner_id"]} | {s["cleaner_id"] for s in _subs(conn, booking_id)}
        marks = ",".join("?" * len(involved))
        # Vapautuneet viikot muuttavat tekijöiden kalenteria: versio kasvaa, jotta auki olevat haut huomaavat sen.
        conn.execute(f"UPDATE cleaners SET version = version + 1 WHERE id IN ({marks})", list(involved))
        versions = {str(x["id"]): x["version"] for x in conn.execute(
            f"SELECT id, version FROM cleaners WHERE id IN ({marks})", list(involved))}
        new_version = conn.execute("SELECT version FROM bookings WHERE id = ?", (booking_id,)).fetchone()[0]
        conn.execute("COMMIT")
    except HTTPException:
        raise
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {**info, "status": CANCELLED, "cancelled_at": now, "version": new_version, "versions": versions,
            "replayed": False, "already_cancelled": False}


# ------------------------------------------------------------------ aukkojen ennakointi: tuuraus tai avoin tehtävä

class GapActionIn(BaseModel):
    date: date
    cleaner_id: int | None = None          # tuuraaja; None = kirjataan avoimeksi tehtäväksi
    reason_code: str
    reason: str = Field("", max_length=200)
    expected_version: int                  # varauksen versio, jonka kutsuja näki
    expected_cleaner_version: int | None = None
    idempotency_key: str | None = Field(None, min_length=8, max_length=64)


def substitute_problem(conn, c: sqlite3.Row, r: sqlite3.Row, day: date) -> str | None:
    """Tuuraajan kovat ehdot CRM:ssä: ei luoteta kutsujaan. Sama sisältö kuin hakulogiikan
    static_check ja week_check (matkaa lukuun ottamatta, koska CRM ei tunne reititystä)."""
    if day < date.fromisoformat(c["start_date"]) or (c["end_date"] and day > date.fromisoformat(c["end_date"])):
        return "työsuhde ei ole voimassa"
    if conn.execute("SELECT 1 FROM absences WHERE cleaner_id = ? AND start_date <= ? AND end_date >= ?",
                    (c["id"], day.isoformat(), day.isoformat())).fetchone():
        return "poissa"
    if str(r["weekday"]) not in c["workdays"].split(","):
        return "ei työpäivä"
    if c["day_start"] > r["start_min"] or c["day_end"] < r["start_min"] + r["duration_min"]:
        return "työaika ei sovi"
    env = config.SERVICES.get(r["service"], {}).get("env", "koti")
    if env not in c["work_env"].split(","):
        return f"sopimukseen ei kuulu {config.ENVIRONMENTS[env]}"
    if r["customer_windows"] and "ikkunat" not in c["skills"].split(","):
        return "ei ikkunanpesua"
    if r["customer_pets"] and c["pet_allergy"]:
        return "eläinallergia"
    return None


def substitute_hours_problem(conn, c: sqlite3.Row, r: sqlite3.Row, day: date) -> str | None:
    """Viikon tunnit: kaikki voimassa olevat käynnit, jotka tekijä tekee samalla viikolla, + tämä käynti."""
    monday = day - timedelta(days=day.weekday())
    hours = 0.0
    for b in conn.execute("SELECT id, cleaner_id, first_date, step_weeks, end_date, weekday, duration_min"
                          " FROM bookings WHERE status = 'voimassa'"):
        d = monday + timedelta(days=b["weekday"])
        ser = series_of(conn, b)
        if ser.occurs(d) and ser.worker(d) == c["id"]:
            hours += b["duration_min"] / 60
    if hours + r["duration_min"] / 60 > c["weekly_hours"] + 1e-9:
        return f"tuntitoive ylittyisi (viikolla jo {hours:g} h / {c['weekly_hours']:g} h)"
    return None


@router.post("/bookings/{booking_id}/substitutions")
def record_gap(booking_id: int, body: GapActionIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Yhden käynnin aukko olemassa olevaan varaukseen: tuuraaja (kohdekortti jaetaan hänelle) tai avoin
    tehtävä. Suojat kuten varauksessa: varauksen ja tuuraajan versio, päällekkäisyys ilman ylärajaa
    ja idempotenssiavain."""
    if body.reason_code not in REASON_CODES:
        raise HTTPException(422, f"Tuntematon syykoodi {body.reason_code}")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if body.idempotency_key:
            prev = conn.execute("SELECT * FROM gap_actions WHERE key = ?", (body.idempotency_key,)).fetchone()
            if prev is not None:
                conn.execute("ROLLBACK")
                return {"booking_id": prev["booking_id"], "date": prev["visit_date"], "covered_by": prev["cleaner_id"],
                        "replayed": True}
        r = conn.execute(BOOKING_SQL + " WHERE b.id = ?", (booking_id,)).fetchone()
        if r is None:
            conn.execute("ROLLBACK")
            raise HTTPException(404, "Varausta ei löydy")
        if r["status"] != ACTIVE:
            conn.execute("ROLLBACK")
            raise HTTPException(422, "Varaus on peruttu")
        series = series_of(conn, r)
        if not series.occurs(body.date):
            conn.execute("ROLLBACK")
            raise HTTPException(422, f"{body.date} ei ole tämän varauksen käyntipäivä")
        current_sub = next((cid for d, cid in series.subs if d == body.date), None)
        if current_sub is not None and current_sub == body.cleaner_id:
            conn.execute("ROLLBACK")
            return JSONResponse(status_code=409, content={
                "kind": "covered", "conflicts": [{"booking_id": booking_id, "date": body.date.isoformat()}],
                "detail": "Käynnillä on jo tämä tuuraaja. Hae tilanne uudelleen."})
        if r["version"] != body.expected_version:
            conn.execute("ROLLBACK")
            return JSONResponse(status_code=409, content={
                "kind": "version",
                "conflicts": [{"booking_id": booking_id, "name": r["cleaner_name"], "expected": body.expected_version,
                               "current": r["version"]}],
                "detail": "Varausta on muutettu sen jälkeen, kun se haettiin. Hae tilanne uudelleen."})
        involved = [r["cleaner_id"]]
        if body.cleaner_id is not None:
            c = conn.execute("SELECT * FROM cleaners WHERE id = ?", (body.cleaner_id,)).fetchone()
            if c is None or c["id"] == r["cleaner_id"]:
                conn.execute("ROLLBACK")
                raise HTTPException(422, "Tuntematon tuuraaja tai sama kuin vakiotekijä")
            problem = substitute_problem(conn, c, r, body.date)
            if problem:
                conn.execute("ROLLBACK")
                raise HTTPException(422, f"{c['name']} ei voi tuurata {body.date}: {problem}")
            if body.expected_cleaner_version != c["version"]:
                conn.execute("ROLLBACK")
                return JSONResponse(status_code=409, content={
                    "kind": "version", "conflicts": [{"cleaner_id": c["id"], "name": c["name"],
                                                      "expected": body.expected_cleaner_version,
                                                      "current": c["version"]}],
                    "detail": "Tuuraajan kalenteri on muuttunut. Hae tilanne uudelleen."})
            single = Series(body.date, 1, body.date, c["id"])
            found = overlaps(conn, r["weekday"], r["start_min"], r["duration_min"], single, skip_booking=booking_id)
            if found:
                conn.execute("ROLLBACK")
                return JSONResponse(status_code=409, content={
                    "kind": "overlap", "conflicts": [{**o, "name": c["name"]} for o in found],
                    "detail": f"{c['name']}: on jo käynti samaan aikaan {body.date}."})
            problem = substitute_hours_problem(conn, c, r, body.date)
            if problem:
                conn.execute("ROLLBACK")
                raise HTTPException(422, f"{c['name']} ei voi tuurata {body.date}: {problem}")
            involved.append(c["id"])
        d = body.date.isoformat()
        gap = conn.execute("SELECT id FROM booking_gaps WHERE booking_id = ? AND visit_date = ?",
                           (booking_id, d)).fetchone()
        if gap is None:
            conn.execute("INSERT INTO booking_gaps (booking_id, visit_date, reason_code, reason, covered_by)"
                         " VALUES (?,?,?,?,?)", (booking_id, d, body.reason_code, body.reason, body.cleaner_id))
        else:   # jo kirjattu aukko: säilytetään alkuperäinen syy, merkitään tuuraaja (tai avoin)
            conn.execute("UPDATE booking_gaps SET covered_by = ? WHERE id = ?", (body.cleaner_id, gap["id"]))
        if current_sub is not None:
            # Aiempi tuuraaja ei pääse (esim. uusi poissaolo): hänet vapautetaan tältä käynniltä.
            conn.execute("DELETE FROM substitutions WHERE booking_id = ? AND visit_date = ?", (booking_id, d))
            involved.append(current_sub)
        if body.cleaner_id is not None:
            conn.execute("INSERT INTO substitutions (booking_id, visit_date, cleaner_id) VALUES (?,?,?)",
                         (booking_id, d, body.cleaner_id))
        # Aukon kirjaus muuttaa varausta ja kummankin tekijän kalenteria.
        conn.execute("UPDATE bookings SET version = version + 1 WHERE id = ?", (booking_id,))
        marks = ",".join("?" * len(involved))
        conn.execute(f"UPDATE cleaners SET version = version + 1 WHERE id IN ({marks})", involved)
        if body.idempotency_key:
            conn.execute("INSERT INTO gap_actions (key, booking_id, visit_date, cleaner_id, created_at)"
                         " VALUES (?,?,?,?,?)", (body.idempotency_key, booking_id, d, body.cleaner_id, now_iso()))
        version = conn.execute("SELECT version FROM bookings WHERE id = ?", (booking_id,)).fetchone()[0]
        conn.execute("COMMIT")
    except HTTPException:
        raise
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {"booking_id": booking_id, "date": d, "covered_by": body.cleaner_id, "version": version,
            "replayed": False}
