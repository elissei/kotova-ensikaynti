"""Hakulogiikan yksikkötestit käsin rakennetulla datalla (ei tietokantaa eikä HTTP:tä)."""
from datetime import date, timedelta

from app import search
from app.domain import Absence, Booking, Cleaner, Query, Substitution

F = date(2027, 1, 4)   # maanantai
WED, MORNING, NOON = 2, 8 * 60, 11 * 60    # ke, aloitus 8.00 ja 11.00


def cleaner(id=1, name="Testi Tekijä", home="ita-helsinki", mode="auto", **kw) -> Cleaner:
    base = dict(skills=frozenset(), pet_allergy=False, employment="toistaiseksi", start=date(2020, 1, 1), end=None,
                weekly_hours=32.0, workdays=(0, 1, 2, 3, 4), day_start=480, day_end=1020, version=1)
    base.update(kw)
    return Cleaner(id=id, name=name, home_area=home, travel_mode=mode, **base)


def query(**kw) -> Query:
    base = dict(area="ita-helsinki", rhythm=2, phase=0, duration_min=180, horizon_months=3, first_monday=F)
    base.update(kw)
    return Query(**base)


def booking(cid, wd=WED, bl=MORNING, step=2, first=F + timedelta(days=WED), dur=180, id=1, subs=(), gap_dates=()):
    return Booking(id=id, cleaner_id=cid, weekday=wd, start_min=bl, duration_min=dur, step_weeks=step, first_date=first,
                   substitutions=tuple(subs), gap_dates=tuple(gap_dates))


def evaluate(c, q=None, bookings=(), absences=(), wd=WED, bl=MORNING):
    q = q or query()
    load = search.build_load(list(bookings), q.first_monday, 52)
    return search.evaluate_candidate(c, q, wd, bl, load, search.absences_by_cleaner(list(absences)))


# ------------------------------------------------------------------ rytmi ja pariteetti

def test_visit_dates_rhythm_and_phase():
    a = search.visit_dates(query(), WED)
    assert len(a) == 7 and a[0] == date(2027, 1, 6) and all((y - x).days == 14 for x, y in zip(a, a[1:]))
    b = search.visit_dates(query(phase=1), WED)
    assert b[0] == date(2027, 1, 13) and not set(a) & set(b)
    monthly = search.visit_dates(query(rhythm=1, phase=3), WED)
    assert [d.isoformat() for d in monthly] == ["2027-01-27", "2027-02-24", "2027-03-24"]
    assert len(search.visit_dates(query(rhythm=4), WED)) == 13
    assert len(search.visit_dates(query(horizon_months=12), WED)) == 26


def test_parity_b_week_booking_does_not_block_a_weeks():
    c = cleaner()
    b_weeks = booking(1, first=F + timedelta(days=7 + WED))         # B-viikot
    assert evaluate(c, bookings=[b_weeks]).full
    ev = evaluate(c, query(phase=1), bookings=[b_weeks])
    assert ev.covered == 0 and {w.reason for w in ev.weeks} == {"varattu"}


def test_monthly_booking_blocks_every_other_a_visit():
    c = cleaner()
    monthly = booking(1, step=4)                                      # vk 0, 4, 8, 12
    ev = evaluate(c, bookings=[monthly])
    assert [w.ok for w in ev.weeks] == [False, True, False, True, False, True, False]


# ------------------------------------------------------------------ kovat ehdot

def test_static_conditions():
    q = query(windows=True, pets=True)
    assert search.static_check(cleaner(home="espoon-keskus", mode="julkinen"), q, WED, MORNING)[0] == "matka"
    assert search.static_check(cleaner(), q, WED, MORNING)[0] == "taito"
    assert search.static_check(cleaner(skills=frozenset({"ikkunat"}), pet_allergy=True), q, WED, MORNING)[0] == "allergia"
    assert search.static_check(cleaner(workdays=(0, 1, 3, 4)), query(), WED, MORNING)[0] == "paiva"
    mornings = cleaner(day_end=720)
    assert search.static_check(mornings, query(), WED, MORNING)[0] is None
    assert search.static_check(mornings, query(), WED, NOON)[0] == "aika"
    assert search.static_check(cleaner(home="espoon-keskus", mode="auto"), query(area="nuuksio"), WED, MORNING)[0] is None


def test_employment_and_absence_per_week():
    late = cleaner(start=date(2027, 2, 1))
    ev = evaluate(late)
    assert [w.reason for w in ev.weeks[:3]] == ["ei_aloittanut", "ei_aloittanut", None]
    ends = cleaner(employment="maaraaikainen", end=date(2027, 2, 28))
    ev = evaluate(ends)
    assert ev.covered == 4 and ev.weeks[-1].reason == "sopimus" and "28.2.2027" in ev.weeks[-1].detail
    holiday = Absence(1, date(2027, 2, 15), date(2027, 2, 19), "talviloma")
    ev = evaluate(cleaner(), absences=[holiday])
    assert ev.covered == 6 and [w.detail for w in ev.weeks if not w.ok] == ["talviloma"]


