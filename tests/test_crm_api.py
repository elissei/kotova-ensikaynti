"""Demo-CRM:n rajapinta: token, data ja versiotarkistus."""
from datetime import date, timedelta

from tests.conftest import AUTH


def test_token_required(client):
    assert client.get("/crm/api/cleaners").status_code == 401
    assert client.get("/crm/api/cleaners", headers={"Authorization": "Bearer vaara"}).status_code == 401
    assert client.get("/crm/api/cleaners", headers=AUTH).status_code == 200


def test_demo_data_shape(client):
    cleaners = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
    assert 18 <= len(cleaners) <= 22
    kinds = {c["employment"]["type"] for c in cleaners}
    assert kinds == {"toistaiseksi", "maaraaikainen"}
    assert any(date.fromisoformat(c["employment"]["start"]) > date.today() for c in cleaners)   # uusi rekry
    assert any(c["work_time"]["type"] == "osa-aikainen" for c in cleaners)
    assert any(c["work_time"]["day_end"] == "12:00" for c in cleaners)                          # vain aamut
    assert any(len(c["work_time"]["workdays"]) < 5 for c in cleaners)
    assert {c["travel_mode"] for c in cleaners} == {"auto", "julkinen"}
    assert any(c["pet_allergy"] for c in cleaners) and any("ikkunat" in c["skills"] for c in cleaners)
    absences = client.get("/crm/api/absences", headers=AUTH).json()["absences"]
    assert {a["kind"] for a in absences} >= {"vuosiloma", "talviloma"}
    bookings = client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]
    assert {b["step_weeks"] for b in bookings} == {1, 2, 4}


def _payload(cleaner, versions, **kw):
    first = kw.pop("first_date", "2030-01-02")   # keskiviikko
    p = {"customer": {"name": "Testi Asiakas", "area": "ita-helsinki"},
         "site_card": {"goals": "keittiö", "specifics": "kissa", "dont": "ei kemikaaleja"},
         "cleaner_id": cleaner, "weekday": 2, "start_min": 480, "duration_min": 180, "step_weeks": 2,
         "first_date": first, "end_date": str(date.fromisoformat(first) + timedelta(weeks=12)),
         "substitutions": [], "expected_versions": versions}
    p.update(kw)
    return p


def test_booking_version_check(client):
    c = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"][0]
    v = {str(c["id"]): c["version"]}
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(c["id"], v))
    assert r.status_code == 201
    bid = r.json()["booking_id"]
    assert r.json()["versions"][str(c["id"])] == c["version"] + 1
    # sama vanha versio uudelleen → ristiriita, eikä mitään tallenneta
    before = len(client.get("/crm/api/bookings", headers=AUTH).json()["bookings"])
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(c["id"], v))
    assert r.status_code == 409 and r.json()["conflicts"][0]["current"] == c["version"] + 1
    assert len(client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]) == before
    full = client.get(f"/crm/api/bookings/{bid}", headers=AUTH).json()
    assert full["customer"]["name"] == "Testi Asiakas" and full["site_card"]["dont"] == "ei kemikaaleja"


def test_booking_validation(client):
    c = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"][0]
    v = {str(c["id"]): c["version"]}
    assert client.post("/crm/api/bookings", headers=AUTH, json=_payload(c["id"], {})).status_code == 422
    assert client.post("/crm/api/bookings", headers=AUTH,
                       json=_payload(c["id"], v, first_date="2030-01-03")).status_code == 422   # torstai
    assert client.post("/crm/api/bookings", json=_payload(c["id"], v)).status_code == 401
