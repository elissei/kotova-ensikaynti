"""Ensikäynnin komponentti: kirjautuminen, kalenterinäkymä ja sen JSON-reitit.

Komponentti hakee kaiken datan CRM-adapterin kautta (adapter.py) ja laskee näkymän
hakulogiikalla (search.py). Se ei tuo CRM:n tietokantamoduulia.
"""
from __future__ import annotations

import hmac
import html
import json
import secrets
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import config, search
from .adapter import CrmClient, CrmConflict, CrmError, CrmUnavailable, Snapshot
from .clock import first_monday, today_local
from .domain import Query, monday_of

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["fidate"] = lambda s: search.fi_date(date.fromisoformat(s))

RHYTHM_TEXT = {4: "viikoittain", 2: "joka 2. viikko", 1: "joka 4. viikko"}


def cell_label(weekday: int, start: int, duration_min: int) -> str:
    """Esim. "ke 8–11" tai "ke 8–10.30"."""
    return f"{config.WEEKDAYS[weekday]} {config.time_range(start, duration_min)}"


def iso_week(d: date) -> int:
    return d.isocalendar().week


# ------------------------------------------------------------------ istunto ja suojaus

def csrf_token(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = request.session["csrf"] = secrets.token_urlsafe(24)
    return tok


def _csrf_ok(request: Request, sent: str) -> bool:
    return bool(sent) and hmac.compare_digest(sent, request.session.get("csrf", ""))


def logged_in(request: Request) -> bool:
    return request.session.get("user") == config.DEMO_USER


def require_api_user(request: Request) -> None:
    if not logged_in(request):
        raise HTTPException(401, "Kirjaudu sisään")


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    ctx.update(request=request, csrf=csrf_token(request), user=request.session.get("user"),
               flash=request.session.pop("flash", None), notice=request.session.pop("notice", None))
    return templates.TemplateResponse(request, name, ctx)


def crm(request: Request) -> CrmClient:
    return CrmClient.for_app(request.app)


# ------------------------------------------------------------------ kirjautuminen

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html")


# Epäonnistuneet kirjautumiset IP-osoitteittain (muistissa; riittää yhden prosessin demoon).
_failures: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    """Asiakkaan IP. Luotetaan vain välityspalvelimen viimeisenä lisäämään osoitteeseen: asiakas voi
    kirjoittaa X-Forwarded-For-otsakkeen alun itse, joten ensimmäinen arvo ei kelpaa rajoittimelle."""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "?"


def _too_many_failures(ip: str) -> bool:
    q = _failures[ip]
    while q and q[0] < time.monotonic() - config.LOGIN_WINDOW_S:
        q.popleft()
    return len(q) >= config.LOGIN_MAX_FAILURES


@router.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""), csrf: str = Form("")):
    if not _csrf_ok(request, csrf):
        raise HTTPException(400, "Lomakkeen tarkiste puuttuu tai on vanhentunut. Lataa sivu uudelleen.")
    ip = _client_ip(request)
    if _too_many_failures(ip):
        request.session["flash"] = "Liian monta epäonnistunutta yritystä. Odota hetki ja yritä uudelleen."
        return RedirectResponse("/login", status_code=303)
    user_ok = hmac.compare_digest(username.strip().lower().encode(), config.DEMO_USER.encode())
    pw_ok = hmac.compare_digest(password.encode(), config.DEMO_PASSWORD.encode())
    if not (user_ok and pw_ok):
        _failures[ip].append(time.monotonic())
        request.session["flash"] = "Väärä tunnus tai salasana"
        return RedirectResponse("/login", status_code=303)
    _failures.pop(ip, None)
    request.session.clear()
    request.session.update(user=config.DEMO_USER, csrf=secrets.token_urlsafe(24))
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    if _csrf_ok(request, csrf):
        request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ------------------------------------------------------------------ sivut

@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    areas: dict[str, list[tuple[str, str]]] = {}
    for key, (label, city, _, _) in config.AREAS.items():
        areas.setdefault(city, []).append((key, label))
    opts = {"areas": areas, "default_area": config.DEFAULT_AREA, "horizons": list(config.HORIZONS),
            "default_horizon": config.DEFAULT_HORIZON, "rhythms": [(r, RHYTHM_TEXT[r]) for r in (1, 2, 4)],
            "default_rhythm": config.DEFAULT_RHYTHM,
            "durations": config.DURATIONS, "default_duration": config.DEFAULT_DURATION,
            "services": [(k, v["label"], v["env"]) for k, v in config.SERVICES.items() if v["recurring"]],
            "default_service": config.DEFAULT_SERVICE}
    return render(request, "index.html", opts=opts)


