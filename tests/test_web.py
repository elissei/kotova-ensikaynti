"""Komponentin web-puoli: kirjautuminen, JSON-reitit ja varaus CRM:n kautta."""
import itertools
from datetime import date, timedelta
import re
from pathlib import Path

from app import config
from tests.conftest import AUTH, login, page_csrf

Q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}


def test_login_required(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/api/kalenteri").status_code == 401
    assert client.post("/api/varaa", json={}).status_code == 401


def test_wrong_password_and_unknown_user(client):
    assert "Väärä tunnus tai salasana" in login(client, password="x").text
    assert "Väärä tunnus tai salasana" in login(client, user="admin").text
    r = client.post("/login", data={"username": "demo", "password": "testisalasana"})
    assert r.status_code == 400   # ei CSRF-tarkistetta


def test_login_and_grid(client):
    r = login(client)
    assert "Asiakkaan alue" in r.text
    g = client.get("/api/kalenteri", params=Q).json()
    # 3 h:n käynti: aloitukset 8.00–14.00 (7 riviä) × 5 päivää; 2 h:n käynnillä 8 riviä.
    assert [r["label"] for r in g["rows"]] == ["8.00", "9.00", "10.00", "11.00", "12.00", "13.00", "14.00"]
    assert len(g["cells"]) == 35 and {c["status"] for c in g["cells"]} <= {"green", "yellow", "red"}
    assert len(client.get("/api/kalenteri", params={**Q, "kesto": "120"}).json()["cells"]) == 40
    # Aloitus, joka ei kuulu valitun keston riveihin, hylätään (15.00 + 3 h ylittää päivän).
    assert client.get("/api/ruutu", params={**Q, "pv": 2, "alku": 900}).status_code == 422
    assert client.get("/api/ruutu", params={**Q, "kesto": "120", "pv": 2, "alku": 900}).status_code == 200
    assert [p["label"][:8] for p in g["phases"]] == ["A-viikot", "B-viikot"]
    assert "Itä-Helsinki" in g["title"]


def test_booking_requires_csrf(client):
    login(client)
    r = client.post("/api/varaa", json={"weekday": 2, "start": 480, "cleaner_id": 1})
    assert r.status_code == 400


def _cell(client, wd, st, **q):
    return client.get("/api/ruutu", params={**Q, **q, "pv": wd, "alku": st}).json()


def _book(client, tok, cell, cand, subs=True, **extra):
    versions = {str(cand["id"]): cand["version"]}
    chosen = cand["substitutes"] if subs else []
    for s in chosen:
        versions[str(s["cleaner_id"])] = s["version"]
    body = {"query": extra.pop("query", Q), "weekday": cell["cell"]["weekday"], "start": cell["cell"]["start"],
            "cleaner_id": cand["id"], "versions": versions,
            "substitutions": [{"date": s["date"], "cleaner_id": s["cleaner_id"]} for s in chosen],
            "customer": {"name": "Aino Testinen", "address": "Mallitie 1", "phone": "040 000 0000"},
            "site_card": {"goals": "kylpyhuone", "specifics": "koira", "dont": "ei hajusteita"}, **extra}
    return client.post("/api/varaa", json=body, headers={"X-CSRF-Token": tok})


def test_booking_flow_updates_grid_and_crm(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client, 2, 480)
    assert cell["cell"]["status"] == "green"
    before = cell["cell"]["count"]
    best = cell["candidates"][0]
    r = _book(client, tok, cell, best)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] and best["name"] in j["message"]
    after = next(c for c in client.get("/api/kalenteri", params=Q).json()["cells"]
                 if c["weekday"] == 2 and c["start"] == 480)
    assert after["count"] == before - 1
    crm = client.get(f"/crm/api/bookings/{j['booking_id']}", headers=AUTH).json()
    assert crm["cleaner_name"] == best["name"] and crm["site_card"]["goals"] == "kylpyhuone"
    page = client.get(j["url"]).text
    assert "Aino Testinen" in page and "Rajapinnan vastaus" in page


