"""Hyväksymistarkistukset (ChatGPT:n kolmas arviokierros, A1–A5).

Skenaario: Sari Laaksosen ja Aleksi Mattilan uudet toistuvat varaukset ke 8–11 A-viikoilla.
Aleksi aloittaa vasta myöhemmin, joten hänen käyntinsä ovat aukkoja. Sarille kirjataan poissaolo.
Laura Salminen on seedissä vapaana ke 8–11 A-viikoilla, joten hän on ainoa luonteva tuuraaja
molemmille samaan aikaan.
"""
import re
from datetime import date, timedelta

from app import clock, search
from app.crm_db import connect
from app.recurrence import Series, first_collision
from tests.conftest import AUTH, login, page_csrf
from tests.test_search import F, MORNING, booking, cleaner, query

GAP = re.compile(r'data-gap="(\d+):([0-9-]+)" data-kind="(\w+)"(.*?)</li>', re.S)
BTN = re.compile(r'data-booking="(\d+)" data-version="(\d+)"\s+data-date="([^"]+)"'
                 r'(?: data-cleaner="(\d+)" data-cleaner-version="(\d+)")?')


def _wed(k: int) -> str:
    return (clock.first_monday(clock.today_local()) + timedelta(days=2, weeks=k)).isoformat()


def _people(client):
    return {c["name"]: c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]}


def _book(client, who, customer="Hyväksyntä Testinen", **kw):
    c = _people(client)[who]
    body = {"customer": {"name": customer, "area": "ita-helsinki"},
            "cleaner_id": c["id"], "weekday": 2, "start_min": 480, "duration_min": 180, "step_weeks": 2,
            "first_date": _wed(0), "expected_versions": {str(c["id"]): c["version"]}}
    body.update(kw)
    r = client.post("/crm/api/bookings", headers=AUTH, json=body)
    assert r.status_code == 201, r.text
    return r.json()["booking_id"]


def _absence(client, who, day, kind="vapaa"):
    r = client.post("/crm/api/absences", headers=AUTH,
                    json={"cleaner_id": _people(client)[who]["id"], "start": day, "end": day, "kind": kind})
    assert r.status_code == 201, r.text
    return r.json()["absence_id"]


def _gaps(client):
    """(varaus, päivä) → (laji, rivin html) Aukot-näkymästä."""
    page = client.get("/aukot").text
    return {(int(b), d): (k, html) for b, d, k, html in GAP.findall(page)}


def _button(client, bid, day):
    page = client.get("/aukot").text
    for b, v, d, c, cv in BTN.findall(page):
        if int(b) == bid and d == day:
            return {"booking_id": bid, "booking_version": int(v), "date": d,
                    "cleaner_id": int(c) if c else None, "cleaner_version": int(cv) if cv else None}
    return None


def _confirm(client, tok, row, key):
    return client.post("/api/aukot/vahvista", headers={"X-CSRF-Token": tok}, json={**row, "idempotency_key": key})


def _scenario(client):
    login(client)
    sari_b = _book(client, "Sari Laaksonen")
    aleksi_b = _book(client, "Aleksi Mattila", "Toinen Testinen")
    _absence(client, "Sari Laaksonen", _wed(2))
    return sari_b, aleksi_b


# ------------------------------------------------------------------ A1 tuurausten yhteisvaikutus

def test_a1_same_substitute_is_not_suggested_for_two_simultaneous_visits(client):
    sari_b, aleksi_b = _scenario(client)
    laura = _people(client)["Laura Salminen"]["id"]
    a, b = _button(client, sari_b, _wed(2)), _button(client, aleksi_b, _wed(2))
    suggested = [x["cleaner_id"] for x in (a, b) if x and x["cleaner_id"]]
    assert laura in suggested
    assert len(suggested) == len(set(suggested))                  # sama tuuraaja ei kahteen paikkaan samaan aikaan


def test_a1_second_confirmation_of_same_substitute_gets_409(client):
    sari_b, aleksi_b = _scenario(client)
    tok = page_csrf(client)
    laura = _people(client)["Laura Salminen"]
    first = {"booking_id": sari_b, "date": _wed(2), "cleaner_id": laura["id"], "cleaner_version": laura["version"],
             "booking_version": client.get(f"/crm/api/bookings/{sari_b}", headers=AUTH).json()["version"]}
    second = {"booking_id": aleksi_b, "date": _wed(2), "cleaner_id": laura["id"],
              "cleaner_version": laura["version"],
              "booking_version": client.get(f"/crm/api/bookings/{aleksi_b}", headers=AUTH).json()["version"]}
    assert _confirm(client, tok, first, "a1-eka-0001").status_code == 200
    r = _confirm(client, tok, second, "a1-toka-0001")                # vanhentunut ehdotus
    assert r.status_code == 409 and r.json()["conflict"]
    after = _button(client, aleksi_b, _wed(2))                        # ehdotukset päivittyvät
    assert after is None or after["cleaner_id"] != laura["id"]


