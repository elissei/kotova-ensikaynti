"""Demo-CRM:n kuvitteellinen esimerkkidata. Kaikki nimet, osoitteet ja numerot ovat keksittyjä.

Data luodaan suhteessa kalenterin ensimmäiseen viikkoon (seuraava maanantai), joten demo
näyttää aina samalta päivästä riippumatta. Satunnaisuus on kiinteällä siemenellä.

Kalenterit täytetään 60–95 % tuntitoiveesta toistuvilla varauksilla (viikoittain, joka 2. tai joka 4. viikko),
jotka alkavat tasatunnein ja kestävät 2–3 h. Varaukset eivät mene tekijällä päällekkäin.
Kaksi aikaa on rakennettu käsin, jotta arvioijan kokeilupolku toimii joka päivä:

* ke 8–11, A-viikot: Sari ja Laura ovat vapaina koko kevään, mutta kummallakin on kesäloma.
  Aleksi aloittaa myöhemmin ja on vapaana kesällä, joten hän on luonteva tuuraaja.
  Muut ovat varattuja. → 3 kk vihreä, 12 kk keltainen.
* pe 14–17: kaikki varattu. → punainen.
Käsin varattu aika estää kaikki sen kanssa päällekkäiset satunnaiset varaukset (esim. ke 9–12).
"""
from __future__ import annotations

import random
import sqlite3
from calendar import monthrange
from datetime import date, timedelta

from . import config
from .clock import first_monday, now_iso, today_local

FULL = 32.0  # kokoaikaisen asiakastyön tuntitoive h/vko
WEEK = [0, 1, 2, 3, 4]

# nimi, koti, kulkutapa, taidot, eläinallergia, sopimus, tuntitoive, työpäivät, työaika (h), täyttöaste,
# kesäloma (kk, pv, viikkoja) tai None, talvilomaviikko (ISO-viikko 8 tai 9) tai False,
# työympäristö: K = kotitaloudet, L = liike- ja toimitilat, KL = molemmat (käyttäjän oletus, ei Kotovan tieto)
PEOPLE = [
    ("Sari Laaksonen", "ita-helsinki", "auto", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .80, (7, 5, 4), False, "K"),
    ("Laura Salminen", "vuosaari", "julkinen", "", False, "toistaiseksi", 25.0, [0, 1, 2, 3], (8, 17), .75, (6, 14, 3), False, "K"),
    ("Aleksi Mattila", "pohjois-helsinki", "auto", "ikkunat", False, "alkaa", FULL, WEEK, (8, 17), .60, None, False, "K"),
    ("Mikko Heinonen", "kallio", "auto", "", False, "6kk", FULL, WEEK, (8, 17), .70, None, 9, "KL"),
    ("Pekka Lindqvist", "keskusta", "julkinen", "ikkunat", False, "3kk", FULL, WEEK, (8, 17), .65, None, False, "L"),
    ("Johanna Salo", "ita-helsinki", "julkinen", "", True, "toistaiseksi", 15.0, WEEK, (8, 12), .80, (6, 28, 3), 9, "K"),
    ("Minna Koskinen", "kallio", "julkinen", "ikkunat", False, "toistaiseksi", FULL, [0, 1, 2, 4], (8, 17), .85, (7, 12, 4), 9, "K"),
    ("Tiina Rautio", "pohjois-helsinki", "julkinen", "", False, "toistaiseksi", 20.0, [0, 1, 2, 3], (8, 17), .90, (6, 21, 3), 8, "K"),
    ("Jari Mäkinen", "vuosaari", "auto", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .70, None, False, "KL"),
    ("Riikka Nieminen", "keskusta", "julkinen", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .70, (7, 26, 4), 8, "L"),
    ("Tuomas Pesonen", "koivukyla", "auto", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .75, (6, 7, 4), 9, "KL"),
    ("Kaisa Hyvönen", "tikkurila", "julkinen", "", False, "6kk", 20.0, WEEK, (8, 17), .60, None, False, "L"),
    ("Ville Kokkonen", "lansi-helsinki", "auto", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .85, (7, 5, 3), False, "KL"),
    ("Outi Räsänen", "lansi-helsinki", "julkinen", "", True, "toistaiseksi", FULL, WEEK, (8, 17), .80, (6, 28, 4), False, "K"),
    ("Anu Hakala", "leppavaara", "auto", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .90, None, False, "KL"),
    ("Janne Ojala", "tapiola", "julkinen", "", False, "toistaiseksi", 20.0, [1, 2, 3, 4], (8, 17), .70, (7, 19, 3), 8, "L"),
    ("Heidi Karjalainen", "matinkyla", "auto", "ikkunat", False, "6vk", FULL, WEEK, (8, 17), .65, None, False, "K"),
    ("Satu Väisänen", "espoon-keskus", "julkinen", "", False, "toistaiseksi", 15.0, WEEK, (8, 12), .80, (6, 14, 4), False, "K"),
    ("Elina Lehtonen", "myyrmaki", "julkinen", "", True, "toistaiseksi", 25.0, [1, 2, 3, 4], (8, 17), .75, (7, 12, 3), False, "K"),
    ("Hanna Toivonen", "tikkurila", "auto", "ikkunat", False, "toistaiseksi", FULL, WEEK, (8, 17), .95, (6, 21, 4), 9, "KL"),
]

