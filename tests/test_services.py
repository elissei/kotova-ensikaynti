"""Palvelun tyyppi ja tekijän työympäristö: haku, CRM:n säännöt ja tallennus varaukseen."""
from collections import Counter
from datetime import date

from app import search
from tests.conftest import AUTH, login, page_csrf
from tests.test_search import MORNING, WED, F, cleaner, query

Q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}
OFFICE = {**Q, "palvelu": "toimistosiivous"}


# ------------------------------------------------------------------ haku

def test_office_cleaning_uses_only_cleaners_with_business_premises():
    home_only = cleaner(1, "Koti", environments=frozenset({"koti"}))
    both = cleaner(2, "Molemmat", environments=frozenset({"koti", "liike"}))
    load = search.build_load([], F, 13)
    cell = search.evaluate_cell([home_only, both], query(service="toimistosiivous"), WED, MORNING, load, {})
    assert [e.cleaner.name for e in cell.candidates] == ["Molemmat"]
    cell = search.evaluate_cell([home_only, both], query(), WED, MORNING, load, {})
    assert {e.cleaner.name for e in cell.candidates} == {"Koti", "Molemmat"}


def test_red_reason_tells_when_no_suitable_cleaners_or_suitable_ones_are_busy():
    home_only = cleaner(1, "Koti", environments=frozenset({"koti"}))
    cell = search.evaluate_cell([home_only], query(service="toimistosiivous"), WED, MORNING,
                                search.build_load([], F, 13), {})
    assert cell.status == "red" and cell.reason == "ei soveltuvia tekijöitä"
    assert "liike- ja toimitilat" in cell.reason_lines[0]

    from tests.test_search import booking
    office = cleaner(2, "Toimisto", environments=frozenset({"liike"}))
    busy = search.build_load([booking(2, step=1)], F, 13)
    cell = search.evaluate_cell([home_only, office], query(service="toimistosiivous"), WED, MORNING, busy, {})
    assert cell.status == "red" and cell.reason == "soveltuvat tekijät varattu"
    assert cell.reason_lines[0].startswith("Sopimukseen kuuluu liike- ja toimitilat: 1 alueen tekijää")
    assert any(line.startswith("Toimisto:") for line in cell.reason_lines)
    assert not any(line.startswith("Koti:") for line in cell.reason_lines)   # vain soveltuvat listataan


# ------------------------------------------------------------------ esimerkkidata ja CRM

def test_seed_has_all_work_environments(client):
    cs = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
    kinds = Counter(tuple(sorted(c["work_environments"])) for c in cs)
    assert kinds[("koti",)] and kinds[("liike",)] and kinds[("koti", "liike")] and len(cs) == 20
    trail = {c["name"]: c["work_environments"] for c in cs}
    assert all("koti" in trail[n] for n in ("Sari Laaksonen", "Laura Salminen", "Aleksi Mattila"))
    bs = client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]
    assert {"kotisiivous", "toimistosiivous", "sosiaalipalvelu"} <= {b["service"] for b in bs}


def _crm_payload(client, **kw):
    cs = {c["name"]: c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]}
    who = cs[kw.pop("who", "Jari Mäkinen")]
    p = {"customer": {"name": "Palvelu Testinen", "area": "ita-helsinki"}, "cleaner_id": who["id"],
         "weekday": 2, "start_min": 480, "duration_min": 120, "step_weeks": 2, "first_date": "2031-01-01", "end_date": "2031-03-26",
         "expected_versions": {str(who["id"]): who["version"]}}
    p.update(kw)
    return p


def test_crm_rejects_one_off_service_missing_area_and_wrong_environment(client):
    r = client.post("/crm/api/bookings", headers=AUTH, json=_crm_payload(client, service="muuttosiivous"))
    assert r.status_code == 422 and "kertaluonteinen" in r.json()["detail"]
    r = client.post("/crm/api/bookings", headers=AUTH, json=_crm_payload(client, service="tuntematon"))
    assert r.status_code == 422
    r = client.post("/crm/api/bookings", headers=AUTH, json=_crm_payload(client, service="toimistosiivous"))
    assert r.status_code == 422 and "neliöt" in r.json()["detail"]
    r = client.post("/crm/api/bookings", headers=AUTH, json=_crm_payload(
        client, who="Sari Laaksonen", service="toimistosiivous", site_card={"area_m2": 150}))
    assert r.status_code == 422 and "Sari Laaksonen" in r.json()["detail"]   # sopimukseen ei kuulu liiketilat


