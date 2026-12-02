"""Demo-CRM:n varaussäännöt: aukot ja vahvistukset, päällekkäisyys, versiot, idempotenssi, samanaikaisuus."""
import asyncio
from datetime import timedelta

import httpx

from app import clock
from app.crm_db import connect
from app.main import app
from tests.conftest import AUTH


def _people(client):
    cs = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
    return {c["name"]: c for c in cs}


def _wed(k: int) -> str:
    """Kalenterin viikon k keskiviikko. Seedissä Sari ja Laura ovat vapaina ke 8–11 parillisilla viikoilla."""
    return (clock.first_monday(clock.today_local()) + timedelta(days=2, weeks=k)).isoformat()


def _payload(main, versions, **kw):
    p = {"customer": {"name": "Sääntö Testinen", "area": "ita-helsinki"}, "cleaner_id": main["id"],
         "weekday": 2, "start_min": 480, "duration_min": 180, "step_weeks": 2, "first_date": _wed(0),
         "horizon_end": _wed(12), "expected_versions": versions}
    p.update(kw)
    return p


def test_gaps_substitute_and_open_tasks_are_stored(client):
    ppl = _people(client)
    sari, laura = ppl["Sari Laaksonen"], ppl["Laura Salminen"]
    v = {str(sari["id"]): sari["version"], str(laura["id"]): laura["version"]}
    gaps = [{"date": _wed(2), "reason_code": "poissa", "reason": "vapaapäivä"},
            {"date": _wed(4), "reason_code": "poissa", "reason": "vapaapäivä"}]
    subs = [{"date": _wed(2), "cleaner_id": laura["id"]}]
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(sari, v, gaps=gaps, substitutions=subs))
    assert r.status_code == 422 and "ilman tekijää" in r.json()["detail"]          # vahvistus puuttuu
    r = client.post("/crm/api/bookings", headers=AUTH,
                    json=_payload(sari, v, gaps=gaps, substitutions=subs, acknowledge_uncovered=True))
    assert r.status_code == 201 and r.json()["open_tasks"] == 1
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert [g["status"] for g in b["gaps"]] == ["tuuraaja", "avoin"]
    assert b["open_tasks"][0]["date"] == _wed(4) and b["acknowledged"]["uncovered_visits"]
    assert set(b["site_card"]["shared_with"]) == {sari["name"], laura["name"]}
    tasks = client.get("/crm/api/open-tasks", headers=AUTH).json()["open_tasks"]
    assert any(t["booking_id"] == b["id"] and t["visit_date"] == _wed(4) for t in tasks)


def test_late_start_fixed_term_needs_both_acknowledgements(client):
    sari = _people(client)["Sari Laaksonen"]
    v = {str(sari["id"]): sari["version"]}
    gaps = [{"date": _wed(0), "reason_code": "ei_aloittanut", "reason": "aloittaa myöhemmin"},
            {"date": _wed(12), "reason_code": "sopimus", "reason": "määräaikainen päättyy"}]
    base = dict(gaps=gaps, acknowledge_uncovered=True)
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(sari, v, acknowledge_start=True, **base))
    assert r.status_code == 422 and "määräaikainen" in r.json()["detail"]
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(sari, v, acknowledge_contract=True, **base))
    assert r.status_code == 422 and "alkaa myöhemmin" in r.json()["detail"]
    r = client.post("/crm/api/bookings", headers=AUTH,
                    json=_payload(sari, v, acknowledge_start=True, acknowledge_contract=True, **base))
    assert r.status_code == 201
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["acknowledged"] == {"late_start": True, "contract_end": True, "uncovered_visits": True}


def test_time_overlap_is_rejected_even_with_fresh_version(client):
    sari = _people(client)["Sari Laaksonen"]
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(sari, {str(sari["id"]): sari["version"]}))
    assert r.status_code == 201
    fresh = _people(client)["Sari Laaksonen"]
    r = client.post("/crm/api/bookings", headers=AUTH, json=_payload(fresh, {str(fresh["id"]): fresh["version"]}))
    assert r.status_code == 409 and r.json()["kind"] == "overlap"
    # Eri aloitus, mutta aikaväli leikkaa: ke 9.30–11.30 ja 10–12 menevät päällekkäin 8–11:n kanssa.
    for start in (9 * 60 + 30, 10 * 60):
        r = client.post("/crm/api/bookings", headers=AUTH,
                        json=_payload(fresh, {str(fresh["id"]): fresh["version"]}, start_min=start, duration_min=120))
        assert r.status_code == 409 and r.json()["kind"] == "overlap", start
    # Aloitus, joka ei ole 15 minuutin välein, hylätään.
    r = client.post("/crm/api/bookings", headers=AUTH,
                    json=_payload(fresh, {str(fresh["id"]): fresh["version"]}, start_min=11 * 60 + 5))
    assert r.status_code == 422


def test_absence_and_employment_changes_bump_version(client):
    sari = _people(client)["Sari Laaksonen"]
    r = client.post("/crm/api/absences", headers=AUTH,
                    json={"cleaner_id": sari["id"], "start": "2030-06-03", "end": "2030-06-07", "kind": "vapaa"})
    assert r.status_code == 201 and r.json()["version"] == sari["version"] + 1
    conn = connect()
    conn.execute("UPDATE cleaners SET end_date = '2031-01-31', employment = 'maaraaikainen' WHERE id = ?",
                 (sari["id"],))
    conn.close()
    assert _people(client)["Sari Laaksonen"]["version"] > sari["version"] + 1


def test_idempotency_key_returns_same_booking(client):
    sari = _people(client)["Sari Laaksonen"]
    p = _payload(sari, {str(sari["id"]): sari["version"]}, idempotency_key="lomake-123456")
    before = len(client.get("/crm/api/bookings", headers=AUTH).json()["bookings"])
    r1 = client.post("/crm/api/bookings", headers=AUTH, json=p)
    r2 = client.post("/crm/api/bookings", headers=AUTH, json=p)    # vanha versio, mutta sama avain
    assert r1.status_code == 201 and r2.status_code == 200 and r2.json()["replayed"]
    assert r1.json()["booking_id"] == r2.json()["booking_id"]
    assert len(client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]) == before + 1


def test_two_simultaneous_posts_only_one_wins(client):
    sari = _people(client)["Sari Laaksonen"]
    v = {str(sari["id"]): sari["version"]}

    async def both():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://crm",
                                     headers=AUTH) as c:
            return await asyncio.gather(
                c.post("/crm/api/bookings", json=_payload(sari, v, idempotency_key="kilpa-aaaaaaaa")),
                c.post("/crm/api/bookings", json=_payload(sari, v, idempotency_key="kilpa-bbbbbbbb")))

    r1, r2 = asyncio.run(both())
    assert sorted([r1.status_code, r2.status_code]) == [201, 409]


def test_openapi_is_not_public(client):
    assert client.get("/crm/openapi.json").status_code == 404