# (viikonpäivä, aloitus min, kesto min)
DEMO_SLOT = (2, 8 * 60, 180)                 # ke 8–11
DEMO_FREE = {"Sari Laaksonen", "Laura Salminen", "Aleksi Mattila"}
BUSY_SLOTS = [DEMO_SLOT, (4, 14 * 60, 180)]  # muut ovat näissä varattuja A-viikoilla (vaiheet 0 ja 2)
SEED_DURATIONS = [120, 150, 180, 180]
# Aukkojen ennakoinnin esimerkit lähiviikoille: lomaviikko (viikkoa kalenterin alusta). Heidi Karjalaisen
# määräaikainen sopimus ("6vk") päättyy kuudennen viikon perjantaina.
NEAR_LEAVE = {"Outi Räsänen": 2}

ENV_CODES = {"K": "koti", "L": "liike", "KL": "koti,liike"}
COMPANIES = ["Mallitoimisto Oy", "Esimerkki Rakennus Oy", "Kuvitelma Konsultit Oy", "Testilä Tilitoimisto Oy",
             "Demola Design Oy", "Harjoitus Hammaslääkärit Oy", "Kokeilu Kiinteistöpalvelu Oy",
             "Keksitty Kauppa Oy", "Malliton Mainostoimisto Oy", "Esimerkkilän Lakitoimisto Oy"]

FIRST = ["Aino", "Eero", "Helmi", "Juho", "Kaisa", "Lauri", "Noora", "Otto", "Pinja", "Ilona", "Sami", "Tuula",
         "Veera", "Ville", "Elina", "Matti", "Anja", "Jussi", "Leena", "Hannu", "Marja", "Ilkka", "Satu", "Kari",
         "Paula", "Timo", "Minna", "Antti", "Eija", "Esa", "Pirjo", "Seppo", "Raija", "Heikki"]
LAST = ["Virtanen", "Korhonen", "Mäkelä", "Nieminen", "Laine", "Heikkilä", "Koskinen", "Järvinen", "Lehtonen",
        "Saarinen", "Salmela", "Heino", "Turunen", "Rantala", "Peltola", "Honkanen", "Vainio", "Aho",
        "Hämäläinen", "Leinonen", "Kettunen", "Ahonen", "Lindroos", "Kivelä"]
STREETS = ["Mallitie", "Kokeilukatu", "Esimerkkipolku", "Demokuja", "Testitie", "Harjoituskatu", "Kuvitelmantie"]


def add_months_end(d: date, months: int) -> date:
    """Kuukauden viimeinen päivä `months` kuukauden päästä (määräaikaisten päättymispäivä)."""
    y, m = d.year + (d.month - 1 + months) // 12, (d.month - 1 + months) % 12 + 1
    return date(y, m, monthrange(y, m)[1])


def first_of_month(d: date, months: int) -> date:
    y, m = d.year + (d.month - 1 + months) // 12, (d.month - 1 + months) % 12 + 1
    return date(y, m, 1)


def next_monday_on_or_after(d: date) -> date:
    return d + timedelta(days=(7 - d.weekday()) % 7)


def wipe(conn: sqlite3.Connection) -> None:
    for t in ("gap_actions", "substitutions", "booking_gaps", "bookings", "customers", "absences", "cleaners", "meta"):
        conn.execute(f"DELETE FROM {t}")


