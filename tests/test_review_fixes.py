"""Ulkoisten arvioiden löydökset: toistaiseksi jatkuvan varauksen päällekkäisyys ilman ylärajaa,
avoimen käynnin kuormitus, HTML-escape ja termit käyttöliittymässä."""
from datetime import date, timedelta

from app import adapter, clock, search
from app.adapter import CrmConflict, CrmError
from tests.conftest import AUTH, login, page_csrf
from tests.test_search import F, MORNING, WED, booking, cleaner, evaluate


def _wed(k: int) -> str:
    return (clock.first_monday(clock.today_local()) + timedelta(days=2, weeks=k)).isoformat()


def _people(client):
    return {c["name"]: c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]}


def _post(client, who: str, first: str, end: str | None = None, subs: dict | None = None, **kw):
    """Varaus suoraan CRM:ään. subs: {päivä: tuuraajan nimi}."""
    ppl = _people(client)
    c = ppl[who]
    versions = {str(c["id"]): c["version"]}
    substitutions = []
    for d, name in (subs or {}).items():
        versions[str(ppl[name]["id"])] = ppl[name]["version"]
        substitutions.append({"date": d, "cleaner_id": ppl[name]["id"]})
    body = {"customer": {"name": "Arvio Testinen", "area": "ita-helsinki"}, "cleaner_id": c["id"],
            "weekday": 2, "start_min": 480, "duration_min": 180, "step_weeks": 2, "first_date": first,
            "end_date": end, "expected_versions": versions, "substitutions": substitutions}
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


# ------------------------------------------------------------------ 1. toistaiseksi jatkuva varaus

def test_booking_continues_indefinitely_and_later_starting_booking_blocks_it(client):
    sari = _people(client)["Sari Laaksonen"]
    r = _post(client, "Sari Laaksonen", _wed(26))                     # kesäkuussa alkava, toistaiseksi
    assert r.status_code == 201, r.text
    assert client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()["end_date"] is None
    # Tammikuussa alkava toistaiseksi jatkuva varaus törmäisi kesäkuussa: hylätään, ja päivä kerrotaan.
    r = _post(client, "Sari Laaksonen", _wed(0))
    assert r.status_code == 409 and r.json()["kind"] == "overlap"
    assert r.json()["conflicts"][0]["date"] == _wed(26) and _wed(26) in r.json()["detail"]
    # Eri aloitus, mutta ajallisesti päällekkäin (9.30–11.00 vs. 8–11).
    r = _post(client, "Sari Laaksonen", _wed(0), start_min=9 * 60 + 30, duration_min=90)
    assert r.status_code == 409 and r.json()["conflicts"][0]["date"] == _wed(26)
    # Peräkkäinen aika (7–8, päättyy kun toinen alkaa) ja eri pariteetti (B-viikot) mahtuvat.
    assert _post(client, "Sari Laaksonen", _wed(0), start_min=7 * 60, duration_min=60).status_code == 201
    assert _post(client, "Sari Laaksonen", _wed(1)).status_code == 201
    # Integraatio voi antaa päättymispäivän: ennen kesäkuuta päättyvä mahtuu.
    assert _post(client, "Sari Laaksonen", _wed(0), _wed(24)).status_code == 201
    assert _collisions(client, sari["id"]) == []


def test_end_date_is_optional_but_validated(client):
    assert _post(client, "Sari Laaksonen", _wed(4), _wed(2)).status_code == 422          # loppu ennen alkua
    assert _post(client, "Sari Laaksonen", _wed(0), _wed(200)).status_code == 422        # yli kaksi vuotta


def test_first_common_visit_is_exception_but_later_visit_collides(client):
    assert _post(client, "Laura Salminen", _wed(0)).status_code == 201                  # joka 2. vk
    r = _post(client, "Laura Salminen", _wed(0), step_weeks=4, acknowledge_uncovered=True,
              gaps=[{"date": _wed(0), "reason_code": "poissa", "reason": "vapaapäivä"}])
    assert r.status_code == 409 and r.json()["conflicts"][0]["date"] == _wed(4)


def test_substitution_frees_main_cleaner_but_books_substitute(client):
    r = _post(client, "Laura Salminen", _wed(0), subs={_wed(2): "Sari Laaksonen"},
              gaps=[{"date": _wed(2), "reason_code": "poissa", "reason": "vapaapäivä"}])
    assert r.status_code == 201, r.text
    # Laura on vapaa tuurattuna päivänä, Sari on varattu.
    assert _post(client, "Laura Salminen", _wed(2), _wed(2)).status_code == 201
    r = _post(client, "Sari Laaksonen", _wed(2), _wed(2))
    assert r.status_code == 409 and r.json()["conflicts"][0]["date"] == _wed(2)


def test_search_excludes_cleaner_who_would_collide_after_checked_period(client):
    login(client)
    q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}
    names = [c["name"] for c in client.get("/api/ruutu", params={**q, "pv": 2, "alku": 480}).json()["candidates"]]
    assert "Sari Laaksonen" in names
    assert _post(client, "Sari Laaksonen", _wed(30)).status_code == 201          # alkaa 3 kk:n jakson jälkeen
    after = client.get("/api/ruutu", params={**q, "pv": 2, "alku": 480}).json()
    assert "Sari Laaksonen" not in [c["name"] for c in after["candidates"]]
    assert after["cell"]["count"] == len(names) - 1


def test_web_tells_when_overlap_is_after_checked_period(client, monkeypatch):
    login(client)
    tok = page_csrf(client)
    q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}
    cell = client.get("/api/ruutu", params={**q, "pv": 2, "alku": 480}).json()
    best = cell["candidates"][0]

    async def overlap(self, payload, retries=1):
        raise CrmConflict("päällekkäin", [{"cleaner_id": best["id"], "name": best["name"], "date": _wed(40)}],
                          "overlap")

    monkeypatch.setattr(adapter.CrmClient, "create_booking", overlap)
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json={
        "query": q, "weekday": 2, "start": 480, "cleaner_id": best["id"],
        "versions": {str(best["id"]): best["version"]}, "customer": {"name": "Viesti Testinen"}})
    assert r.status_code == 409 and "tarkistetun jakson jälkeen" in r.json()["error"]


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
    r = _post(client, "Laura Salminen", _wed(0), acknowledge_uncovered=True,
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


def test_rhythm_and_period_labels_are_explicit(client):
    login(client)
    page = client.get("/").text
    assert "viikoittain" in page and "joka 2. viikko" in page and "joka 4. viikko" in page
    assert "Tarkistusjakso" in page and "jatkuu toistaiseksi" in page
    assert "krt/kk" not in page and "Sopimusjakso" not in page