@router.get("/varaus/{booking_id}", response_class=HTMLResponse)
async def booking_page(request: Request, booking_id: int):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    try:
        b = await crm(request).get_booking(booking_id)
    except CrmError as e:
        return HTMLResponse(f"<p>{html.escape(e.detail)}</p><p><a href='/'>Takaisin</a></p>", status_code=e.status)
    first = date.fromisoformat(b["first_date"])
    slot = f"{config.WEEKDAY_NAMES[b['weekday']]} {config.time_range(b['start_min'], b['duration_min'])}"
    rhythm = step_text(b["step_weeks"])
    first_text = f"{search.fi_date(first)} (vk {iso_week(first)})"
    period = (f", viimeinen käynti {search.fi_date(date.fromisoformat(b['end_date']))}" if b.get("end_date")
              else ", toistaiseksi voimassa")
    return render(request, "booking.html", b=b, raw=json.dumps(b, ensure_ascii=False, indent=2),
                  when=f"{slot}, {rhythm}, ensimmäinen käynti {first_text}{period}", slot=slot, rhythm=rhythm,
                  first_text=first_text, cancelled_at=fi_timestamp(b.get("cancelled_at")),
                  service=service_label(b.get("service")),
                  area=config.AREAS.get(b["customer"]["area"], ("?",))[0])


def service_label(code: str | None, short: bool = False) -> str:
    s = config.SERVICES.get(code or config.DEFAULT_SERVICE)
    return (s["short"] if short else s["label"]) if s else str(code)


def step_text(step_weeks: int) -> str:
    return RHYTHM_TEXT[{1: 4, 2: 2, 4: 1}[step_weeks]]


def fi_timestamp(iso: str | None) -> str | None:
    """CRM:n aikaleima (ISO) muotoon 1.12.2026 klo 14.05."""
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{t.day}.{t.month}.{t.year} klo {t.hour}.{t.minute:02d}"


GAP_WINDOWS = (4, 8, 12)        # aukkojen ennakoinnin jaksot viikkoina
GAP_REASON = {"poissa": "poissaolo", "sopimus": "määräaikainen sopimus päättyy",
              "ei_aloittanut": "työsuhde alkaa myöhemmin", "avoin": "avoin tehtävä", "tuuraaja": "tuuraaja ei pääse"}


async def gap_items(request: Request, weeks: int):
    """Tulevat aukot nykyisissä varauksissa tuoreella CRM-datalla (ei omaa kopiota)."""
    start = today_local()
    snap = await crm(request).snapshot(start, start + timedelta(weeks=weeks))
    return snap, search.upcoming_gaps(snap.cleaners, snap.absences, snap.bookings, start, weeks)


@router.get("/aukot", response_class=HTMLResponse)
async def gaps_page(request: Request):
    """Aukkojen ennakointi: voimassa olevat toistuvat varaukset, joiden vakiotekijä puuttuu tulevilla käynneillä."""
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    try:
        weeks = int(request.query_params.get("vk", 8))
    except ValueError:
        weeks = 8
    weeks = weeks if weeks in GAP_WINDOWS else 8
    try:
        snap, items = await gap_items(request, weeks)
    except CrmError as e:
        return HTMLResponse(f"<p>{html.escape(e.detail)}</p><p><a href='/'>Takaisin</a></p>", status_code=e.status)
    names = {c.id: c.name for c in snap.cleaners}
    versions = snap.versions()
    groups: dict[int, dict] = {}
    for g in items:
        b = g.booking
        grp = groups.setdefault(b.id, {
            "id": b.id, "customer": b.customer, "main": names.get(b.cleaner_id, "?"), "version": b.version,
            "slot": cell_label(b.weekday, b.start_min, b.duration_min), "rhythm": step_text(b.step_weeks),
            "service": service_label(b.service, short=True), "rows": [], "new_main_from": None})
        if g.reason_code == "sopimus" and grp["new_main_from"] is None:
            # Vakiotekijän työsuhde päättyy: tuuraus on vain väliaikainen ratkaisu.
            grp["new_main_from"] = search.fi_date(g.date)
        grp["rows"].append({
            "date": g.date.isoformat(), "label": f"{config.WEEKDAYS[g.date.weekday()]} {search.fi_short(g.date)}",
            "reason_code": g.reason_code, "kind": GAP_REASON[g.reason_code], "reason": g.reason,
            "sub_id": g.suggestion.id if g.suggestion else None,
            "sub_name": g.suggestion.name if g.suggestion else None,
            "sub_version": versions.get(g.suggestion.id) if g.suggestion else None})
    rows = [r for grp in groups.values() for r in grp["rows"]]
    return render(request, "aukot.html", groups=list(groups.values()), weeks=weeks, windows=GAP_WINDOWS,
                  total=len(rows), covered=sum(1 for r in rows if r["sub_id"]),
                  until=search.fi_date(today_local() + timedelta(weeks=weeks)))