def seed(conn: sqlite3.Connection, today: date | None = None) -> dict:
    today = today or today_local()
    F = first_monday(today)
    rng = random.Random(20261201)
    # Palvelut ja yritysasiakkaat arvotaan omalla siemenellä, jotta kalenterien täyttö pysyy ennallaan.
    rng_service = random.Random(20261202)
    summer_year = today.year if today.month < 5 else today.year + 1
    winter_year = today.year + 1 if today.month >= 3 else today.year
    created = now_iso()

    conn.execute("BEGIN")
    try:
        wipe(conn)
        counts = {"cleaners": 0, "bookings": 0, "absences": 0}
        for (name, home, mode, skills, allergy, contract, hours, workdays, (h0, h1), fill, summer,
             winter, env) in PEOPLE:
            start = today - timedelta(days=rng.randint(200, 2400))
            end = None
            employment = "toistaiseksi"
            if contract == "3kk":
                employment, end = "maaraaikainen", add_months_end(today, 3)
            elif contract == "6kk":
                employment, end = "maaraaikainen", add_months_end(today, 6)
            elif contract == "6vk":   # määräaikainen päättyy lähiviikoilla (aukkojen ennakointi)
                employment, end = "maaraaikainen", F + timedelta(weeks=5, days=4)
            elif contract == "alkaa":
                start = first_of_month(today, 2)
            work_time = "kokoaikainen" if hours >= FULL else "osa-aikainen"
            cid = conn.execute(
                "INSERT INTO cleaners (name, home_area, travel_mode, skills, pet_allergy, employment, start_date,"
                " end_date, work_time, weekly_hours, workdays, day_start, day_end, version, work_env)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                (name, home, mode, skills, int(allergy), employment, start.isoformat(),
                 end.isoformat() if end else None, work_time, hours, ",".join(map(str, workdays)),
                 h0 * 60, h1 * 60, ENV_CODES[env])).lastrowid
            counts["cleaners"] += 1

            # poissaolot
            absences = []
            if summer:
                m, d, weeks = summer
                s = next_monday_on_or_after(date(summer_year, m, d))
                absences.append((s, s + timedelta(days=7 * weeks - 3), "vuosiloma"))
            if winter:   # hiihtolomaviikolla tai sitä seuraavalla
                wm = date.fromisocalendar(winter_year, winter, 1)
                absences.append((wm, wm + timedelta(days=4), "talviloma"))
            if name in NEAR_LEAVE:   # lomaviikko lähiviikoilla (aukkojen ennakointi), ei satunnainen
                lm = F + timedelta(weeks=NEAR_LEAVE[name])
                absences.append((lm, lm + timedelta(days=4), "loma"))
            for _ in range(rng.randint(0, 2)):   # yksittäiset vapaat: pitkä viikonloppu ma tai pe
                wk = F + timedelta(weeks=rng.randint(1, 48))
                day = wk + timedelta(days=rng.choice([0, 4]))
                absences.append((day, day, "vapaa"))
            for s, e, kind in absences:
                conn.execute("INSERT INTO absences (cleaner_id, start_date, end_date, kind) VALUES (?,?,?,?)",
                             (cid, s.isoformat(), e.isoformat(), kind))
                counts["absences"] += 1

            counts["bookings"] += _fill_calendar(conn, rng, cid, name, home, workdays, h0 * 60, h1 * 60, hours,
                                                 fill, F, start, created, rng_service, ENV_CODES[env])

        conn.execute("INSERT INTO meta (key, value) VALUES ('anchor', ?), ('seeded_on', ?)",
                     (F.isoformat(), today.isoformat()))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return counts


