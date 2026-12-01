"""Varauksen peruminen: CRM-rajapinta (soft delete, versio, idempotenssi) ja komponentin web-polku."""
import sqlite3
import tempfile
from pathlib import Path

import httpx

from app import crm_db
from app.crm_db import connect
from app.main import app
from tests.conftest import AUTH, login, page_csrf
from tests.test_errors import FailingTransport

Q12 = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "12"}


def _count(client, wd=2, bl=0):
    cells = client.get("/api/kalenteri", params=Q12).json()["cells"]
    return next(c["count"] for c in cells if c["weekday"] == wd and c["block"] == bl)


def _book(client, name="Peru Testinen", subs=True, **extra):
    """Varaa ke 8–11 parhaalle tekijälle (Sari) komponentin kautta, kuten selain tekee."""
    tok = page_csrf(client)
    cell = client.get("/api/ruutu", params={**Q12, "pv": 2, "lohko": 0}).json()
    best = cell["candidates"][0]
    chosen = best["substitutes"] if subs else []
    versions = {str(best["id"]): best["version"]} | {str(s["cleaner_id"]): s["version"] for s in chosen}
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json={
        "query": Q12, "weekday": 2, "block": 0, "cleaner_id": best["id"], "versions": versions,
        "substitutions": [{"date": s["date"], "cleaner_id": s["cleaner_id"]} for s in chosen],
        "customer": {"name": name}, **extra})
    assert r.status_code == 200, r.text
    return r.json()["booking_id"], best


def _crm_booking(client, bid):
    return client.get(f"/crm/api/bookings/{bid}", headers=AUTH).json()


def _cancel_web(client, tok, bid, version, key="peru-lomake-1", **extra):
    return client.post(f"/api/varaus/{bid}/peru", headers={"X-CSRF-Token": tok},
                       json={"version": version, "idempotency_key": key, **extra})


def test_cancel_frees_slot_and_same_slot_can_be_booked_again(client):
    login(client)
    tok = page_csrf(client)
    before = _count(client)
    bid, best = _book(client)
    assert _count(client) == before - 1
    b = _crm_booking(client, bid)
    assert b["status"] == "voimassa" and b["substitutions"]

    r = _cancel_web(client, tok, bid, b["version"], reason="asiakas muutti")
    assert r.status_code == 200, r.text
    assert "peruttu" in r.json()["message"] and "vapaana" in r.json()["message"]
    # Selain lataa varaussivun uudelleen: tila "Peruttu", viesti näkyy eikä painiketta enää ole.
    page = client.get(f"/varaus/{bid}").text
    assert "badge cancelled" in page and "Varaus #%d peruttu" % bid in page and 'id="cancel-open"' not in page
    assert _count(client) == before                         # ruudun luku palaa

    after = _crm_booking(client, bid)                       # soft delete: varaus ja historia säilyvät
    assert after["status"] == "peruttu" and after["cancelled_at"] and after["cancel_reason"] == "asiakas muutti"
    assert after["substitutions"] == b["substitutions"]
    assert all(g["status"] == "peruttu" for g in after["gaps"]) and after["open_tasks"] == []
    active = client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]
    assert bid not in {x["id"] for x in active}
    every = client.get("/crm/api/bookings", headers=AUTH, params={"status": "kaikki"}).json()["bookings"]
    assert bid in {x["id"] for x in every}

    # Vapautunut aika on varattavissa uudelleen samalle tekijälle (perutut eivät estä päällekkäisyystarkistuksessa).
    bid2, best2 = _book(client, name="Uusi Asiakas")
    assert best2["id"] == best["id"] and bid2 != bid
    assert _count(client) == before - 1

    # Uuden varauksen sivulla on Peru-painike, ja lista näyttää molemmat tiloineen.
    assert 'id="cancel-open"' in client.get(f"/varaus/{bid2}").text
    lst = client.get("/varaukset").text
    assert "Peru Testinen" in lst and "Uusi Asiakas" in lst and "Voimassa 1, yhteensä 2" in lst