@router.post("/api/aukot/vahvista")
async def api_confirm_gap(request: Request):
    """Vahvistaa tuuraajan (tai kirjaa avoimen tehtävän) yhdelle käynnille. Tarkistus tuoreella datalla ja
    CRM:n suojat kuten varauksessa: versio, päällekkäisyys ja idempotenssiavain."""
    require_api_user(request)
    if not _csrf_ok(request, request.headers.get("x-csrf-token", "")):
        raise HTTPException(400, "Lomakkeen tarkiste puuttuu tai on vanhentunut. Lataa sivu uudelleen.")
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise TypeError
        bid, day = int(body["booking_id"]), date.fromisoformat(body["date"])
        sub = int(body["cleaner_id"]) if body.get("cleaner_id") is not None else None
        b_version = int(body["booking_version"])
        s_version = int(body["cleaner_version"]) if body.get("cleaner_version") is not None else None
        key = str(body["idempotency_key"]) if body.get("idempotency_key") else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return _bad("Virheellinen pyyntö. Lataa sivu uudelleen.", 400)
    if key is not None and not 8 <= len(key) <= 64:
        return _bad("Virheellinen lomaketunniste. Lataa sivu uudelleen.", 400)
    weeks = max(GAP_WINDOWS)
    try:
        snap, items = await gap_items(request, weeks)
    except CrmError as e:
        return crm_error(e)
    item = next((g for g in items if g.booking.id == bid and g.date == day), None)
    reason_code, reason = (item.reason_code, item.reason) if item else ("poissa", "")
    if item is None and key is None:
        return _bad("Käynti ei ole enää aukko. Lataa sivu uudelleen.")
    changed = ("Tilanne muuttui, joten kirjausta ei tehty: {}. Tulevat aukot ja ehdotukset haettiin uudelleen.")
    if item is not None and sub is not None:
        # Tuuraajan kovat ehdot tuoreella datalla (sama kuin ehdotuksessa).
        cleaners = {c.id: c for c in snap.cleaners}
        c = cleaners.get(sub)
        b = item.booking
        q = Query(area=b.customer_area if b.customer_area in config.AREAS else config.DEFAULT_AREA,
                  rhythm={1: 4, 2: 2, 4: 1}.get(b.step_weeks, 2), phase=0, duration_min=b.duration_min,
                  horizon_months=1, first_monday=monday_of(day), windows=b.windows, pets=b.pets,
                  service=config.recurring_service(b.service))
        ld = search.build_load(snap.bookings, monday_of(day), 1)
        by_c = search.absences_by_cleaner(snap.absences)
        if c is None or search.static_check(c, q, b.weekday, b.start_min)[0] is not None:
            return _bad(f"{c.name if c else 'Tuuraaja'} ei sovi tälle käynnille.")
        busy, detail = search.week_check(c, day, b.start_min, b.duration_min, ld, by_c.get(c.id, []))
        if busy is not None:
            # Ehdotus oli vanhentunut (esim. sama tuuraaja vahvistettiin juuri toiseen käyntiin): 409.
            msg = changed.format(f"{c.name}: {detail or search.REASON_TEXT[busy]} {search.fi_short(day)}")
            request.session["flash"] = msg
            return JSONResponse({"error": msg, "conflict": True}, status_code=409)
    payload = {"date": day.isoformat(), "cleaner_id": sub,
               "reason_code": reason_code if reason_code not in ("avoin", "tuuraaja") else "poissa", "reason": reason,
               "expected_version": b_version, "expected_cleaner_version": s_version, "idempotency_key": key}
    try:
        res = await crm(request).record_gap(bid, payload)
    except CrmConflict:
        msg = "Varaus tai tuuraajan kalenteri muuttui, joten kirjausta ei tehty. Tulevat aukot haettiin uudelleen."
        request.session["flash"] = msg
        return JSONResponse({"error": msg, "conflict": True}, status_code=409)
    except CrmError as e:
        return crm_error(e)
    names = {c.id: c.name for c in snap.cleaners}
    if res.get("replayed"):
        msg = "Kirjaus oli jo tallentunut CRM:ään (sama painallus), uutta ei tehty."
    elif sub is not None:
        msg = (f"Tuuraaja {names.get(sub, '?')} kirjattu käynnille {search.fi_short(day)}, "
               f"ja kohdekortti on jaettu hänelle.")
    else:
        msg = f"Käynti {search.fi_short(day)} kirjattu avoimeksi tehtäväksi."
    request.session["notice"] = msg
    return {"ok": True, "message": msg, "replayed": bool(res.get("replayed"))}


@router.get("/varaukset", response_class=HTMLResponse)
async def bookings_page(request: Request):
    """Tehdyt varaukset: tämän komponentin kautta tehdyt varaukset CRM:stä, myös perutut."""
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    try:
        rows = await crm(request).list_bookings(source="ensikaynti", status="kaikki")
    except CrmError as e:
        return HTMLResponse(f"<p>{html.escape(e.detail)}</p><p><a href='/'>Takaisin</a></p>", status_code=e.status)
    items = [{"id": b["id"], "customer": b["customer_name"], "cleaner": b["cleaner_name"],
              "slot": cell_label(b["weekday"], b["start_min"], b["duration_min"]),
              "rhythm": step_text(b["step_weeks"]), "first": search.fi_short(date.fromisoformat(b["first_date"])),
              "last": search.fi_short(date.fromisoformat(b["end_date"])) if b.get("end_date") else None,
              "service": service_label(b.get("service"), short=True),
              "cancelled": b["status"] == "peruttu", "cancelled_at": fi_timestamp(b.get("cancelled_at"))}
             for b in sorted(rows, key=lambda b: b["id"], reverse=True)]
    return render(request, "bookings.html", items=items,
                  active=sum(1 for i in items if not i["cancelled"]))


# ------------------------------------------------------------------ haun parametrit