# ------------------------------------------------------------------ komponentti

def test_one_off_service_is_not_offered_and_falls_back(client):
    login(client)
    page = client.get("/").text
    assert 'value="muuttosiivous"' not in page and 'value="kertasiivous"' not in page   # ei demossa
    assert 'value="toimistosiivous"' in page and 'value="kotisiivous" data-env="koti" selected' in page
    g = client.get("/api/kalenteri", params={**Q, "palvelu": "muuttosiivous"}).json()
    assert g["service"]["code"] == "kotisiivous" and g["title"].startswith("Kotisiivous")


def test_office_grid_excludes_home_only_cleaners(client):
    login(client)
    cs = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
    home_only = {c["name"] for c in cs if c["work_environments"] == ["koti"]}
    g = client.get("/api/kalenteri", params=OFFICE).json()
    assert g["service"]["env"] == "liike" and g["title"].startswith("Toimistosiivous")
    green = next(c for c in g["cells"] if c["status"] == "green")
    cell = client.get("/api/ruutu", params={**OFFICE, "pv": green["weekday"], "alku": green["start"]}).json()
    names = {k["name"] for k in cell["candidates"]} | {s["name"] for k in cell["candidates"] for s in k["substitutes"]}
    assert names and not names & home_only


def _book_office(client, tok, **card):
    g = client.get("/api/kalenteri", params=OFFICE).json()
    green = next(c for c in g["cells"] if c["status"] == "green")
    cell = client.get("/api/ruutu", params={**OFFICE, "pv": green["weekday"], "alku": green["start"]}).json()
    best = cell["candidates"][0]
    return client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json={
        "query": OFFICE, "weekday": green["weekday"], "start": green["start"], "cleaner_id": best["id"],
        "versions": {str(best["id"]): best["version"]}, "customer": {"name": "Mallitoimisto Oy"},
        "site_card": {"goals": "neuvotteluhuoneet", **card}})


def test_office_booking_stores_service_area_and_message(client):
    login(client)
    tok = page_csrf(client)
    r = _book_office(client, tok)
    assert r.status_code == 422 and "neliöt" in r.json()["error"]
    r = _book_office(client, tok, area_m2="abc")
    assert r.status_code == 400
    r = _book_office(client, tok, area_m2=240, message="Hälytys pois koodilla 0000, avain vartijalta.")
    assert r.status_code == 200, r.text
    assert "toimistosiivous" in r.json()["message"]
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["service"] == "toimistosiivous" and b["service_label"] == "Toimistosiivous (yritykset)"
    assert b["site_card"]["area_m2"] == 240 and b["site_card"]["message"].startswith("Hälytys")
    page = client.get(r.json()["url"]).text
    assert "Toimistosiivous (yritykset)" in page and "240 m²" in page and "Hälytys pois" in page
    lst = client.get("/varaukset").text
    assert "Mallitoimisto Oy" in lst and "toimistosiivous" in lst


def test_home_booking_ignores_business_fields(client):
    login(client)
    tok = page_csrf(client)
    cell = client.get("/api/ruutu", params={**Q, "pv": 2, "alku": 480}).json()
    best = cell["candidates"][0]
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json={
        "query": {**Q, "lemmikit": "1"}, "weekday": 2, "start": 480, "cleaner_id": best["id"],
        "versions": {str(best["id"]): best["version"]}, "customer": {"name": "Koti Testinen"},
        "site_card": {"area_m2": 99, "message": "ei kuulu tänne"}})
    assert r.status_code == 200, r.text
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["service"] == "kotisiivous" and b["site_card"]["area_m2"] is None and b["site_card"]["message"] == ""
    assert date.fromisoformat(b["first_date"]).weekday() == 2