def test_stale_versions_give_conflict(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client, 2, 480)
    best = cell["candidates"][0]
    assert _book(client, tok, cell, best).status_code == 200
    r = _book(client, tok, cell, best)        # samat, nyt vanhentuneet versiot
    assert r.status_code == 409 and r.json()["conflict"] and best["name"] in r.json()["error"]


def test_ineligible_cleaner_is_rejected(client):
    login(client)
    tok = page_csrf(client)
    red = _cell(client, 4, 840)
    assert red["cell"]["status"] == "red" and red["candidates"] == []
    green = _cell(client, 2, 480)
    r = _book(client, tok, red, green["candidates"][0])
    assert r.status_code == 422


def test_contract_end_needs_acknowledgement(client):
    login(client)
    tok = page_csrf(client)
    # Määräaikaisia on sekä kotisiivouksessa että toimistosiivouksessa; haetaan ensimmäinen.
    services = (("toimistosiivous", {"site_card": {"area_m2": 200}}), ("kotisiivous", {}))
    for (palvelu, card), janne in itertools.product(services, ("3", "6")):
        q = {**Q, "janne": janne, "palvelu": palvelu}
        for wd in range(5):
            for st in config.start_rows(180):
                cell = _cell(client, wd, st, janne=janne, palvelu=palvelu)
                cand = next((c for c in cell["candidates"] if c["contract_gap_reason"] == "sopimus"), None)
                if cand:
                    assert "päättyy" in cand["contract_warning"]
                    r = _book(client, tok, cell, cand, query=q, acknowledge_uncovered=True, **card)
                    assert r.status_code == 422 and "Määräaikainen" in r.json()["error"]
                    r = _book(client, tok, cell, cand, query=q, acknowledge_contract=True,
                              acknowledge_uncovered=True, **card)
                    assert r.status_code == 200, r.text
                    crm = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
                    assert crm["acknowledged"]["contract_end"] and crm["main_employment"]["contract_end"]
                    assert crm["open_tasks"] and all(t["reason_code"] == "sopimus" for t in crm["open_tasks"]
                                                     if t["reason_code"] != "poissa")
                    return
    raise AssertionError("ei ehdokasta, jonka määräaikainen sopimus päättyy kesken jakson")


def test_password_has_no_literal_default():
    src = (Path(__file__).resolve().parents[1] / "app" / "config.py").read_text(encoding="utf-8")
    assert re.search(r'DEMO_PASSWORD"\s*,\s*"', src) is None


def test_change_made_through_crm_api_is_seen_on_next_fetch(client):
    """Komponentilla ei ole omaa kopiota: toisen järjestelmän tekemä muutos näkyy seuraavassa haussa."""
    login(client)
    cell = _cell(client, 2, 480)
    before = cell["cell"]["count"]
    best = cell["candidates"][0]
    # Joku muu (esim. toimisto ERP:ssä) varaa saman tekijän samaan aikaan suoraan CRM-rajapinnan kautta.
    r = client.post("/crm/api/bookings", headers=AUTH, json={
        "customer": {"name": "Toimiston asiakas", "area": "ita-helsinki"}, "cleaner_id": best["id"],
        "weekday": 2, "start_min": 480, "duration_min": 180, "step_weeks": 2, "first_date": cell["first_date"],
        "end_date": str(date.fromisoformat(cell["first_date"]) + timedelta(weeks=12)),
        "expected_versions": {str(best["id"]): best["version"]}})
    assert r.status_code == 201
    after = _cell(client, 2, 480)
    assert after["cell"]["count"] == before - 1
    assert best["id"] not in [c["id"] for c in after["candidates"]]
    grid = client.get("/api/kalenteri", params=Q).json()
    assert next(c for c in grid["cells"] if c["weekday"] == 2 and c["start"] == 480)["count"] == before - 1