def test_cancel_bumps_versions_once_and_is_idempotent(client):
    login(client)
    tok = page_csrf(client)
    bid, best = _book(client)
    b = _crm_booking(client, bid)
    involved = {b["cleaner_id"]} | {s["cleaner_id"] for s in b["substitutions"]}

    def versions():
        cs = client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
        return {c["id"]: c["version"] for c in cs if c["id"] in involved}

    v0 = versions()
    body = {"expected_version": b["version"], "idempotency_key": "crm-peru-0001"}
    r = client.post(f"/crm/api/bookings/{bid}/cancel", headers=AUTH, json=body)
    assert r.status_code == 200 and not r.json()["replayed"] and not r.json()["already_cancelled"]
    v1 = versions()
    assert all(v1[c] == v0[c] + 1 for c in involved)         # tekijöiden versio kasvaa

    r = client.post(f"/crm/api/bookings/{bid}/cancel", headers=AUTH, json=body)   # sama avain uudelleen
    assert r.status_code == 200 and r.json()["replayed"]
    r = client.post(f"/crm/api/bookings/{bid}/cancel", headers=AUTH,
                    json={"expected_version": b["version"], "idempotency_key": "toinen-avain-1"})
    assert r.status_code == 200 and r.json()["already_cancelled"]
    assert versions() == v1                                  # ei toista perumista

    r = _cancel_web(client, tok, bid, b["version"], key="selain-avain-9")
    assert r.status_code == 200 and "oli jo peruttu" in r.json()["message"]


def test_cancel_with_stale_version_gives_409_and_refetch_works(client):
    login(client)
    tok = page_csrf(client)
    bid, _ = _book(client)
    seen = _crm_booking(client, bid)["version"]
    # Toimisto vaihtaa tuuraajan ERP:n omassa käyttöliittymässä → varauksen versio kasvaa (trigger).
    conn = connect()
    conn.execute("UPDATE substitutions SET visit_date = visit_date WHERE booking_id = ?", (bid,))
    conn.close()
    fresh = _crm_booking(client, bid)["version"]
    assert fresh > seen

    r = client.post(f"/crm/api/bookings/{bid}/cancel", headers=AUTH, json={"expected_version": seen})
    assert r.status_code == 409 and r.json()["kind"] == "version"
    r = _cancel_web(client, tok, bid, seen)
    assert r.status_code == 409 and r.json()["conflict"]
    assert _crm_booking(client, bid)["status"] == "voimassa"
    assert "muutettu" in client.get(f"/varaus/{bid}").text   # sivu näyttää syyn uudelleenlatauksen jälkeen

    r = _cancel_web(client, tok, bid, fresh)
    assert r.status_code == 200
    assert _crm_booking(client, bid)["status"] == "peruttu"


def test_cancel_api_requires_token_and_known_booking(client):
    body = {"expected_version": 1}
    assert client.post("/crm/api/bookings/1/cancel", json=body).status_code == 401
    assert client.post("/crm/api/bookings/1/cancel", json=body,
                       headers={"Authorization": "Bearer vaara"}).status_code == 401
    assert client.post("/crm/api/bookings/999999/cancel", json=body, headers=AUTH).status_code == 404
    r = client.post("/crm/api/bookings/1/cancel", headers=AUTH, json={"expected_version": 1, "idempotency_key": "x"})
    assert r.status_code == 422                               # liian lyhyt avain


