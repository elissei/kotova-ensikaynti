"""Hakulogiikka: puhtaita funktioita, joilla ei ole tietokanta- eikä HTTP-riippuvuuksia.

Kulku:
1. `visit_dates` laskee rytmin ja aloitusviikon perusteella tarkistusjakson käyntipäivät.
2. `evaluate_candidate` tarkistaa yhden tekijän kovat ehdot jokaiselta käyntiviikolta
   ja laskee kattavuuden ja pisteet.
3. `evaluate_cell` kokoaa ruudun värin, luvun ja punaisen ruudun syyn.
4. `evaluate_grid` tekee saman koko viikkokalenterille ja etsii punaisille lähimmän vihreän.
5. `suggest_substitutes` ehdottaa tuuraajaa viikoille, joilla vakiotekijä ei pääse.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import config
from .domain import Absence, Booking, Cleaner, Query
from .recurrence import Series, first_collision

# Syykoodit ja niiden tekstit
REASON_TEXT = {
    "matka": "liian pitkä matka kotoa",
    "ymparisto": "työympäristö ei kuulu sopimukseen",
    "taito": "ei ikkunanpesua",
    "allergia": "eläinallergia",
    "paiva": "ei työpäivä",
    "aika": "työaika ei sovi",
    "ei_aloittanut": "työsuhde ei vielä alkanut",
    "sopimus": "määräaikainen sopimus päättynyt",
    "poissa": "poissa",
    "varattu": "aika varattu",
    "tunnit": "tuntitoive täynnä",
}
ABSENCE_TEXT = {"vuosiloma": "kesäloma", "talviloma": "talviloma", "vapaa": "vapaapäivä", "loma": "loma"}
CONTRACT_REASONS = ("sopimus", "ei_aloittanut")


def fi_date(d: date) -> str:
    return f"{d.day}.{d.month}.{d.year}"


def fi_short(d: date) -> str:
    return f"{d.day}.{d.month}."


# ------------------------------------------------------------------ matkat

def km_between(a: str, b: str) -> float:
    _, _, lat1, lon1 = config.AREAS[a]
    _, _, lat2, lon2 = config.AREAS[b]
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def travel_minutes(a: str, b: str, mode: str) -> int:
    """Linnuntie × tieverkkokerroin × kulkutavan nopeus, pyöristettynä ylös 5 minuuttiin."""
    m = config.TRAVEL[mode]
    minutes = m["overhead_min"] + km_between(a, b) * config.ROAD_FACTOR * m["min_per_km"]
    return int(math.ceil(minutes / 5.0) * 5)


# ------------------------------------------------------------------ rytmi

def step_weeks(rhythm: int) -> int:
    return config.RHYTHMS[rhythm]


def visit_dates(q: Query, weekday: int) -> list[date]:
    """Aikajänteen käyntipäivät. Kahden viikon rytmissä vaihe 0/1 = A/B-viikot,
    kerran kuussa joka neljäs viikko (vaihe 0..3)."""
    step = step_weeks(q.rhythm)
    n = config.HORIZONS[q.horizon_months]
    return [q.first_monday + timedelta(weeks=i, days=weekday) for i in range(n) if i % step == q.phase % step]


# ------------------------------------------------------------------ kuormitus

@dataclass
class Load:
    """Tekijöiden varatut aikavälit (min) päivittäin ja tunnit viikoittain tarkasteltavalla jaksolla."""
    busy: dict[int, dict[date, list[tuple[int, int]]]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(list)))
    hours: dict[int, dict[date, float]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(float)))
    # Voimassa olevat varaukset sarjoina myöhempiä törmäyksiä varten, avaimena (viikonpäivä, tekijä):
    # tekijä on sarjan vakiotekijä tai jonkin käynnin tuuraaja. Arvo: (alku, loppu, sarja).
    series: dict[tuple[int, int], list[tuple[int, int, Series]]] = field(default_factory=lambda: defaultdict(list))

    def is_busy(self, cleaner_id: int, d: date, start: int, duration_min: int) -> bool:
        return any(config.overlaps(start, start + duration_min, s, e)
                   for s, e in self.busy.get(cleaner_id, {}).get(d, ()))


def as_series(b: Booking) -> Series:
    return Series(b.first_date, b.step_weeks, b.end_date, b.cleaner_id, frozenset(b.gap_dates),
                  tuple((s.date, s.cleaner_id) for s in b.substitutions))


def build_load(bookings: list[Booking], first_monday: date, weeks: int) -> Load:
    load = Load()
    for b in bookings:
        ser = as_series(b)
        for who in {b.cleaner_id} | {x.cleaner_id for x in b.substitutions}:
            load.series[(b.weekday, who)].append((b.start_min, b.start_min + b.duration_min, ser))
        for i in range(weeks):
            d = first_monday + timedelta(weeks=i, days=b.weekday)
            if b.occurs_on(d):
                who = b.assignee_on(d)
                if who is None:          # avoin tehtävä: ei kuormita vakiotekijää
                    continue
                load.busy[who][d].append((b.start_min, b.start_min + b.duration_min))
                load.hours[who][first_monday + timedelta(weeks=i)] += b.duration_min / 60
    return load


def absences_by_cleaner(absences: list[Absence]) -> dict[int, list[Absence]]:
    out: dict[int, list[Absence]] = defaultdict(list)
    for a in absences:
        out[a.cleaner_id].append(a)
    return out


# ------------------------------------------------------------------ kovat ehdot

def static_check(c: Cleaner, q: Query, weekday: int, start: int) -> tuple[str | None, float, int]:
    """Ehdot, jotka eivät riipu viikosta. Palauttaa (syy tai None, km, matka-minuutit)."""
    km = km_between(c.home_area, q.area)
    minutes = travel_minutes(c.home_area, q.area, c.travel_mode)
    if minutes > config.MAX_TRAVEL_MIN:
        return "matka", km, minutes
    if q.environment not in c.environments:
        return "ymparisto", km, minutes
    if q.windows and "ikkunat" not in c.skills:
        return "taito", km, minutes
    if q.pets and c.pet_allergy:
        return "allergia", km, minutes
    if weekday not in c.workdays:
        return "paiva", km, minutes
    if c.day_start > start or c.day_end < start + q.duration_min:
        return "aika", km, minutes
    return None, km, minutes


def week_check(c: Cleaner, d: date, start: int, duration_min: int, load: Load,
               absences: list[Absence]) -> tuple[str | None, str]:
    """Yhden käyntiviikon ehdot. Palauttaa (syykoodi tai None, tarkenne)."""
    if d < c.start:
        return "ei_aloittanut", f"aloittaa {fi_date(c.start)}"
    if c.end is not None and d > c.end:
        return "sopimus", f"määräaikainen päättyy {fi_date(c.end)}"
    for a in absences:
        if a.covers(d):
            return "poissa", ABSENCE_TEXT.get(a.kind, a.kind)
    if load.is_busy(c.id, d, start, duration_min):
        return "varattu", "toinen asiakas samaan aikaan"
    monday = d - timedelta(days=d.weekday())
    booked = load.hours.get(c.id, {}).get(monday, 0.0)
    if booked + duration_min / 60 > c.weekly_hours + 1e-9:
        return "tunnit", f"viikolla jo {booked:g} h / toive {c.weekly_hours:g} h"
    return None, ""


# ------------------------------------------------------------------ tekijän arvio

@dataclass
class WeekStatus:
    date: date
    ok: bool
    reason: str | None = None
    detail: str = ""


@dataclass
class CandidateEval:
    cleaner: Cleaner
    static_reason: str | None
    km: float
    travel_min: int
    weeks: list[WeekStatus] = field(default_factory=list)
    score: float = 0.0
    deficit_h: float = 0.0
    notes: list[str] = field(default_factory=list)
    # Varaus jatkuu toistaiseksi: ensimmäinen päivä tarkistetun jakson jälkeen, jona tekijällä on jo
    # toinen asiakas samaan aikaan. Silloin tekijää ei voi luvata vakiotekijäksi.
    later_conflict: date | None = None

    @property
    def total(self) -> int:
        return len(self.weeks)

    @property
    def covered(self) -> int:
        return sum(1 for w in self.weeks if w.ok)

    @property
    def coverage(self) -> float:
        return self.covered / self.total if self.total else 0.0

    @property
    def first_visit_missing(self) -> bool:
        return bool(self.weeks) and not self.weeks[0].ok

    @property
    def full(self) -> bool:
        return (self.static_reason is None and self.later_conflict is None and self.total > 0
                and self.covered == self.total)

    @property
    def partial(self) -> bool:
        return (self.static_reason is None and self.later_conflict is None and not self.full
                and self.coverage >= config.MIN_PARTIAL_COVERAGE)

    @property
    def contract_gap(self) -> WeekStatus | None:
        """Ensimmäinen viikko, jolta työsuhde ei kata (päättyy tai ei ole alkanut)."""
        return next((w for w in self.weeks if w.reason in CONTRACT_REASONS), None)

    @property
    def dominant_reason(self) -> str | None:
        c = Counter(w.reason for w in self.weeks if not w.ok)
        return c.most_common(1)[0][0] if c else None


def _avg_booked(c: Cleaner, q: Query, load: Load) -> float:
    n = config.HORIZONS[q.horizon_months]
    weeks = [q.first_monday + timedelta(weeks=i) for i in range(n)]
    weeks = [m for m in weeks if c.employed_on(m + timedelta(days=4))] or weeks
    h = load.hours.get(c.id, {})
    return sum(h.get(m, 0.0) for m in weeks) / len(weeks)


def visit_weight(d: date, first_monday: date) -> float:
    """Käynnin paino kattavuudessa: jakson alku painaa enemmän (config.COVERAGE_TIME_WEIGHT)."""
    w = config.COVERAGE_TIME_WEIGHT
    weeks_in = (d - first_monday).days // 7
    return 1.0 + (w["early_weight"] - 1.0) * 0.5 ** (weeks_in / w["half_life_weeks"])


def weighted_coverage(weeks: list[WeekStatus], first_monday: date) -> float:
    total = sum(visit_weight(w.date, first_monday) for w in weeks)
    return sum(visit_weight(w.date, first_monday) for w in weeks if w.ok) / total if total else 0.0


def later_conflict(c: Cleaner, q: Query, weekday: int, start: int, weeks: list[WeekStatus],
                   load: Load) -> date | None:
    """Törmääkö toistaiseksi jatkuva varaus tekijän muihin varauksiin tarkistetun jakson jälkeen.
    Jakson puuttuvat viikot ovat aukkoja (tuuraaja tai avoin), sen jälkeen tekijä on vakiotekijä."""
    if not weeks:
        return None
    cand = Series(weeks[0].date, step_weeks(q.rhythm), None, c.id,
                  frozenset(w.date for w in weeks if not w.ok))
    hits = [d for s0, e0, ser in load.series.get((weekday, c.id), ())
            if config.overlaps(start, start + q.duration_min, s0, e0)
            and (d := first_collision(cand, ser)) is not None and d > weeks[-1].date]
    return min(hits) if hits else None


def evaluate_candidate(c: Cleaner, q: Query, weekday: int, start: int, load: Load,
                       absences: dict[int, list[Absence]]) -> CandidateEval:
    reason, km, minutes = static_check(c, q, weekday, start)
    ev = CandidateEval(cleaner=c, static_reason=reason, km=km, travel_min=minutes)
    if reason is not None:
        return ev
    own = absences.get(c.id, [])
    for d in visit_dates(q, weekday):
        r, detail = week_check(c, d, start, q.duration_min, load, own)
        ev.weeks.append(WeekStatus(d, r is None, r, detail))
    ev.later_conflict = later_conflict(c, q, weekday, start, ev.weeks, load)

    s = config.SCORE
    dur_h = q.duration_min / 60
    ev.deficit_h = c.weekly_hours - _avg_booked(c, q, load)
    fill = min(max(ev.deficit_h, 0.0), dur_h)
    ev.score = (s["per_km"] * km + s["per_deficit_hour"] * fill
                + s["coverage"] * weighted_coverage(ev.weeks, q.first_monday)
                + (s["permanent"] if c.employment == "toistaiseksi" else 0.0)
                + (s["first_visit_missing"] if ev.first_visit_missing else 0.0))

    if ev.first_visit_missing:
        ev.notes.append("ensikäynnin hoitaa tuuraaja")
    mode = config.TRAVEL[c.travel_mode]["label"]
    ev.notes.append(f"+{km:.0f} km kotoa ({mode}, n. {minutes} min)")
    if ev.deficit_h >= 0.5:
        ev.notes.append(f"tuntivajetta {ev.deficit_h:.0f} h/vko")
    else:
        ev.notes.append("tuntitoive lähes täynnä")
    if c.employment == "toistaiseksi":
        ev.notes.append("sopimus voimassa toistaiseksi")
    elif c.end is not None:
        ev.notes.append(f"määräaikainen, päättyy {fi_date(c.end)}")
    if c.start > q.first_monday:
        ev.notes.append(f"aloittaa {fi_date(c.start)}")
    return ev


# ------------------------------------------------------------------ ruutu

@dataclass
class CellResult:
    weekday: int
    start: int                       # aloitus minuutteina keskiyöstä
    status: str                      # "green" | "yellow" | "red"
    count: int
    candidates: list[CandidateEval]  # vihreät ja keltaiset, paras ensin
    best_covered: int = 0
    total: int = 0
    reason: str = ""                 # punaisen ruudun lyhyt syy
    reason_lines: list[str] = field(default_factory=list)
    nearest: tuple[int, int] | None = None


def _red_reason(evals: list[CandidateEval], q: Query) -> tuple[str, list[str]]:
    in_range = [e for e in evals if e.static_reason != "matka"]
    if not in_range:
        return "alueella ei tekijöitä", ["Kenenkään kotoa ei ole alle "
                                         f"{config.MAX_TRAVEL_MIN} min matkaa tälle alueelle."]
    env = config.ENVIRONMENTS[q.environment]
    suitable = [e for e in in_range if e.static_reason != "ymparisto"]
    if not suitable:
        return "ei soveltuvia tekijöitä", [f"Alueen tekijöiden sopimukseen ei kuulu {env}."]
    skill_ok = [e for e in suitable if e.static_reason not in ("taito", "allergia")]
    if not skill_ok:
        # Tarkistetaan ehdot erikseen: static_check kertoo vain ensimmäisen esteen.
        has_skill = [e for e in suitable if "ikkunat" in e.cleaner.skills]
        no_allergy = [e for e in suitable if not e.cleaner.pet_allergy]
        if q.windows and q.pets and has_skill and no_allergy:
            return "ei ikkunanpesijää ilman eläinallergiaa", [
                "Alueen ikkunanpesijöillä on eläinallergia, ja allergiattomilta puuttuu ikkunanpesu."]
        if q.windows and not has_skill:
            return "ei ikkunanpesijää", ["Alueen tekijöillä ei ole ikkunanpesua osaamisena."]
        return "eläinallergiat", ["Kaikilla alueen tekijöillä on eläinallergia."]
    eligible = [e for e in skill_ok if e.static_reason is None]
    if not eligible:
        return "ei työaikaa", ["Alueen tekijät eivät tee töitä tähän aikaan "
                               "(työpäivät tai pelkät aamupäivät)."]
    groups = Counter()
    # Kun palvelu rajaa tekijöitä työympäristön mukaan, kerrotaan, että juuri soveltuvat ovat varattuja.
    filtered = len(suitable) < len(in_range)
    lines = ([f"Sopimukseen kuuluu {env}: {len(suitable)} alueen tekijää, kaikki estyneitä."] if filtered else [])
    for e in sorted(eligible, key=lambda e: -e.covered):
        would_fit = e.total > 0 and (e.covered == e.total or e.coverage >= config.MIN_PARTIAL_COVERAGE)
        if e.later_conflict is not None and would_fit:
            groups["varattu"] += 1
            lines.append(f"{e.cleaner.name}: {e.covered}/{e.total} käyntiä, mutta toinen asiakas samaan aikaan "
                         f"{fi_date(e.later_conflict)} alkaen (varaus jatkuisi toistaiseksi)")
            continue
        r = e.dominant_reason or "varattu"
        groups[{"sopimus": "sopimus", "ei_aloittanut": "aloitus", "tunnit": "varattu"}.get(r, r)] += 1
        first = next((w for w in e.weeks if w.reason == r), None)
        text = REASON_TEXT[r] if r != "poissa" else "poissaoloja"
        if first is not None and first.detail and r in CONTRACT_REASONS:
            text = first.detail
        lines.append(f"{e.cleaner.name}: {e.covered}/{e.total} käyntiä – {text}")
    top = groups.most_common(1)[0][0]
    busy = "soveltuvat tekijät varattu" if filtered else "kaikki varattu"
    short = {"varattu": busy, "sopimus": "määräaikaiset päättyvät",
             "aloitus": "uusi tekijä ei vielä aloittanut", "poissa": "poissaoloja"}.get(top, busy)
    return short, lines


def evaluate_cell(cleaners: list[Cleaner], q: Query, weekday: int, start: int, load: Load,
                  absences: dict[int, list[Absence]]) -> CellResult:
    evals = [evaluate_candidate(c, q, weekday, start, load, absences) for c in cleaners]
    full = [e for e in evals if e.full]
    partial = [e for e in evals if e.partial]
    total = len(visit_dates(q, weekday))
    if full:
        cands = sorted(full, key=lambda e: -e.score) + sorted(partial, key=lambda e: -e.score)
        return CellResult(weekday, start, "green", len(full), cands, total, total)
    if partial:
        cands = sorted(partial, key=lambda e: (-e.score))
        return CellResult(weekday, start, "yellow", len(partial), cands,
                          max(e.covered for e in partial), total)
    short, lines = _red_reason(evals, q)
    return CellResult(weekday, start, "red", 0, [], max((e.covered for e in evals), default=0), total,
                      reason=short, reason_lines=lines)


def evaluate_grid(cleaners: list[Cleaner], absences: list[Absence], bookings: list[Booking],
                  q: Query) -> list[CellResult]:
    load = build_load(bookings, q.first_monday, config.HORIZONS[q.horizon_months])
    by_c = absences_by_cleaner(absences)
    rows = config.start_rows(q.duration_min)
    cells = [evaluate_cell(cleaners, q, wd, st, load, by_c)
             for st in rows for wd in range(len(config.WEEKDAYS))]
    set_nearest(cells, rows)
    return cells


def set_nearest(cells: list[CellResult], rows: list[int]) -> None:
    """Punaiselle ruudulle lähin vihreä. Etäisyys riveinä: päivän vaihto painaa kaksi riviä."""
    row = {s: i for i, s in enumerate(rows)}
    greens = [c for c in cells if c.status == "green"]
    for c in cells:
        if c.status == "red" and greens:
            n = min(greens, key=lambda g: (2 * abs(g.weekday - c.weekday) + abs(row[g.start] - row[c.start]),
                                           g.weekday, g.start))
            c.nearest = (n.weekday, n.start)


# ------------------------------------------------------------------ tuuraajat

@dataclass
class SubstitutePlan:
    assignments: list[tuple[date, Cleaner]]
    uncovered: list[date]


def suggest_substitutes(target: CandidateEval, cleaners: list[Cleaner], q: Query, weekday: int, start: int,
                        load: Load, absences: dict[int, list[Absence]],
                        include_contract: bool = False) -> SubstitutePlan:
    """Ehdottaa tuuraajat viikoille, joilla vakiotekijä on poissa tai varattu.

    Samat kovat ehdot kuin vakiotekijälle. Sama tuuraaja mahdollisimman monelle viikolle,
    jotta asiakkaan luona ei käy joka kerta uusi ihminen. Määräaikaisen sopimuksen
    päättymisen jälkeisiä viikkoja ei tuurata: niistä päätetään erikseen.
    """
    missing = [w.date for w in target.weeks if not w.ok and (include_contract or w.reason != "sopimus")]
    pool = []
    for c in cleaners:
        if c.id == target.cleaner.id:
            continue
        reason, km, _ = static_check(c, q, weekday, start)
        if reason is not None:
            continue
        own = absences.get(c.id, [])
        ok = {d for d in missing if week_check(c, d, start, q.duration_min, load, own)[0] is None}
        if ok:
            pool.append((c, km, ok))
    remaining = set(missing)
    assignments: list[tuple[date, Cleaner]] = []
    s = config.SUB_SCORE
    while remaining and pool:
        c, km, ok = max(pool, key=lambda p: (s["per_week_covered"] * len(p[2] & remaining) + s["per_km"] * p[1],
                                             -p[0].id))
        take = ok & remaining
        if not take:
            break
        assignments += [(d, c) for d in take]
        remaining -= take
        pool = [p for p in pool if p[0].id != c.id]
    assignments.sort(key=lambda a: a[0])
    return SubstitutePlan(assignments, sorted(remaining))


# ------------------------------------------------------------------ aukkojen ennakointi nykyisille asiakkaille

@dataclass
class VisitGap:
    """Tuleva käynti, jolla voimassa olevan varauksen vakiotekijä puuttuu."""
    booking: Booking
    date: date
    reason_code: str            # poissa | sopimus | ei_aloittanut | avoin (kirjattu avoin) | tuuraaja (tuuraaja ei pääse)
    reason: str
    suggestion: Cleaner | None = None


def main_absence(c: Cleaner, d: date, absences: list[Absence]) -> tuple[str, str] | None:
    """Miksi vakiotekijä puuttuu käynniltä: työsuhde tai poissaolo. Omaa varausta ei tarkisteta (se on tämä)."""
    if d < c.start:
        return "ei_aloittanut", f"aloittaa {fi_date(c.start)}"
    if c.end is not None and d > c.end:
        return "sopimus", f"määräaikainen päättyy {fi_date(c.end)}"
    for a in absences:
        if a.covers(d):
            return "poissa", ABSENCE_TEXT.get(a.kind, a.kind)
    return None


def upcoming_gaps(cleaners: list[Cleaner], absences: list[Absence], bookings: list[Booking], start: date,
                  weeks: int) -> list[VisitGap]:
    """Voimassa olevien varausten tulevat käynnit `weeks` viikon ajalta, joilla vakiotekijä puuttuu, sekä
    tuuraajaehdotus samoilla kovilla ehdoilla kuin uudessa varauksessa (sama tuuraaja varauksen kaikille
    aukoille, jos mahdollista)."""
    by_id = {c.id: c for c in cleaners}
    by_c = absences_by_cleaner(absences)
    monday = start - timedelta(days=start.weekday())
    load = build_load(bookings, monday, weeks + 1)
    out: list[VisitGap] = []
    # Varaukset käydään läpi aikajärjestyksessä, jotta aikaisin aukko saa ensimmäisenä ehdotuksen.
    for b in sorted(bookings, key=lambda b: (b.weekday, b.start_min, b.id)):
        main = by_id.get(b.cleaner_id)
        if main is None:
            continue
        items: list[VisitGap] = []
        for i in range(weeks + 1):
            d = monday + timedelta(weeks=i, days=b.weekday)
            if d < start or d >= start + timedelta(weeks=weeks) or not b.occurs_on(d):
                continue
            sub_id = next((s.cleaner_id for s in b.substitutions if s.date == d), None)
            if sub_id is not None:
                # Jo tuurattu: aukko avautuu uudelleen, jos tuuraajalle on tullut poissaolo tai työsuhde ei kata.
                sub = by_id.get(sub_id)
                why = main_absence(sub, d, by_c.get(sub_id, [])) if sub else ("poissa", "tuntematon tekijä")
                if why is not None:
                    items.append(VisitGap(b, d, "tuuraaja", f"tuuraaja {sub.name if sub else sub_id}: {why[1]}"))
                continue
            if d in b.gap_dates:
                items.append(VisitGap(b, d, "avoin", "avoin tehtävä CRM:ssä, tekijä puuttuu"))
                continue
            why = main_absence(main, d, by_c.get(main.id, []))
            if why is not None:
                items.append(VisitGap(b, d, why[0], why[1]))
        if not items:
            continue
        service = b.service if b.service in config.SERVICES and config.SERVICES[b.service]["recurring"] \
            else config.DEFAULT_SERVICE
        q = Query(area=b.customer_area if b.customer_area in config.AREAS else main.home_area,
                  rhythm={1: 4, 2: 2, 4: 1}.get(b.step_weeks, 2), phase=0, duration_min=b.duration_min,
                  horizon_months=1, first_monday=monday, windows=b.windows,
                  pets=b.pets and config.SERVICES[service]["env"] == "koti", service=service)
        target = CandidateEval(cleaner=main, static_reason=None, km=0.0, travel_min=0,
                               weeks=[WeekStatus(g.date, False, g.reason_code, g.reason) for g in items])
        plan = suggest_substitutes(target, cleaners, q, b.weekday, b.start_min, load, by_c, include_contract=True)
        chosen = dict(plan.assignments)
        for g in items:
            g.suggestion = chosen.get(g.date)
            if g.suggestion is not None:
                # Ehdotus varaa tuuraajan tälle ajalle: seuraavat varaukset eivät saa samaa henkilöä
                # samaan aikaan, eikä hänen viikkotuntitoiveensa ylity ehdotusten summana.
                load.busy[g.suggestion.id][g.date].append((b.start_min, b.start_min + b.duration_min))
                load.hours[g.suggestion.id][g.date - timedelta(days=g.date.weekday())] += b.duration_min / 60
        out += items
    out.sort(key=lambda g: (g.date, g.booking.start_min, g.booking.id))
    return out