def parse_query(p: dict) -> Query:
    def num(name, allowed, default):
        try:
            v = int(p.get(name, default))
        except (TypeError, ValueError):
            return default
        return v if v in allowed else default

    area = p.get("alue") if p.get("alue") in config.AREAS else config.DEFAULT_AREA
    rhythm = num("rytmi", config.RHYTHMS, config.DEFAULT_RHYTHM)
    step = config.RHYTHMS[rhythm]
    phase = num("vaihe", range(step), 0)
    duration = num("kesto", config.DURATIONS, config.DEFAULT_DURATION)
    horizon = num("janne", config.HORIZONS, config.DEFAULT_HORIZON)
    truthy = ("1", "true", "on", True)
    service = config.recurring_service(p.get("palvelu"))
    home = config.SERVICES[service]["env"] == "koti"
    return Query(area=area, rhythm=rhythm, phase=phase, duration_min=duration, horizon_months=horizon,
                 first_monday=first_monday(today_local()), windows=p.get("ikkunat") in truthy,
                 pets=home and p.get("lemmikit") in truthy, service=service)


def phase_options(q: Query) -> list[dict]:
    step = config.RHYTHMS[q.rhythm]
    out = []
    for ph in range(step):
        weeks = [iso_week(q.first_monday + timedelta(weeks=ph + step * k)) for k in range(3)]
        if step == 1:
            label = "viikoittain"
        elif step == 2:
            label = f"{'AB'[ph]}-viikot, vk {weeks[0]}…"
        else:
            label = f"{ph + 1}. kierto, vk {weeks[0]}…"
        out.append({"value": ph, "label": label})
    return out


async def load(request: Request, q: Query) -> Snapshot:
    end = q.first_monday + timedelta(weeks=config.HORIZONS[q.horizon_months])
    return await crm(request).snapshot(q.first_monday, end)


def describe(q: Query) -> str:
    return (f"{service_label(q.service, short=True).capitalize()} · {config.AREAS[q.area][0]} · "
            f"{RHYTHM_TEXT[q.rhythm]} · {q.duration_min / 60:g} h · "
            f"tarkistettu {q.horizon_months} kk ({config.HORIZONS[q.horizon_months]} vk alkaen "
            f"{search.fi_short(q.first_monday)})")


# Lyhyt syy ruutuun (mahtuu 375 px:n näytöllä ilman sanan katkaisua). Pidempi syy näkyy ruudun tiedoissa.
CELL_REASON = {"kaikki varattu": "varattu", "määräaikaiset päättyvät": "sopimus päättyy",
               "uusi tekijä ei vielä aloittanut": "ei vielä alkanut", "alueella ei tekijöitä": "ei tekijää",
               "ei ikkunanpesijää": "ei osaajaa", "eläinallergiat": "allergia",
               "ei ikkunanpesijää ilman eläinallergiaa": "ei osaajaa", "ei työaikaa": "ei työaikaa",
               "ei soveltuvia tekijöitä": "ei sopivia", "soveltuvat tekijät varattu": "varattu",
               "poissaoloja": "poissa"}


def cell_json(c: search.CellResult, duration_min: int) -> dict:
    return {"weekday": c.weekday, "start": c.start, "label": cell_label(c.weekday, c.start, duration_min),
            "status": c.status,
            "count": c.count, "covered": c.best_covered, "total": c.total, "reason": c.reason,
            "short": CELL_REASON.get(c.reason, c.reason),
            "nearest": ({"weekday": c.nearest[0], "start": c.nearest[1],
                         "label": cell_label(*c.nearest, duration_min)} if c.nearest else None)}


def service_json(q: Query) -> dict:
    s = config.SERVICES[q.service]
    return {"code": q.service, "label": s["label"], "env": s["env"], "env_label": config.ENVIRONMENTS[s["env"]]}


def crm_error(e: CrmError) -> JSONResponse:
    """CRM:n virhe käyttäjälle selkokielisenä. Saatavuusongelmat 503, hylätyt tiedot 422."""
    if isinstance(e, CrmUnavailable):
        return JSONResponse({"error": e.detail, "retry": True}, status_code=503)
    if e.status in (400, 404, 422):
        return JSONResponse({"error": f"CRM hylkäsi tiedot. {e.detail}"}, status_code=422)
    return JSONResponse({"error": "CRM:n virhe. Yritä hetken päästä uudelleen.", "retry": True}, status_code=503)


# ------------------------------------------------------------------ JSON-reitit

@router.get("/api/kalenteri")
async def api_grid(request: Request):
    require_api_user(request)
    q = parse_query(dict(request.query_params))
    try:
        snap = await load(request, q)
    except CrmError as e:
        return crm_error(e)
    cells = search.evaluate_grid(snap.cleaners, snap.absences, snap.bookings, q)
    return {"title": describe(q), "phases": phase_options(q), "phase": q.phase,
            "service": service_json(q),
            "rows": [{"start": st, "label": f"{config.fmt_time(st)}.00" if st % 60 == 0 else config.fmt_time(st)}
                     for st in config.start_rows(q.duration_min)],
            "days": config.WEEKDAYS, "cells": [cell_json(c, q.duration_min) for c in cells]}


def _reason_text(w: search.WeekStatus) -> str:
    return w.detail if w.reason in ("poissa", "ei_aloittanut", "sopimus") else search.REASON_TEXT[w.reason]


def _week_json(w: search.WeekStatus, subs: dict[date, dict]) -> dict:
    return {"date": w.date.isoformat(), "label": search.fi_short(w.date), "week": iso_week(w.date), "ok": w.ok,
            "reason_code": w.reason, "reason": None if w.ok else _reason_text(w), "sub": subs.get(w.date)}


