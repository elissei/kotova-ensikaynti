"""Ilmainen arviointikäynti ennen toistuvaa sarjaa: samana viikonpäivänä ja kellonaikana viikkoa ennen.

Testit ajetaan kiinteällä "tänään"-päivällä, jotta arviointikäynnin päivä on tiedossa. Sarin ke-aamun
esimerkkivaraukset perutaan ensin CRM-rajapinnan kautta, jotta tulos ei riipu satunnaisesta täytöstä.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import clock, search
from app.crm_db import connect, init
from app.crm_seed import seed
from app.main import app
from tests.conftest import AUTH, login, page_csrf
from tests.test_search import F, MORNING, booking, cleaner, query

Q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}


@pytest.fixture
def at():
    """Asiakas tiettynä päivänä: kanta luodaan uudelleen suhteessa siihen."""
    clients = []

    def make(today: date):
        clock.override = today
        conn = connect()
        init(conn)
        seed(conn)
        conn.close()
        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        login(c)
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)
    clock.override = None


def _sari(c):
    return next(x for x in c.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"] if x["name"] == "Sari Laaksonen")


def _free_sari_wednesday_mornings(c):
    sid = _sari(c)["id"]
    for b in c.get("/crm/api/bookings", headers=AUTH).json()["bookings"]:
        if b["cleaner_id"] == sid and b["weekday"] == 2 and b["start_min"] < 11 * 60 and \
                b["start_min"] + b["duration_min"] > 8 * 60:
            r = c.post(f"/crm/api/bookings/{b['id']}/cancel", headers=AUTH, json={"expected_version": b["version"]})
            assert r.status_code == 200


def _book(c, **extra):
    tok = page_csrf(c)
    cell = c.get("/api/ruutu", params={**Q, "pv": 2, "alku": 480}).json()
    sari = next(k for k in cell["candidates"] if k["name"] == "Sari Laaksonen")
    versions = {str(sari["id"]): sari["version"]} | {str(s["cleaner_id"]): s["version"] for s in sari["substitutes"]}
    return c.post("/api/varaa", headers={"X-CSRF-Token": tok}, json={
        "query": Q, "weekday": 2, "start": 480, "cleaner_id": sari["id"], "versions": versions,
        "substitutions": [{"date": s["date"], "cleaner_id": s["cleaner_id"]} for s in sari["substitutes"]],
        "acknowledge_uncovered": True, "customer": {"name": "Arvio Asiakas"}, **extra})


def _single(c, day: str, start=480, dur=60):
    """Yksittäinen käynti Sarille suoraan CRM:ään (esim. toisen asiakkaan arvio tai muu varaus)."""
    s = _sari(c)
    return c.post("/crm/api/bookings", headers=AUTH, json={
        "customer": {"name": "Muu Asiakas", "area": "ita-helsinki"}, "cleaner_id": s["id"], "weekday": 2,
        "start_min": start, "duration_min": dur, "step_weeks": 1, "first_date": day, "end_date": day,
        "expected_versions": {str(s["id"]): s["version"]}})


MONDAY = date(2026, 12, 7)      # sarja alkaa ke 16.12., arviointikäynti ke 9.12.


def test_successful_assessment_is_shown_free_and_blocks_the_slot(at):
    c = at(MONDAY)
    _free_sari_wednesday_mornings(c)
    r = _book(c, assessment=True)
    assert r.status_code == 200, r.text
    assert "Ilmainen arviointikäynti ke 9.12. klo 8–9, hinta 0 €." in r.json()["message"]
    bid = r.json()["booking_id"]
    b = c.get(f"/crm/api/bookings/{bid}", headers=AUTH).json()
    assert b["first_date"] == "2026-12-16" and b["assessment"]["date"] == "2026-12-09"
    assert b["assessment"]["price_eur"] == 0 and b["assessment"]["duration_min"] == 60
    assert "Arviointikäynti ke 9.12. klo 8–9, ilmainen (0 €)" in c.get("/varaukset").text
    page = c.get(f"/varaus/{bid}").text
    assert page.count("ke 9.12. klo 8–9, ilmainen (0 €)") >= 2            # varauksen tiedot ja kohdekortti
    # Arviointikäynti varaa vakiotekijän: toinen käynti samaan aikaan hylätään.
    r = _single(c, "2026-12-09")
    assert r.status_code == 409 and r.json()["kind"] == "overlap"
    # Peruutus peruu myös arviointikäynnin: aika vapautuu.
    assert c.post(f"/crm/api/bookings/{bid}/cancel", headers=AUTH,
                  json={"expected_version": b["version"]}).status_code == 200
    assert _single(c, "2026-12-09").status_code == 201


def test_cleaner_not_free_offers_skip_or_shift(at):
    c = at(MONDAY)
    _free_sari_wednesday_mornings(c)
    assert _single(c, "2026-12-09", start=8 * 60 + 30, dur=60).status_code == 201   # 8.30–9.30 varattu
    r = _book(c, assessment=True)
    j = r.json()
    assert r.status_code == 422 and j["assessment_problem"] and j["can_shift"]
    assert "ke 9.12. klo 8–9" in j["error"] and "toinen asiakas" in j["error"]
    assert "30.12." in j["shift_text"] and "23.12." in j["shift_text"]
    # Vaihtoehto 1: siirrä sarjan alkua → sarja 30.12., arviointi 23.12.
    r = _book(c, assessment=True, assessment_shift=True, idempotency_key="siirto-0001")
    assert r.status_code == 200, r.text
    b = c.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["first_date"] == "2026-12-30" and b["assessment"]["date"] == "2026-12-23"


def test_cleaner_not_free_skip_books_without_assessment(at):
    c = at(MONDAY)
    _free_sari_wednesday_mornings(c)
    assert _single(c, "2026-12-09").status_code == 201
    assert _book(c, assessment=True).json()["assessment_problem"]
    r = _book(c, assessment=False)                                    # vaihtoehto 2: jätä arviointikäynti pois
    assert r.status_code == 200
    b = c.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["assessment"] is None and b["first_date"] == "2026-12-16"


def test_assessment_in_the_past_is_not_allowed(at):
    c = at(date(2026, 12, 10))      # torstai: sarja ke 16.12., arviointi olisi ke 9.12. eli mennyt
    r = _book(c, assessment=True)
    assert r.status_code == 422 and r.json()["assessment_problem"] and "mennyt" in r.json()["error"]
    assert r.json()["can_shift"]


def test_crm_checks_assessment_itself(at):
    c = at(MONDAY)
    s = _sari(c)

    def post(a_date):
        return c.post("/crm/api/bookings", headers=AUTH, json={
            "customer": {"name": "Raja Testinen", "area": "ita-helsinki"}, "cleaner_id": s["id"], "weekday": 2,
            "start_min": 7 * 60, "duration_min": 60, "step_weeks": 2, "first_date": "2026-12-16",
            "expected_versions": {str(s["id"]): s["version"]},
            "assessment": {"date": a_date, "start_min": 7 * 60, "duration_min": 60}})

    assert post("2026-12-16").status_code == 422           # ei ennen sarjaa
    assert post("2026-12-02").status_code == 422           # menneisyydessä
    r = post("2026-12-09")                                  # 7–8: ennen Sarin työpäivää (8–17)
    assert r.status_code == 422 and "työaika" in r.json()["detail"]


def test_assessment_counts_towards_hours_and_busy_time():
    b = booking(1, first=F + timedelta(days=2, weeks=1), id=3)            # sarja alkaa toisella viikolla
    b = type(b)(**{**b.__dict__, "assessment": (F + timedelta(days=2), MORNING, 60)})
    load = search.build_load([b], F, 2)
    assert load.hours[1][F] == 1 and load.is_busy(1, F + timedelta(days=2), MORNING, 60)
    ev = search.evaluate_candidate(cleaner(1, weekly_hours=3), query(duration_min=180), 2, MORNING, load, {})
    assert ev.weeks[0].reason == "varattu"                                 # arviointi samaan aikaan
    ev = search.evaluate_candidate(cleaner(1, weekly_hours=3), query(duration_min=180), 2, 12 * 60, load, {})
    assert ev.weeks[0].reason == "tunnit"                                  # 1 h + 3 h > 3 h
