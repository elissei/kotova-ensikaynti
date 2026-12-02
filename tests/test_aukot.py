"""Aukkojen ennakointi nykyisille asiakkaille (/aukot): listaus, tuuraajan vahvistus, 409 ja idempotenssi."""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import clock, search
from app.crm_db import connect, init
from app.crm_seed import seed
from app.main import app
from tests.conftest import AUTH, login, page_csrf

BTN = re.compile(r'data-booking="(\d+)" data-version="(\d+)"\s+data-date="([^"]+)"'
                 r'(?: data-cleaner="(\d+)" data-cleaner-version="(\d+)")?')


def _buttons(client, weeks=8):
    page = client.get("/aukot", params={"vk": weeks}).text
    return page, [{"booking_id": int(b), "booking_version": int(v), "date": d,
                   "cleaner_id": int(c) if c else None, "cleaner_version": int(cv) if cv else None}
                  for b, v, d, c, cv in BTN.findall(page)]


def _confirm(client, tok, row, key="aukko-avain-1", **kw):
    return client.post("/api/aukot/vahvista", headers={"X-CSRF-Token": tok},
                       json={**row, "idempotency_key": key, **kw})


def _wed(k: int) -> str:
    return (clock.first_monday(clock.today_local()) + timedelta(days=2, weeks=k)).isoformat()


def test_gap_list_shows_leave_and_ending_contract_with_suggestions(client):
    login(client)
    page, rows = _buttons(client)
    assert "Outi Räsänen" in page and "poissaolo: loma" in page                    # lomaviikko lähiviikoilla
    assert "Heidi Karjalainen" in page and "määräaikainen sopimus päättyy" in page  # päättyvä sopimus
    assert any(r["cleaner_id"] for r in rows)                                       # tuuraajaehdotuksia
    assert client.get("/aukot", params={"vk": 4}).status_code == 200


def test_confirm_substitute_records_it_and_shares_site_card(client):
    login(client)
    tok = page_csrf(client)
    _, rows = _buttons(client)
    row = next(r for r in rows if r["cleaner_id"])
    r = _confirm(client, tok, row)
    assert r.status_code == 200, r.text
    b = client.get(f"/crm/api/bookings/{row['booking_id']}", headers=AUTH).json()
    assert {"date": row["date"], "cleaner_id": row["cleaner_id"]} in [
        {"date": s["date"], "cleaner_id": s["cleaner_id"]} for s in b["substitutions"]]
    assert any(g["date"] == row["date"] and g["status"] == "tuuraaja" for g in b["gaps"])
    sub_name = next(c["name"] for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
                    if c["id"] == row["cleaner_id"])
    assert sub_name in b["site_card"]["shared_with"]
    _, after = _buttons(client)
    assert not any(a["booking_id"] == row["booking_id"] and a["date"] == row["date"] for a in after)


def test_confirm_is_idempotent_and_stale_version_gives_409(client):
    login(client)
    tok = page_csrf(client)
    _, rows = _buttons(client)
    first, second = [r for r in rows if r["cleaner_id"]][:2]
    assert _confirm(client, tok, first, key="sama-avain-123").status_code == 200
    again = _confirm(client, tok, first, key="sama-avain-123")
    assert again.status_code == 200 and again.json()["replayed"]
    b = client.get(f"/crm/api/bookings/{first['booking_id']}", headers=AUTH).json()
    assert sum(1 for s in b["substitutions"] if s["date"] == first["date"]) == 1
    stale = {**second, "booking_version": second["booking_version"] - 1}
    r = _confirm(client, tok, stale, key="vanha-versio-1")
    assert r.status_code == 409 and r.json()["conflict"]
    assert "muuttui" in client.get("/aukot").text                                  # syy näkyy uudelleenhaun jälkeen
    assert client.post("/api/aukot/vahvista", json={**second, "idempotency_key": "ei-csrf-1"}).status_code == 400


def test_gap_without_substitute_becomes_open_task(client):
    login(client)
    tok = page_csrf(client)
    _, rows = _buttons(client)
    row = {**rows[0], "cleaner_id": None, "cleaner_version": None}
    assert _confirm(client, tok, row, key="avoin-tehtava-1").status_code == 200
    tasks = client.get("/crm/api/open-tasks", headers=AUTH).json()["open_tasks"]
    assert any(t["booking_id"] == row["booking_id"] and t["visit_date"] == row["date"] for t in tasks)
    page = client.get("/aukot").text
    assert "avoin tehtävä" in page


def test_crm_rejects_substitute_who_is_busy(client):
    cs = {c["name"]: c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]}
    sari, laura = cs["Sari Laaksonen"], cs["Laura Salminen"]

    def book(c):
        return client.post("/crm/api/bookings", headers=AUTH, json={
            "customer": {"name": "Aukko Testinen", "area": "ita-helsinki"}, "cleaner_id": c["id"], "weekday": 2,
            "start_min": 480, "duration_min": 180, "step_weeks": 2, "first_date": _wed(0),
            "expected_versions": {str(c["id"]): c["version"]}}).json()["booking_id"]

    s_id, _ = book(sari), book(laura)
    s = client.get(f"/crm/api/bookings/{s_id}", headers=AUTH).json()
    laura = next(c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"] if c["id"] == laura["id"])
    body = {"date": _wed(2), "cleaner_id": laura["id"], "reason_code": "poissa", "expected_version": s["version"],
            "expected_cleaner_version": laura["version"], "idempotency_key": "kiireinen-1"}
    r = client.post(f"/crm/api/bookings/{s_id}/substitutions", headers=AUTH, json=body)
    assert r.status_code == 409 and r.json()["kind"] == "overlap"                  # Laura on omalla asiakkaallaan
    r = client.post(f"/crm/api/bookings/{s_id}/substitutions", headers=AUTH,
                    json={**body, "expected_cleaner_version": laura["version"] - 1})
    assert r.status_code == 409 and r.json()["kind"] == "version"
    r = client.post(f"/crm/api/bookings/{s_id}/substitutions", headers=AUTH, json={**body, "date": _wed(1)})
    assert r.status_code == 422                                                    # ei varauksen käyntipäivä


@pytest.mark.parametrize("offset", [0, 1, 7, 14, 30, 60])
def test_seed_has_near_term_gaps_on_every_trail_date(offset):
    clock.override = date(2026, 12, 1) + timedelta(days=offset)
    conn = connect()
    init(conn)
    seed(conn)
    conn.close()
    try:
        with TestClient(app) as c:
            login(c)
            page = c.get("/aukot").text
            assert "poissaolo: loma" in page and "määräaikainen sopimus päättyy" in page
    finally:
        clock.override = None


def test_upcoming_gaps_ignores_main_cleaners_own_booking():
    from tests.test_search import F, booking, cleaner
    main = cleaner(1, "Vakio", employment="maaraaikainen", end=date(2027, 1, 15))
    sub = cleaner(2, "Tuuraaja")
    b = booking(1, step=1)                           # ke joka viikko alkaen 6.1.
    gaps = search.upcoming_gaps([main, sub], [], [b], F, 4)
    assert [(g.date, g.reason_code) for g in gaps] == [(date(2027, 1, 20), "sopimus"), (date(2027, 1, 27), "sopimus")]
    assert all(g.suggestion and g.suggestion.name == "Tuuraaja" for g in gaps)