def candidate_json(ev: search.CandidateEval, plan: search.SubstitutePlan | None) -> dict:
    subs = {d: {"id": c.id, "name": c.name, "version": c.version} for d, c in (plan.assignments if plan else [])}
    n_start = sum(1 for w in ev.weeks if w.reason == "ei_aloittanut")
    n_end = sum(1 for w in ev.weeks if w.reason == "sopimus")
    start_warning = (f"Työsuhde alkaa {search.fi_date(ev.cleaner.start)}: {n_start} ensimmäistä käyntiä "
                     f"hoitaa joku muu." if n_start else None)
    contract_warning = (f"Määräaikainen sopimus päättyy {search.fi_date(ev.cleaner.end)}: {n_end} käyntiä jää "
                        f"ilman vakiotekijää. Valitse toinen tekijä tai sovi jatkosta tietoisesti."
                        if n_end else None)
    # Varaus jatkuu toistaiseksi: tiedossa oleva määräaikaisen sopimuksen loppu jakson jälkeen kerrotaan heti.
    last = ev.weeks[-1].date if ev.weeks else None
    after_warning = (f"Määräaikainen sopimus päättyy {search.fi_date(ev.cleaner.end)}, tarkistusjakson jälkeen. "
                     f"Varaus jatkuu toistaiseksi, joten silloin tarvitaan uusi vakiotekijä."
                     if ev.cleaner.end is not None and last is not None and ev.cleaner.end >= last else None)
    sub_people: dict[int, dict] = {}
    for d, c in (plan.assignments if plan else []):
        sub_people.setdefault(c.id, {"id": c.id, "name": c.name, "version": c.version, "dates": []})
        sub_people[c.id]["dates"].append(search.fi_short(d))
    gap = ev.contract_gap
    return {
        "id": ev.cleaner.id, "name": ev.cleaner.name, "version": ev.cleaner.version, "score": round(ev.score, 1),
        "full": ev.full, "covered": ev.covered, "total": ev.total, "notes": ev.notes,
        "start_warning": start_warning, "contract_warning": contract_warning,
        "contract_after_warning": after_warning,
        "contract_gap_reason": gap.reason if gap else None,
        "weeks": [_week_json(w, subs) for w in ev.weeks],
        "missing": sum(1 for w in ev.weeks if not w.ok),
        "substitutes": [{"date": d.isoformat(), "cleaner_id": c.id, "name": c.name, "version": c.version}
                        for d, c in (plan.assignments if plan else [])],
        "sub_people": list(sub_people.values()),
        "uncovered": [search.fi_short(d) for d in (plan.uncovered if plan else [])],
        "later_conflict": ev.later_conflict.isoformat() if ev.later_conflict else None,
    }


def evaluate_one(snap: Snapshot, q: Query, weekday: int, start: int):
    """Ruudun täysi arvio: tekijät, viikkokohtainen kattavuus ja tuuraajaehdotukset.
    Koko kalenteri lasketaan vain punaiselle ruudulle (lähin vihreä)."""
    ld = search.build_load(snap.bookings, q.first_monday, config.HORIZONS[q.horizon_months])
    by_c = search.absences_by_cleaner(snap.absences)
    cell = search.evaluate_cell(snap.cleaners, q, weekday, start, ld, by_c)
    if cell.status == "red":
        grid = search.evaluate_grid(snap.cleaners, snap.absences, snap.bookings, q)
        cell.nearest = next(c.nearest for c in grid if c.weekday == weekday and c.start == start)
    plans = {ev.cleaner.id: (search.suggest_substitutes(ev, snap.cleaners, q, weekday, start, ld, by_c)
                             if not ev.full else None) for ev in cell.candidates}
    return cell, plans, ld, by_c


def valid_cell(q: Query, wd: int, start: int) -> bool:
    """Ruutu on olemassa: arkipäivä ja aloitus, joka on valitun keston rivien joukossa."""
    return 0 <= wd < len(config.WEEKDAYS) and start in config.start_rows(q.duration_min)


def _cell_params(request: Request, q: Query) -> tuple[int, int]:
    try:
        wd, st = int(request.query_params.get("pv", "")), int(request.query_params.get("alku", ""))
    except ValueError:
        raise HTTPException(422, "pv ja alku puuttuvat")
    if not valid_cell(q, wd, st):
        raise HTTPException(422, "Tuntematon ruutu (aloitus ei sovi valitulle kestolle)")
    return wd, st


def _parse_time(text: str) -> int:
    """"8:00", "08.30" tai minuutit ("480") → minuutit keskiyöstä."""
    text = text.strip()
    if text.isdigit():
        return int(text)
    h, m = text.replace(".", ":").split(":")
    return int(h) * 60 + int(m)