def test_hours_wish_is_not_exceeded():
    c = cleaner(weekly_hours=10)
    other = [booking(1, wd=0, step=1, first=F, id=1), booking(1, wd=1, step=1, first=F + timedelta(1),
                                                                     id=2), booking(1, wd=4, step=2, first=F + timedelta(4), id=3)]
    ev = evaluate(c, bookings=other)   # A-viikoilla 9 h, B-viikoilla 6 h
    assert ev.covered == 0 and ev.weeks[0].reason == "tunnit"
    ev = evaluate(c, query(phase=1), bookings=other)
    assert ev.full


def test_substitution_moves_occupancy_to_substitute():
    main, sub = cleaner(1), cleaner(2, "Toinen")
    b = booking(1, subs=[Substitution(date(2027, 1, 20), 2)])
    load = search.build_load([b], F, 13)
    assert load.is_busy(2, date(2027, 1, 20), MORNING, 180) and not load.is_busy(1, date(2027, 1, 20), MORNING, 180)
    assert evaluate(main, bookings=[b]).weeks[1].reason is None
    assert evaluate(sub, bookings=[b]).weeks[1].reason == "varattu"


# ------------------------------------------------------------------ kattavuus ja värit

def test_cell_colors_and_counts():
    q = query()
    full_a, full_b = cleaner(1, "Aino"), cleaner(2, "Eero")
    cell = search.evaluate_cell([full_a, full_b], q, WED, MORNING, search.build_load([], F, 13), {})
    assert cell.status == "green" and cell.count == 2

    holiday = Absence(1, date(2027, 2, 15), date(2027, 2, 19), "vuosiloma")
    cell = search.evaluate_cell([full_a], q, WED, MORNING, search.build_load([], F, 13),
                                search.absences_by_cleaner([holiday]))
    assert cell.status == "yellow" and cell.count == 1 and (cell.best_covered, cell.total) == (6, 7)

    short = cleaner(3, "Helmi", employment="maaraaikainen", end=date(2027, 1, 31))   # 2/7 < 60 %
    cell = search.evaluate_cell([short], q, WED, MORNING, search.build_load([], F, 13), {})
    assert cell.status == "red" and cell.reason == "määräaikaiset päättyvät"
    assert "päättyy 31.1.2027" in cell.reason_lines[0]


def test_red_reasons_and_nearest_green():
    far = cleaner(home="espoon-keskus", mode="julkinen")
    cell = search.evaluate_cell([far], query(), WED, MORNING, search.build_load([], F, 13), {})
    assert cell.status == "red" and cell.reason == "alueella ei tekijöitä"

    c = cleaner()
    busy = booking(1, step=1)
    cells = search.evaluate_grid([c], [], [busy], query())
    red = next(x for x in cells if x.weekday == WED and x.start == MORNING)
    assert red.status == "red" and red.reason == "kaikki varattu"
    # ke 9 ja 10 menevät päällekkäin varauksen kanssa. Viereinen päivä samaan aikaan (etäisyys 2)
    # voittaa saman päivän 11.00:n (3 riviä).
    assert [x.status for x in cells if x.weekday == WED][:4] == ["red", "red", "red", "green"]
    assert red.nearest == (1, MORNING)                      # ti 8.00


# ------------------------------------------------------------------ pisteytys

def test_scoring_prefers_close_permanent_and_hour_deficit():
    near = evaluate(cleaner(1, home="ita-helsinki"))
    far = evaluate(cleaner(2, home="tikkurila"))
    fixed = evaluate(cleaner(3, employment="maaraaikainen", end=date(2028, 1, 1)))
    assert near.score > far.score and near.score > fixed.score
    assert "sopimus voimassa toistaiseksi" in near.notes and any(n.startswith("+0 km") for n in near.notes)
    full_week = [booking(4, wd=d, bl=b, step=1, first=F + timedelta(d), id=10 * d + i)
                 for d in (0, 1) for i, b in enumerate((480, 660, 840))]      # 18 h/vko
    busy = evaluate(cleaner(4, weekly_hours=20), bookings=full_week)
    free = evaluate(cleaner(5, weekly_hours=20))
    assert free.score > busy.score and "tuntivajetta 20 h/vko" in free.notes


def test_cell_lists_best_first():
    cells = search.evaluate_cell([cleaner(1, "Kaukana", home="tikkurila"), cleaner(2, "Lähellä")], query(), WED, MORNING,
                                 search.build_load([], F, 13), {})
    assert [e.cleaner.name for e in cells.candidates] == ["Lähellä", "Kaukana"]


# ------------------------------------------------------------------ tuuraaja

