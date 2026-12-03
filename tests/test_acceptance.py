"""Hyväksymistarkistukset (ChatGPT:n kolmas arviokierros), jotka koskevat varausvirtaa.

Tulevat aukot -näkymän tarkistukset (A1–A4, B1) poistettiin näkymän mukana 3.12.2026. Jäljellä ovat
rajattoman törmäystarkistuksen (A5) ja sopimuksen päättymisvaroituksen (B2) testit.
"""
from datetime import date, timedelta

from app import search
from app.recurrence import Series, first_collision
from tests.conftest import login
from tests.test_search import F, MORNING, booking, cleaner, query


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


# ------------------------------------------------------------------ B2 sopimuksen loppu tarkistusjakson jälkeen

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
