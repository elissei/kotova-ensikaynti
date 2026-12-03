"""Käynnin kestot 1–4 h: aloitusrivit, päällekkäisyys, tuntikatto ja CRM:n raja (60 ja 240 min)."""
from datetime import date, timedelta

from app import clock, config
from tests.conftest import AUTH, login
from tests.test_search import MORNING, booking, cleaner, evaluate, query

Q = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "janne": "3"}


def test_durations_and_finnish_hours():
    assert config.DURATIONS == [60, 90, 120, 150, 180, 240] and config.DEFAULT_DURATION == 180
    assert [config.fmt_hours(d) for d in (60, 90, 240)] == ["1 h", "1,5 h", "4 h"]


def test_start_rows_for_one_and_four_hours():
    assert config.start_rows(60) == [h * 60 for h in range(8, 17)]      # 8.00–16.00, viimeinen päättyy 17
    assert config.start_rows(240) == [h * 60 for h in range(8, 14)]     # 8.00–13.00
    assert config.time_range(13 * 60, 240) == "13–17"


def test_overlap_with_one_and_four_hour_visits():
    c = cleaner()
    four = booking(1, step=1, dur=240)                                  # ke 8–12 joka viikko
    assert [evaluate(c, query(duration_min=60), bookings=[four], bl=h * 60).full
            for h in (8, 11, 12)] == [False, False, True]               # 11–12 leikkaa, 12–13 ei
    one = booking(1, step=1, dur=60, bl=12 * 60)                        # ke 12–13
    assert not evaluate(c, query(duration_min=240), bookings=[one], bl=9 * 60).full     # 9–13 leikkaa
    assert evaluate(c, query(duration_min=240), bookings=[one], bl=MORNING).full        # 8–12 päättyy kun toinen alkaa


def test_weekly_hour_cap_with_one_and_four_hour_visits():
    assert evaluate(cleaner(weekly_hours=4), query(duration_min=240)).full
    ev = evaluate(cleaner(weekly_hours=3.5), query(duration_min=240))
    assert ev.covered == 0 and ev.weeks[0].reason == "tunnit"
    assert evaluate(cleaner(weekly_hours=1), query(duration_min=60)).full
    busy = [booking(1, wd=0, step=1, dur=60, first=date(2027, 1, 4), id=2)]   # ma 1 h joka viikko
    assert evaluate(cleaner(weekly_hours=1), query(duration_min=60), bookings=busy).weeks[0].reason == "tunnit"


def test_grid_and_crm_accept_one_and_four_hours(client):
    login(client)
    assert len(client.get("/api/kalenteri", params={**Q, "kesto": "60"}).json()["cells"]) == 45
    g = client.get("/api/kalenteri", params={**Q, "kesto": "240"}).json()
    assert len(g["cells"]) == 30 and "4 h" in g["title"]
    assert "1,5 h" in client.get("/").text
    sari = next(c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]
                if c["name"] == "Sari Laaksonen")
    first = (clock.first_monday(clock.today_local()) + timedelta(days=2)).isoformat()

    def post(dur):
        return client.post("/crm/api/bookings", headers=AUTH, json={
            "customer": {"name": "Kesto Testinen", "area": "ita-helsinki"}, "cleaner_id": sari["id"], "weekday": 2,
            "start_min": 420, "duration_min": dur, "step_weeks": 2, "first_date": first,   # 7–11 vapaa
            "expected_versions": {str(sari["id"]): sari["version"]}})

    assert post(270).status_code == 422                                  # yli 4 h ei hyväksytä
    assert post(240).status_code == 201
