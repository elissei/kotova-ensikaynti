"""Jatkuvuustarkistus omana JSON-reittinä (/api/jatkuvuus), liitettäväksi tilaussovellukseen tai ERP:hen."""
from datetime import timedelta

from app import clock
from tests.conftest import login

Q12 = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "12"}


def _continuity(client, **kw):
    first = (clock.first_monday(clock.today_local()) + timedelta(days=2)).isoformat()   # ensimmäinen ke
    params = {"alue": "ita-helsinki", "paiva": first, "aloitus": "8:00", "kesto": 180, "vali": 2, "jakso": 12}
    params.update(kw)
    return client.get("/api/jatkuvuus", params=params)


def test_continuity_matches_calendar_cell(client):
    login(client)
    r = _continuity(client)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["booking_continues"] == "toistaiseksi" and len(j["visits"]) == 26
    cell = client.get("/api/ruutu", params={**Q12, "pv": 2, "alku": 480}).json()
    assert j["visits"][0] == cell["first_date"]
    by_name = {c["name"]: c for c in j["cleaners"]}
    for cand in cell["candidates"]:                       # sama logiikka: kattavuus, puuttuvat viikot, tuuraajat
        mine = by_name[cand["name"]]
        assert (mine["covered"], mine["total"]) == (cand["covered"], cand["total"])
        assert [w for w in mine["weeks"] if not w["ok"]] == [w for w in cand["weeks"] if not w["ok"]]
        assert mine["substitutes"] == cand["substitutes"]
    sari = by_name["Sari Laaksonen"]
    assert (sari["covered"], sari["total"]) == (24, 26) and sari["substitutes"]
    assert {w["reason"] for w in sari["weeks"] if not w["ok"]} == {"kesäloma"}
    assert j["excluded"] and all(e["reason"] for e in j["excluded"])


def test_continuity_accepts_any_quarter_hour_start(client):
    login(client)
    r = _continuity(client, aloitus="9.30", kesto=120, vali=4, jakso=3)
    assert r.status_code == 200 and r.json()["query"]["aloitus"] == "9.30" and len(r.json()["visits"]) == 4


def test_continuity_rejects_bad_input(client):
    assert _continuity(client).status_code == 401                 # vaatii kirjautumisen
    login(client)
    saturday = (clock.first_monday(clock.today_local()) + timedelta(days=5)).isoformat()
    past = (clock.today_local() - timedelta(days=7)).isoformat()
    assert _continuity(client, paiva=saturday).status_code == 422
    assert _continuity(client, paiva=past).status_code == 422
    assert _continuity(client, vali=3).status_code == 422
    assert _continuity(client, aloitus="8:05").status_code == 422
    assert _continuity(client, alue="kuu").status_code == 422
    assert _continuity(client, paiva="huomenna").status_code == 422