def test_a1_substitute_weekly_hours_are_respected():
    main = cleaner(1, "Vakio", start=date(2027, 2, 1))              # ei vielä aloittanut → aukkoja
    busy_sub = cleaner(2, "Tuntitäysi", weekly_hours=3)
    hours = [booking(2, wd=0, step=1, first=F, id=7)]               # 3 h maanantaisin joka viikko
    b = booking(1, step=1, id=1)
    gaps = search.upcoming_gaps([main, busy_sub], [], hours + [b], F, 2)
    assert gaps and all(g.suggestion is None for g in gaps)          # 3 + 3 h ylittäisi toiveen


# ------------------------------------------------------------------ A2 tallennuksen ehdot CRM:ssä

def _crm_sub(client, bid, who, day=None, key=None):
    c = _people(client)[who]
    b = client.get(f"/crm/api/bookings/{bid}", headers=AUTH).json()
    return client.post(f"/crm/api/bookings/{bid}/substitutions", headers=AUTH, json={
        "date": day or _wed(2), "cleaner_id": c["id"], "reason_code": "poissa", "expected_version": b["version"],
        "expected_cleaner_version": c["version"], "idempotency_key": key})


def _sql(sql, *args):
    conn = connect()
    conn.execute(sql, args)
    conn.close()


def test_a2_crm_checks_substitute_conditions_itself(client):
    sari_b, _ = _scenario(client)
    laura = _people(client)["Laura Salminen"]["id"]
    cust = client.get(f"/crm/api/bookings/{sari_b}", headers=AUTH).json()["customer_id"]
    r = _crm_sub(client, sari_b, "Aleksi Mattila")
    assert r.status_code == 422 and "työsuhde" in r.json()["detail"]
    _sql("UPDATE customers SET windows = 1 WHERE id = ?", cust)
    r = _crm_sub(client, sari_b, "Laura Salminen")
    assert r.status_code == 422 and "ikkunanpesu" in r.json()["detail"]
    _sql("UPDATE customers SET windows = 0, pets = 1 WHERE id = ?", cust)
    _sql("UPDATE cleaners SET pet_allergy = 1 WHERE id = ?", laura)
    r = _crm_sub(client, sari_b, "Laura Salminen")
    assert r.status_code == 422 and "allergia" in r.json()["detail"]
    _sql("UPDATE customers SET pets = 0 WHERE id = ?", cust)
    _sql("UPDATE cleaners SET pet_allergy = 0, workdays = '0,1,3' WHERE id = ?", laura)
    r = _crm_sub(client, sari_b, "Laura Salminen")
    assert r.status_code == 422 and "työpäivä" in r.json()["detail"]
    _sql("UPDATE cleaners SET workdays = '0,1,2,3', day_end = 600 WHERE id = ?", laura)
    r = _crm_sub(client, sari_b, "Laura Salminen")
    assert r.status_code == 422 and "työaika" in r.json()["detail"]
    _sql("UPDATE cleaners SET day_end = 1020, weekly_hours = 1 WHERE id = ?", laura)
    r = _crm_sub(client, sari_b, "Laura Salminen")
    assert r.status_code == 422 and "tuntitoive" in r.json()["detail"]
    _sql("UPDATE cleaners SET weekly_hours = 25 WHERE id = ?", laura)
    _absence(client, "Laura Salminen", _wed(2))
    r = _crm_sub(client, sari_b, "Laura Salminen")
    assert r.status_code == 422 and "poissa" in r.json()["detail"]


def test_a2_valid_substitute_is_accepted(client):
    sari_b, _ = _scenario(client)
    assert _crm_sub(client, sari_b, "Laura Salminen", key="a2-hyva-0001").status_code == 200


# ------------------------------------------------------------------ A3 muuttuneet tilanteet

def test_a3_new_absence_creates_gap_and_removing_it_clears_it(client):
    sari_b, _ = _scenario(client)
    assert (sari_b, _wed(4)) not in _gaps(client)
    aid = _absence(client, "Sari Laaksonen", _wed(4))
    assert (sari_b, _wed(4)) in _gaps(client)
    assert client.delete(f"/crm/api/absences/{aid}", headers=AUTH).status_code == 200
    assert (sari_b, _wed(4)) not in _gaps(client)