@router.get("/api/jatkuvuus")
async def api_continuity(request: Request):
    """Jatkuvuustarkistus toistuvalle ajalle, liitettäväksi tilaussovellukseen tai ERP:hen.

    Parametrit: alue, paiva (ensimmäinen käynti, YYYY-MM-DD), aloitus (8:00), kesto (min),
    vali (käyntiväli viikkoina: 1, 2 tai 4), jakso (tarkistusjakso kk: 1, 3, 6, 12) sekä valinnaiset
    palvelu, ikkunat ja lemmikit. Palauttaa jokaiselle soveltuvalle tekijälle kattavuuden, puuttuvat
    viikot syineen ja tuuraajaehdotuksen. Logiikka on sama kuin kalenterin ruudussa (search.py)."""
    require_api_user(request)
    p = request.query_params
    try:
        area, first = p["alue"], date.fromisoformat(p["paiva"])
        start, dur, step, months = _parse_time(p["aloitus"]), int(p["kesto"]), int(p["vali"]), int(p["jakso"])
    except (KeyError, ValueError):
        return _bad("Parametrit: alue, paiva (YYYY-MM-DD), aloitus (esim. 8:00), kesto (min), vali (1, 2 tai 4 vk) "
                    "ja jakso (1, 3, 6 tai 12 kk).")
    problems = []
    if area not in config.AREAS:
        problems.append("tuntematon alue")
    if first.weekday() > 4:
        problems.append("ensimmäinen käynti ei ole arkipäivä")
    if first < today_local():
        problems.append("ensimmäinen käynti on menneisyydessä")
    if not (60 <= dur <= 240 and dur % 15 == 0) or start % 15 or start + dur > 24 * 60:
        problems.append("aloituksen ja keston pitää olla 15 minuutin tarkkuudella ja saman päivän aikana")
    if step not in (1, 2, 4):
        problems.append("käyntivälin pitää olla 1, 2 tai 4 viikkoa")
    if months not in config.HORIZONS:
        problems.append("jakson pitää olla 1, 3, 6 tai 12 kk")
    if problems:
        return _bad("Tarkista: " + ", ".join(problems) + ".")
    truthy = ("1", "true", "on")
    service = config.recurring_service(p.get("palvelu"))
    q = Query(area=area, rhythm={1: 4, 2: 2, 4: 1}[step], phase=0, duration_min=dur, horizon_months=months,
              first_monday=monday_of(first), windows=p.get("ikkunat") in truthy,
              pets=config.SERVICES[service]["env"] == "koti" and p.get("lemmikit") in truthy, service=service)
    try:
        snap = await load(request, q)
    except CrmError as e:
        return crm_error(e)
    wd = first.weekday()
    ld = search.build_load(snap.bookings, q.first_monday, config.HORIZONS[months])
    by_c = search.absences_by_cleaner(snap.absences)
    evals = [search.evaluate_candidate(c, q, wd, start, ld, by_c) for c in snap.cleaners]
    usable = sorted((e for e in evals if e.static_reason is None),
                    key=lambda e: (e.later_conflict is not None, not e.full, -e.score))
    dates = search.visit_dates(q, wd)
    return {
        "query": {"alue": area, "paiva": first.isoformat(), "aloitus": config.fmt_time(start), "kesto": dur,
                  "vali": step, "jakso": months, "palvelu": service},
        "visits": [d.isoformat() for d in dates],
        "checked_until": dates[-1].isoformat(),
        "booking_continues": "toistaiseksi",
        "cleaners": [candidate_json(e, search.suggest_substitutes(e, snap.cleaners, q, wd, start, ld, by_c)
                                    if not e.full else None) for e in usable],
        "excluded": [{"id": e.cleaner.id, "name": e.cleaner.name, "reason": search.REASON_TEXT[e.static_reason]}
                     for e in evals if e.static_reason is not None],
    }


@router.get("/api/ruutu")
async def api_cell(request: Request):
    require_api_user(request)
    q = parse_query(dict(request.query_params))
    wd, st = _cell_params(request, q)
    try:
        snap = await load(request, q)
    except CrmError as e:
        return crm_error(e)
    cell, plans, _, _ = evaluate_one(snap, q, wd, st)
    dates = search.visit_dates(q, wd)
    return {
        "cell": cell_json(cell, q.duration_min),
        "title": f"{config.WEEKDAY_NAMES[wd]} {config.time_range(st, q.duration_min)}",
        "subtitle": f"{RHYTHM_TEXT[q.rhythm]} · ensimmäinen käynti {search.fi_short(dates[0])} (vk {iso_week(dates[0])})"
                    f" · {len(dates)} käyntiä {q.horizon_months} kk:n tarkistusjaksolla (varaus jatkuu toistaiseksi)",
        "first_date": dates[0].isoformat(),
        "service": service_json(q),
        "candidates": [candidate_json(ev, plans[ev.cleaner.id]) for ev in cell.candidates],
        "reason_lines": cell.reason_lines,
    }


LIMITS = {"name": 120, "address": 200, "phone": 40, "goals": 1000, "specifics": 1000, "dont": 1000,
          "message": 1000}
FIELD_NAMES = {"name": "Asiakkaan nimi", "address": "Osoite", "phone": "Puhelin", "goals": "Tavoitteet",
               "specifics": "Erityispiirteet", "dont": "Älä tee", "message": "Viesti tekijälle"}


def _bad(msg: str, status: int = 422) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