def test_web_cancel_needs_login_and_csrf(client):
    assert client.post("/api/varaus/1/peru", json={"version": 1}).status_code == 401
    login(client)
    tok = page_csrf(client)
    bid, _ = _book(client)
    v = _crm_booking(client, bid)["version"]
    assert client.post(f"/api/varaus/{bid}/peru", json={"version": v}).status_code == 400
    assert client.post(f"/api/varaus/{bid}/peru", headers={"X-CSRF-Token": "vaara"},
                       json={"version": v}).status_code == 400
    assert _crm_booking(client, bid)["status"] == "voimassa"
    assert client.post(f"/api/varaus/{bid}/peru", headers={"X-CSRF-Token": tok},
                       content=b"ei json").status_code == 400
    assert _cancel_web(client, tok, bid, v, reason="x" * 201).status_code == 422
    assert _cancel_web(client, tok, bid, v).status_code == 200


def test_cancel_when_crm_is_down_gives_503_and_retry_does_not_double_cancel(client):
    login(client)
    tok = page_csrf(client)
    bid, _ = _book(client)
    v = _crm_booking(client, bid)["version"]

    app.state.crm_transport = FailingTransport(error=httpx.ConnectTimeout)
    r = _cancel_web(client, tok, bid, v)
    app.state.crm_transport = None
    assert r.status_code == 503 and r.json()["retry"]
    assert _crm_booking(client, bid)["status"] == "voimassa"

    # Vastaus katoaa: adapteri yrittää samalla avaimella uudelleen ja CRM palauttaa saman tuloksen.
    t = FailingTransport(lose_post_responses=1)
    app.state.crm_transport = t
    r = _cancel_web(client, tok, bid, v, key="katoava-vastaus")
    app.state.crm_transport = None
    assert r.status_code == 200 and t.posts == 2 and r.json()["replayed"]
    assert _crm_booking(client, bid)["status"] == "peruttu"


def test_cancelled_booking_leaves_open_task_queue(client):
    login(client)
    tok = page_csrf(client)
    bid, _ = _book(client, subs=False, acknowledge_uncovered=True)

    def tasks():
        return [t for t in client.get("/crm/api/open-tasks", headers=AUTH).json()["open_tasks"]
                if t["booking_id"] == bid]

    assert tasks()
    assert _cancel_web(client, tok, bid, _crm_booking(client, bid)["version"]).status_code == 200
    assert tasks() == []


def test_old_database_gets_cancel_columns():
    """Aiemmin luotuun kantaan lisätään perumisen sarakkeet, eikä dataa menetetä."""
    path = Path(tempfile.mkdtemp(prefix="ensikaynti-vanha-")) / "vanha.db"
    old = sqlite3.connect(path)
    old.executescript(crm_db.SCHEMA.replace(
        """    status TEXT NOT NULL DEFAULT 'voimassa',     -- voimassa | peruttu (peruttua ei poisteta: historia säilyy)
    cancelled_at TEXT, cancel_reason TEXT,
    cancel_key TEXT,                             -- perumisen idempotenssiavain
    version INTEGER NOT NULL DEFAULT 1);         -- varauksen oma versio (perumisen versiotarkistus)""",
        "    dummy INTEGER);"))
    old.execute("INSERT INTO cleaners (id, name, home_area, travel_mode, employment, start_date, work_time,"
                " weekly_hours, workdays, day_start, day_end) VALUES (1,'A','x','auto','vakituinen','2026-01-01',"
                "'kokoaika',37.5,'0,1,2,3,4',480,960)")
    old.execute("INSERT INTO customers (id, name, area, created_at, source) VALUES (1,'B','x','2026-01-01','seed')")
    old.execute("INSERT INTO bookings (customer_id, cleaner_id, weekday, block, duration_min, step_weeks,"
                " first_date, created_at, source) VALUES (1,1,0,0,180,2,'2026-12-07','2026-12-01','seed')")
    old.commit()
    assert "status" not in {r[1] for r in old.execute("PRAGMA table_info(bookings)")}
    old.close()
    conn = connect(path)
    crm_db.init(conn)
    row = conn.execute("SELECT status, version, cancel_key FROM bookings").fetchone()
    assert (row["status"], row["version"], row["cancel_key"]) == ("voimassa", 1, None)
    conn.close()