def test_a3_substitutes_new_absence_reopens_the_gap(client):
    sari_b, _ = _scenario(client)
    tok = page_csrf(client)
    row = _button(client, sari_b, _wed(2))
    assert row and row["cleaner_id"] == _people(client)["Laura Salminen"]["id"]
    assert _confirm(client, tok, row, "a3-tuuraus-01").status_code == 200
    assert (sari_b, _wed(2)) not in _gaps(client)
    _absence(client, "Laura Salminen", _wed(2))                         # tuuraaja sairastuu
    gaps = _gaps(client)
    assert (sari_b, _wed(2)) in gaps and "Laura Salminen" in gaps[(sari_b, _wed(2))][1]
    # Ratkaisematta jäävä: kirjataan avoimeksi. Tuuraus poistuu, ja käynti näkyy avoimena tehtävänä.
    row = _button(client, sari_b, _wed(2))
    r = _confirm(client, tok, {**row, "cleaner_id": None, "cleaner_version": None}, "a3-avoin-001")
    assert r.status_code == 200, r.text
    b = client.get(f"/crm/api/bookings/{sari_b}", headers=AUTH).json()
    assert not any(s["date"] == _wed(2) for s in b["substitutions"])
    assert any(t["date"] == _wed(2) for t in b["open_tasks"])


# ------------------------------------------------------------------ A4 avoimet tehtävät

def test_a4_open_task_is_not_duplicated_and_substitute_closes_it(client):
    sari_b, _ = _scenario(client)
    tok = page_csrf(client)
    row = _button(client, sari_b, _wed(2))
    open_row = {**row, "cleaner_id": None, "cleaner_version": None}
    assert _confirm(client, tok, open_row, "a4-avoin-0001").status_code == 200
    b = client.get(f"/crm/api/bookings/{sari_b}", headers=AUTH).json()
    assert _confirm(client, tok, {**open_row, "booking_version": b["version"]}, "a4-avoin-0002").status_code == 200

    def tasks():
        return [t for t in client.get("/crm/api/open-tasks", headers=AUTH).json()["open_tasks"]
                if t["booking_id"] == sari_b and t["visit_date"] == _wed(2)]

    assert len(tasks()) == 1
    laura = _people(client)["Laura Salminen"]
    b = client.get(f"/crm/api/bookings/{sari_b}", headers=AUTH).json()
    r = _confirm(client, tok, {"booking_id": sari_b, "date": _wed(2), "booking_version": b["version"],
                               "cleaner_id": laura["id"], "cleaner_version": laura["version"]}, "a4-tuuraus-1")
    assert r.status_code == 200, r.text
    assert tasks() == []


# ------------------------------------------------------------------ A5 rajaton törmäystarkistus

W = date(2027, 1, 6)


def wk(n):
    return W + timedelta(weeks=n)


def test_a5_late_series_starts_after_all_exceptions():
    early = Series(W, 2, None, 1, gaps=frozenset({wk(2)}), subs=((wk(4), 9),))
    late = Series(wk(40), 4, None, 1)
    assert first_collision(early, late) == wk(40)
    assert first_collision(late, early) == wk(40)


def test_a5_exceptions_in_both_series_and_first_common_visit_freed():
    a = Series(wk(10), 2, None, 1, gaps=frozenset({wk(10)}))                 # a:n ensimmäinen yhteinen vapaa
    b = Series(wk(10), 4, None, 1, subs=((wk(14), 7),))                       # b:n seuraava tuurattu
    assert first_collision(a, b) == wk(18)
    c = Series(wk(10), 2, None, 1, subs=((wk(10), 7),))
    d = Series(wk(10), 2, None, 7)                                            # tuuraaja on d:n vakiotekijä
    assert first_collision(c, d) == wk(10)


def test_a5_later_conflict_found_by_search_for_late_series():
    sari = cleaner(1, "Sari")
    late = booking(1, step=4, first=F + timedelta(days=2, weeks=40), id=5)    # alkaa vasta vuoden päästä
    load = search.build_load([late], F, 13)
    ev = search.evaluate_candidate(sari, query(), 2, MORNING, load, {})
    assert ev.later_conflict == F + timedelta(days=2, weeks=40) and not ev.full


# ------------------------------------------------------------------ B1–B2 sopimuksen loppu

def test_b1_ending_contract_says_new_main_cleaner_needed(client):
    login(client)
    page = client.get("/aukot").text
    i = page.index("vakiotekijä Heidi Karjalainen")                 # Heidin määräaikainen päättyy 6. viikolla
    card = page[i:page.find("</article>", i)]
    assert "Uusi vakiotekijä tarvitaan alkaen" in card
    assert "määräaikainen sopimus päättyy" in card and "confirm" in card   # väliaikainen kirjaus on yhä mahdollinen


def test_b2_contract_ending_after_checked_period_is_warned_immediately(client):
    login(client)
    q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}
    found = None
    for c in client.get("/api/kalenteri", params=q).json()["cells"]:
        if c["status"] == "red":
            continue
        d = client.get("/api/ruutu", params={**q, "pv": c["weekday"], "alku": c["start"]}).json()
        found = next((k for k in d["candidates"] if k["contract_after_warning"]), None)
        if found:
            break
    assert found is not None and "tarkistusjakson jälkeen" in found["contract_after_warning"]
    assert found["contract_warning"] is None                    # sopimus kattaa koko tarkistetun jakson