def _fill_calendar(conn, rng: random.Random, cid: int, name: str, home: str, workdays, day_start: int,
                   day_end: int, hours: float, fill: float, F: date, emp_start: date, created: str,
                   rng_service: random.Random, env: str) -> int:
    """Täyttää kalenterin 4 viikon kiertona: busy[(pv, vaihe)] = varatut aikavälit (min)."""
    busy: dict[tuple[int, int], list[tuple[int, int]]] = {(wd, p): [] for wd in workdays for p in range(4)}
    week_h = [0.0] * 4
    demo_free = name in DEMO_FREE
    dwd, ds, dd = DEMO_SLOT
    # Kokeilupolun kolmelle pidetään ke 8–11 vapaana A-viikoilla: mikään päällekkäinen ei käy.
    reserved = {(dwd, p): [(ds, ds + dd)] for p in (0, 2)} if demo_free else {}

    def cap(p: int) -> float:
        # vapaana pidettävän ajan tekijälle jätetään A-viikoille tilaa 3 h:n käynnille
        return hours - (3.0 if demo_free and p in (0, 2) else 0.0)

    def fits(wd: int, phases: set[int], start: int, dur: int) -> bool:
        return all(not any(config.overlaps(start, start + dur, a, b)
                           for a, b in busy[(wd, p)] + reserved.get((wd, p), []))
                   for p in phases)

    plans: list[tuple[int, int, int, int, int]] = []   # (pv, aloitus, väli, vaihe, kesto)

    def add(wd, start, step, phase, dur):
        phases = {p for p in range(4) if p % step == phase}
        for p in phases:
            busy[(wd, p)].append((start, start + dur))
            week_h[p] += dur / 60
        plans.append((wd, start, step, phase, dur))

    # Demon ajat varataan ensin: kaikilla on A-viikoilla (vaiheet 0 ja 2) toistuva asiakas
    # pe 14–17 ja ke 8–11. Poikkeuksena ke 8–11 ne kolme, joiden varassa kokeilupolku on.
    for wd, start, dur in BUSY_SLOTS:
        if wd in workdays and day_start <= start and start + dur <= day_end and fits(wd, {0, 2}, start, dur):
            add(wd, start, 2, 0, dur)

    goal = fill * hours
    for _ in range(600):
        if sum(week_h) / 4 >= goal or not workdays:
            break
        wd = rng.choice(workdays)
        dur = rng.choice(SEED_DURATIONS)
        starts = list(range(day_start, day_end - dur + 1, 60))
        if not starts:
            continue
        start = rng.choice(starts)
        step = rng.choices([1, 2, 4], weights=[25, 50, 25])[0]
        options = list(range(step))
        rng.shuffle(options)
        for phase in options:
            phases = {p for p in range(4) if p % step == phase}
            if not fits(wd, phases, start, dur):
                continue
            if any(week_h[p] + dur / 60 > cap(p) + 1e-9 for p in phases):
                continue
            add(wd, start, step, phase, dur)
            break

    n = 0
    for wd, start, step, phase, dur in plans:
        first = F + timedelta(days=wd + 7 * phase)
        # alkanut menneisyydessä; uudella tekijällä vasta työsuhteen alusta
        back = rng.randint(3, 60)
        first -= timedelta(weeks=step * back)
        while first < emp_start:
            first += timedelta(weeks=step)
        service = _service(rng_service, env)
        cust = _customer(conn, rng, home, created, rng_service if service == "toimistosiivous" else None)
        conn.execute(
            "INSERT INTO bookings (customer_id, cleaner_id, weekday, start_min, duration_min, step_weeks, first_date,"
            " end_date, created_at, source, service) VALUES (?,?,?,?,?,?,?,NULL,?,'seed',?)",
            (cust, cid, wd, start, dur, step, first.isoformat(), created, service))
        n += 1
    return n


def _service(rng_service: random.Random, env: str) -> str:
    """Esimerkkivarauksen palvelu tekijän työympäristön mukaan."""
    envs = env.split(",")
    if envs == ["liike"] or (len(envs) == 2 and rng_service.random() < .5):
        return "toimistosiivous"
    return "sosiaalipalvelu" if rng_service.random() < .15 else "kotisiivous"


def _customer(conn, rng: random.Random, area: str, created: str, company: random.Random | None = None) -> int:
    name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    addr = f"{rng.choice(STREETS)} {rng.randint(1, 40)}"
    phone = f"040 000 {rng.randint(1000, 9999)}"
    pets, windows = int(rng.random() < .3), int(rng.random() < .3)
    m2 = None
    if company is not None:          # yritysasiakas: kuvitteellinen yritys, ei lemmikkiä, neliöt
        name, pets, m2 = company.choice(COMPANIES), 0, company.choice([80, 120, 150, 220, 300, 450])
    return conn.execute(
        "INSERT INTO customers (name, area, address, phone, pets, windows, created_at, source, card_area_m2)"
        " VALUES (?,?,?,?,?,?,?,'seed',?)",
        (name, area, addr, phone, pets, windows, created, m2)).lastrowid


def ensure_fresh(conn: sqlite3.Connection, today: date | None = None) -> bool:
    """Luo datan, jos tietokanta on tyhjä.

    Jos `RESEED_WEEKLY=1`, data luodaan uudelleen myös silloin, kun kalenterin ensimmäinen
    viikko on vaihtunut (pitkään käynnissä oleva demo pysyy tuoreena, mutta tehdyt varaukset
    katoavat). Oletuksena tämä on pois päältä.
    """
    from .crm_db import get_meta, init
    init(conn)
    today = today or today_local()
    anchor = get_meta(conn, "anchor")
    if anchor is None or (config.RESEED_WEEKLY and anchor != first_monday(today).isoformat()):
        seed(conn, today)
        return True
    return False