def test_substitute_prefers_one_person_and_skips_contract_weeks():
    q = query(horizon_months=6)
    main = cleaner(1, "Vakio", employment="maaraaikainen", end=date(2027, 6, 1))
    holiday = Absence(1, date(2027, 2, 1), date(2027, 3, 5), "vuosiloma")          # 3 A-käyntiä
    one_week = cleaner(2, "Yksi viikko", home="vuosaari")
    all_weeks = cleaner(3, "Kaikki viikot", home="tikkurila")
    blocker = booking(2, first=date(2027, 2, 17), step=1, id=9)                    # Yksi viikko varattu 17.2. alkaen
    bookings = [blocker]
    load = search.build_load(bookings, F, 26)
    by_c = search.absences_by_cleaner([holiday])
    ev = search.evaluate_candidate(main, q, WED, MORNING, load, by_c)
    plan = search.suggest_substitutes(ev, [main, one_week, all_weeks], q, WED, MORNING, load, by_c)
    assert {c.name for _, c in plan.assignments} == {"Kaikki viikot"}
    assert [d for d, _ in plan.assignments] == [date(2027, 2, 3), date(2027, 2, 17), date(2027, 3, 3)]
    assert plan.uncovered == []
    assert ev.contract_gap is not None and ev.contract_gap.reason == "sopimus"


# ------------------------------------------------------------------ ajallinen painotus

def test_early_gaps_weigh_more_than_late_gaps():
    early = evaluate(cleaner(1, "Aukko alussa"), absences=[Absence(1, date(2027, 1, 20), date(2027, 1, 20), "vapaa")])
    late = evaluate(cleaner(2, "Aukko lopussa"), absences=[Absence(2, date(2027, 3, 17), date(2027, 3, 17), "vapaa")])
    assert early.covered == late.covered == 6
    assert late.score > early.score
    assert search.visit_weight(date(2027, 1, 6), F) > search.visit_weight(date(2027, 3, 31), F) >= 1.0


def test_missing_first_visit_drops_otherwise_better_candidate():
    from app import config
    near = evaluate(cleaner(1, "Lähellä", home="ita-helsinki"),
                    absences=[Absence(1, date(2027, 1, 6), date(2027, 1, 6), "vapaa")])      # ensikäynti
    further = evaluate(cleaner(2, "Kauempana", home="vuosaari"),
                       absences=[Absence(2, date(2027, 1, 20), date(2027, 1, 20), "vapaa")])  # 2. käynti
    assert near.covered == further.covered
    assert near.score - config.SCORE["first_visit_missing"] > further.score   # ilman rangaistusta parempi
    assert further.score > near.score
    assert "ensikäynnin hoitaa tuuraaja" in near.notes and "ensikäynnin hoitaa tuuraaja" not in further.notes


# ------------------------------------------------------------------ punaisen ruudun syykombinaatiot

def _red(cleaners, q, bookings=()):
    load = search.build_load(list(bookings), F, 13)
    return search.evaluate_cell(cleaners, q, WED, MORNING, load, {})


def test_red_reason_windows_and_pets_combination():
    q = query(windows=True, pets=True)
    washer_allergic = cleaner(1, skills=frozenset({"ikkunat"}), pet_allergy=True)
    no_skill_ok = cleaner(2)
    cell = _red([washer_allergic, no_skill_ok], q)
    assert cell.status == "red" and cell.reason == "ei ikkunanpesijää ilman eläinallergiaa"
    assert _red([no_skill_ok], q).reason == "ei ikkunanpesijää"
    assert _red([washer_allergic], q).reason == "eläinallergiat"
    assert _red([washer_allergic], query(pets=True)).reason == "eläinallergiat"
    assert _red([no_skill_ok], query(windows=True)).reason == "ei ikkunanpesijää"


def test_red_reason_new_recruit_is_not_contract_end():
    recruit = cleaner(1, start=date(2027, 3, 1))           # 2/7 käyntiä ennen 3 kk:n jakson loppua
    cell = _red([recruit], query())
    assert cell.reason == "uusi tekijä ei vielä aloittanut" and "aloittaa 1.3.2027" in cell.reason_lines[0]
    ending = cleaner(2, employment="maaraaikainen", end=date(2027, 1, 31))
    assert _red([ending], query()).reason == "määräaikaiset päättyvät"


# ------------------------------------------------------------------ aloitusajat tunnin välein

def test_start_rows_depend_on_duration():
    from app import config
    assert config.start_rows(120) == [h * 60 for h in range(8, 16)]      # 8.00–15.00
    assert config.start_rows(180) == [h * 60 for h in range(8, 15)]      # 8.00–14.00
    assert config.start_rows(150)[-1] == 14 * 60                          # 14.00–16.30 mahtuu, 15.00 ei
    assert config.time_range(14 * 60, 150) == "14–16.30"


def test_overlapping_intervals_block_but_touching_does_not():
    c = cleaner()
    morning = booking(1, step=1)                                          # ke 8–11 joka viikko
    assert [evaluate(c, bookings=[morning], bl=h * 60).full for h in (8, 9, 10, 11)] == [False, False, False, True]
    assert evaluate(c, bookings=[morning], bl=9 * 60).weeks[0].reason == "varattu"
    assert evaluate(c, bookings=[booking(1, step=1, dur=120)], bl=10 * 60).full      # 8–10, sitten 10–13
    late = booking(1, step=1, bl=9 * 60, dur=150)                         # 9–11.30
    assert not evaluate(c, query(duration_min=120), bookings=[late], bl=11 * 60).full
