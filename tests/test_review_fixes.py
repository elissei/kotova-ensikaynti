"""Ulkoisen arvion löydökset: päällekkäisyys jakson jälkeen, avoimen käynnin kuormitus ja HTML-escape."""
from datetime import date, timedelta

from app import adapter, clock, search
from app.adapter import CrmError
from tests.conftest import AUTH, login
from tests.test_search import F, MORNING, WED, booking, cleaner, evaluate


def _wed(k: int) -> str:
    return (clock.first_monday(clock.today_local()) + timedelta(days=2, weeks=k)).isoformat()


def _people(client):
    return {c["name"]: c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]}


def _post(client, who: str, first: str, end: str, **kw):
    c = _people(client)[who]
    body = {"customer": {"name": "Arvio Testinen", "area": "ita-helsinki"}, "cleaner_id": c["id"],
            "weekday": 2, "start_min": 480, "duration_min": 180, "step_weeks": 2, "first_date": first,
            "end_date": end, "expected_versions": {str(c["id"]): c["version"]}}
    body.update(kw)
    return client.post("/crm/api/bookings", headers=AUTH, json=body)


def _collisions(client, cleaner_id: int) -> list[str]:
    """Päivät, joina tekijällä on kaksi voimassa olevaa, ajallisesti päällekkäistä käyntiä (2 vuoden ajalta)."""
    bs = [b for b in client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]]
    start = clock.first_monday(clock.today_local())
    seen: dict[date, list[tuple[int, int]]] = {}
    out = []
    for b in bs:
        first = date.fromisoformat(b["first_date"])
        end = date.fromisoformat(b["end_date"]) if b["end_date"] else None
        subs = {s["date"]: s["cleaner_id"] for s in b["substitutions"]}
        gaps = set(b.get("gap_dates", []))
        d = first
        while d < start + timedelta(weeks=104) and (end is None or d <= end):
            iso = d.isoformat()
            who = subs.get(iso) or (None if iso in gaps else b["cleaner_id"])
            if who == cleaner_id and d >= start:
                iv = (b["start_min"], b["start_min"] + b["duration_min"])
                if any(iv[0] < e and s < iv[1] for s, e in seen.get(d, [])):
                    out.append(iso)
                seen.setdefault(d, []).append(iv)
            d += timedelta(weeks=b["step_weeks"])
    return out


# ------------------------------------------------------------------ 1. päällekkäisyys tarkistusjakson jälkeen

def test_booking_cannot_overlap_a_later_starting_booking_after_its_check_period(client):
    sari = _people(client)["Sari Laaksonen"]
    # Kesäkuussa (26 vk päästä) alkava varaus samaan aikaan.
    r = _post(client, "Sari Laaksonen", _wed(26), _wed(50))
    assert r.status_code == 201, r.text
    # Tammikuussa alkava varaus, jonka jakso päättyy maaliskuussa: hyväksytään, mutta se ei saa jatkua kesäkuuhun.
    r = _post(client, "Sari Laaksonen", _wed(0), _wed(10))
    assert r.status_code == 201, r.text
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["end_date"] == _wed(10)
    assert _collisions(client, sari["id"]) == []
    # Jos jakso ulottuisi kesäkuun varauksen päälle, CRM hylkää sen.
    r = _post(client, "Sari Laaksonen", _wed(0), _wed(30))
    assert r.status_code == 409 and r.json()["kind"] == "overlap"


def test_booking_needs_valid_end_date(client):
    r = _post(client, "Sari Laaksonen", _wed(4), _wed(2))
    assert r.status_code == 422                               # loppu ennen alkua
    c = _people(client)["Sari Laaksonen"]
    r = client.post("/crm/api/bookings", headers=AUTH, json={
        "customer": {"name": "X", "area": "ita-helsinki"}, "cleaner_id": c["id"], "weekday": 2, "start_min": 480,
        "duration_min": 180, "step_weeks": 2, "first_date": _wed(0), "expected_versions": {str(c["id"]): c["version"]}})
    assert r.status_code == 422                               # päättymispäivä puuttuu


# ------------------------------------------------------------------ 2. avoin käynti ei kuormita vakiotekijää

def test_uncovered_visit_does_not_reserve_main_cleaner_in_search():
    gap = date(2027, 1, 20)                                   # toinen A-viikon käynti
    b = booking(1, gap_dates=(gap,))
    load = search.build_load([b], F, 13)
    assert not load.is_busy(1, gap, MORNING, 180) and load.is_busy(1, date(2027, 1, 6), MORNING, 180)
    assert load.hours[1][date(2027, 1, 18)] == 0              # aukkoviikolle ei kirjata tunteja
    ev = evaluate(cleaner(1), bookings=[b])
    assert [w.date for w in ev.weeks if w.ok] == [gap]


def test_uncovered_visit_does_not_block_main_cleaner_in_crm(client):
    laura = _people(client)["Laura Salminen"]
    r = _post(client, "Laura Salminen", _wed(0), _wed(10), acknowledge_uncovered=True,
              gaps=[{"date": _wed(2), "reason_code": "poissa", "reason": "vapaapäivä"}])
    assert r.status_code == 201, r.text
    listed = next(b for b in client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]
                  if b["id"] == r.json()["booking_id"])
    assert listed["gap_dates"] == [_wed(2)]
    # Yksittäinen käynti avoimeksi jääneelle päivälle samalle tekijälle mahtuu.
    r = _post(client, "Laura Salminen", _wed(2), _wed(2))
    assert r.status_code == 201, r.text
    assert _collisions(client, laura["id"]) == []
    # Adapteri vie aukkopäivät hakulogiikalle, joka ei kirjaa niitä vakiotekijän työksi.
    assert adapter.to_booking(listed).gap_dates == (date.fromisoformat(_wed(2)),)


# ------------------------------------------------------------------ 3. virheteksti escapetaan

def test_crm_error_text_is_escaped_in_html(client, monkeypatch):
    login(client)

    async def boom(self, *a, **kw):
        raise CrmError(404, "<script>alert(1)</script>")

    monkeypatch.setattr(adapter.CrmClient, "get_booking", boom)
    monkeypatch.setattr(adapter.CrmClient, "list_bookings", boom)
    for url in ("/varaus/1", "/varaukset"):
        r = client.get(url)
        assert r.status_code == 404 and "<script>" not in r.text and "&lt;script&gt;" in r.text


def test_weekly_rhythm_labels_are_explicit(client):
    login(client)
    page = client.get("/").text
    assert "joka 4. viikko" in page and "joka 2. viikko" in page and "Sopimusjakso" in page
    assert "krt/kk" not in page