@router.post("/api/varaa")
async def api_book(request: Request):
    require_api_user(request)
    if not _csrf_ok(request, request.headers.get("x-csrf-token", "")):
        raise HTTPException(400, "Lomakkeen tarkiste puuttuu tai on vanhentunut. Lataa sivu uudelleen.")
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise TypeError
        q = parse_query(body.get("query") or {})
        wd, st, cid = int(body["weekday"]), int(body["start"]), int(body["cleaner_id"])
        versions = {int(k): int(v) for k, v in (body.get("versions") or {}).items()}
        subs_in = [(date.fromisoformat(s["date"]), int(s["cleaner_id"])) for s in body.get("substitutions") or []]
        customer, card = body.get("customer") or {}, body.get("site_card") or {}
        fields = {k: str(customer.get(k, "")).strip() for k in ("name", "address", "phone")}
        fields |= {k: str(card.get(k, "")).strip() for k in ("goals", "specifics", "dont", "message")}
        m2_raw = str(card.get("area_m2") or "").strip()
        area_m2 = int(m2_raw) if m2_raw else None
        key = body.get("idempotency_key")
        key = str(key) if key else None
        acks = {k: bool(body.get(k)) for k in ("acknowledge_start", "acknowledge_contract", "acknowledge_uncovered")}
    except (ValueError, KeyError, TypeError, AttributeError):
        return _bad("Virheellinen pyyntö. Lataa sivu uudelleen.", 400)
    if not valid_cell(q, wd, st):
        return _bad("Tuntematon ruutu (aloitus ei sovi valitulle kestolle)", 400)
    if key is not None and not 8 <= len(key) <= 64:
        return _bad("Virheellinen lomaketunniste. Lataa sivu uudelleen.", 400)
    if not fields["name"]:
        return _bad("Asiakkaan nimi puuttuu")
    too_long = [FIELD_NAMES[k] for k, v in fields.items() if len(v) > LIMITS[k]]
    if too_long:
        return _bad(f"Liian pitkä teksti: {', '.join(too_long)}")
    business = q.environment == "liike"
    if business and (area_m2 is None or not 1 <= area_m2 <= config.MAX_AREA_M2):
        return _bad(f"Anna liike- tai toimitilan neliöt (1–{config.MAX_AREA_M2}).")
    if not business:
        area_m2, fields["message"] = None, ""     # neliöt ja viesti kuuluvat vain liiketilan kohdekorttiin

    try:
        snap = await load(request, q)
    except CrmError as e:
        return crm_error(e)
    current = snap.versions()
    involved = {cid} | {c for _, c in subs_in}
    if any(c not in current for c in involved):
        return _bad("Tuntematon tekijä")

    gaps: list[dict] = []
    sub_dates = {d for d, _ in subs_in}
    # Jos kalenteri on ennallaan, valinta tarkistetaan tuoreella datalla. Jos se on muuttunut,
    # CRM:n versiotarkistus hylkää varauksen (409) tai, jos kyse on saman lomakkeen
    # uudelleenyrityksestä, palauttaa jo tehdyn varauksen (idempotenssiavain).
    if all(versions.get(c) == current[c] for c in involved):
        cell, plans, ld, by_c = evaluate_one(snap, q, wd, st)
        ev = next((e for e in cell.candidates if e.cleaner.id == cid), None)
        if ev is None:
            return _bad("Tekijä ei sovi tähän ruutuun")
        missing = {w.date: w for w in ev.weeks if not w.ok}
        cleaners = {c.id: c for c in snap.cleaners}
        if len(sub_dates) != len(subs_in):
            return _bad("Samalle käynnille on annettu kaksi tuuraajaa")
        for d, sc in subs_in:
            if d not in missing or sc == cid:
                return _bad(f"Tuuraaja annettu käynnille {search.fi_short(d)}, jolla vakiotekijä on paikalla")
            w = missing[d]
            if w.reason == "sopimus":
                return _bad(f"Käynti {search.fi_short(d)} on sopimuksen päättymisen jälkeen: jatko sovitaan erikseen")
            static, _, _ = search.static_check(cleaners[sc], q, wd, st)
            if static is not None or search.week_check(cleaners[sc], d, st, q.duration_min, ld,
                                                       by_c.get(sc, []))[0] is not None:
                return _bad(f"{cleaners[sc].name} ei pääse käynnille {search.fi_short(d)}")
        codes = {w.reason for w in missing.values()}
        if "ei_aloittanut" in codes and not acks["acknowledge_start"]:
            return _bad("Vakiotekijä aloittaa myöhemmin. Vahvista, että ensimmäiset käynnit hoitaa joku muu.")
        if "sopimus" in codes and not acks["acknowledge_contract"]:
            return _bad("Määräaikainen sopimus päättyy kesken jakson. Vahvista, että jatkosta sovitaan erikseen, "
                        "tai valitse toinen tekijä.")
        uncovered = [d for d in missing if d not in sub_dates]
        if uncovered and not acks["acknowledge_uncovered"]:
            return _bad(f"{len(uncovered)} käyntiä jää ilman tekijää. Vahvista, että ne kirjataan CRM:ään "
                        "avoimiksi tehtäviksi.")
        gaps = [{"date": d.isoformat(), "reason_code": w.reason, "reason": _reason_text(w)}
                for d, w in sorted(missing.items())]

    dates = search.visit_dates(q, wd)
    payload = {
        "customer": {"name": fields["name"], "area": q.area, "address": fields["address"], "phone": fields["phone"],
                     "pets": q.pets, "windows": q.windows},
        "service": q.service,
        "site_card": {"goals": fields["goals"], "specifics": fields["specifics"], "dont": fields["dont"],
                      "area_m2": area_m2, "message": fields["message"]},
        "cleaner_id": cid, "weekday": wd, "start_min": st, "duration_min": q.duration_min,
        "step_weeks": config.RHYTHMS[q.rhythm], "first_date": dates[0].isoformat(),
        # Varaus jatkuu toistaiseksi (ei end_datea). Saatavuus on tarkistettu valitulle jaksolle, ja CRM
        # tarkistaa päällekkäisyyden muiden varausten kanssa ilman ylärajaa.
        "substitutions": [{"date": d.isoformat(), "cleaner_id": c} for d, c in subs_in],
        "gaps": gaps, **acks,
        # Versiot, jotka käyttäjä näki ruudun tiedoissa (ei juuri haettuja), jotta väliin tullut muutos huomataan.
        "expected_versions": {str(c): versions.get(c, -1) for c in involved},
        "idempotency_key": key,
    }
    try:
        res = await crm(request).create_booking(payload)
    except CrmConflict as e:
        names = ", ".join(sorted({c["name"] for c in e.conflicts if c.get("name")}))
        if e.kind == "overlap":
            day = date.fromisoformat(min(c["date"] for c in e.conflicts))
            later = day > dates[-1]
            what = (f"Tekijällä on jo käynti samaan aikaan {search.fi_date(day)} alkaen"
                    + (" eli tarkistetun jakson jälkeen. Varaus jatkuisi toistaiseksi, joten se törmäisi"
                       " myöhemmin toiseen asiakkaaseen" if later else ""))
        else:
            what = "Kalenteri on muuttunut sen jälkeen, kun haku tehtiin"
        return JSONResponse({"error": f"{what} ({names}). Tilanne haettiin uudelleen: tarkista valinta.",
                             "conflict": True, "changed": names}, status_code=409)
    except CrmError as e:
        return crm_error(e)
    who = next(c.name for c in snap.cleaners if c.id == cid)
    n_open = res.get("open_tasks", 0)
    msg = (f"Varattu ({service_label(q.service, short=True)}): {cell_label(wd, st, q.duration_min)}, {RHYTHM_TEXT[q.rhythm]} alkaen {search.fi_short(dates[0])}, jatkuu toistaiseksi "
           f"(saatavuus tarkistettu {search.fi_date(dates[-1])} asti), "
           f"vakiotekijä {who}" + (f", tuuraajia {len(subs_in)} käynnille" if subs_in else "")
           + (f", {n_open} käyntiä avoimina tehtävinä" if n_open else "") + ".")
    if res.get("replayed"):
        msg = "Varaus oli jo tallentunut CRM:ään (sama lomake), uutta ei tehty."
    return {"ok": True, "booking_id": res["booking_id"], "url": f"/varaus/{res['booking_id']}", "message": msg,
            "replayed": bool(res.get("replayed"))}


@router.post("/api/varaus/{booking_id}/peru")
async def api_cancel(request: Request, booking_id: int):
    """Varauksen peruminen varaussivulta. Sama käsittely kuin varauksessa: istunto, CSRF,
    idempotenssiavain, 409 → tilanne haetaan uudelleen, CRM:n katkos → 503."""
    require_api_user(request)
    if not _csrf_ok(request, request.headers.get("x-csrf-token", "")):
        raise HTTPException(400, "Lomakkeen tarkiste puuttuu tai on vanhentunut. Lataa sivu uudelleen.")
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise TypeError
        version = int(body["version"])
        key = body.get("idempotency_key")
        key = str(key) if key else None
        reason = str(body.get("reason") or "").strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        return _bad("Virheellinen pyyntö. Lataa sivu uudelleen.", 400)
    if key is not None and not 8 <= len(key) <= 64:
        return _bad("Virheellinen lomaketunniste. Lataa sivu uudelleen.", 400)
    if len(reason) > 200:
        return _bad("Liian pitkä teksti: Perumisen syy")
    payload = {"expected_version": version, "idempotency_key": key, "reason": reason}
    try:
        res = await crm(request).cancel_booking(booking_id, payload)
    except CrmConflict:
        msg = ("Varausta on muutettu sen jälkeen, kun avasit sivun, joten sitä ei peruttu. "
               "Tiedot haettiin uudelleen: tarkista ne ja peru tarvittaessa uudelleen.")
        request.session["flash"] = msg
        return JSONResponse({"error": msg, "conflict": True}, status_code=409)
    except CrmError as e:
        return crm_error(e)
    what = f"{cell_label(res['weekday'], res['start_min'], res['duration_min'])}, {step_text(res['step_weeks'])}"
    if res.get("already_cancelled"):
        msg = f"Varaus #{booking_id} oli jo peruttu, joten mitään ei muutettu."
    elif res.get("replayed"):
        msg = f"Varaus #{booking_id} oli jo peruttu tällä lomakkeella, joten mitään ei muutettu."
    else:
        msg = (f"Varaus #{booking_id} peruttu ({res['customer_name']}, {what}). "
               f"Aika on taas vapaana kalenterissa.")
    request.session["notice"] = msg
    return {"ok": True, "booking_id": booking_id, "message": msg, "status": res["status"],
            "replayed": bool(res.get("replayed")), "already_cancelled": bool(res.get("already_cancelled"))}
