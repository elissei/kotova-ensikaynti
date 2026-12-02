"""Demo-CRM:n tietokanta (SQLite). Vain CRM-puoli (crm_api, crm_seed) käyttää tätä moduulia.

Komponentti ei tuo tätä moduulia, vaan lukee ja kirjoittaa tiedot rajapinnan kautta.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import config
from .clock import first_monday, now_iso, today_local  # noqa: F401

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cleaners (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, home_area TEXT NOT NULL, travel_mode TEXT NOT NULL,
    skills TEXT NOT NULL DEFAULT '', pet_allergy INTEGER NOT NULL DEFAULT 0,
    employment TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT,
    work_time TEXT NOT NULL, weekly_hours REAL NOT NULL, workdays TEXT NOT NULL,
    day_start INTEGER NOT NULL, day_end INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
    work_env TEXT NOT NULL DEFAULT 'koti');      -- sopimuksen työympäristöt: koti, liike tai koti,liike
CREATE TABLE IF NOT EXISTS absences (
    id INTEGER PRIMARY KEY, cleaner_id INTEGER NOT NULL REFERENCES cleaners(id),
    start_date TEXT NOT NULL, end_date TEXT NOT NULL, kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, area TEXT NOT NULL, address TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '', pets INTEGER NOT NULL DEFAULT 0, windows INTEGER NOT NULL DEFAULT 0,
    card_goals TEXT NOT NULL DEFAULT '', card_specifics TEXT NOT NULL DEFAULT '',
    card_dont TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, source TEXT NOT NULL,
    card_area_m2 INTEGER,                        -- liiketilan neliöt
    card_message TEXT NOT NULL DEFAULT '');      -- vapaa viesti tekijälle
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
    cleaner_id INTEGER NOT NULL REFERENCES cleaners(id), weekday INTEGER NOT NULL,
    start_min INTEGER NOT NULL,                  -- aloitus minuutteina keskiyöstä (esim. 480 = 8.00)
    duration_min INTEGER NOT NULL, step_weeks INTEGER NOT NULL, first_date TEXT NOT NULL, end_date TEXT,
    service TEXT NOT NULL DEFAULT 'kotisiivous', -- config.SERVICES
    created_at TEXT NOT NULL, source TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,                 -- sama avain → sama varaus (uudelleenyritys)
    main_start TEXT, main_contract_end TEXT,     -- vakiotekijän työsuhde varaushetkellä
    ack_start INTEGER NOT NULL DEFAULT 0,        -- vahvistettu: vakiotekijä aloittaa myöhemmin
    ack_contract INTEGER NOT NULL DEFAULT 0,     -- vahvistettu: määräaikainen päättyy kesken
    ack_uncovered INTEGER NOT NULL DEFAULT 0,    -- vahvistettu: käyntejä jää ilman tekijää
    status TEXT NOT NULL DEFAULT 'voimassa',     -- voimassa | peruttu (peruttua ei poisteta: historia säilyy)
    cancelled_at TEXT, cancel_reason TEXT,
    cancel_key TEXT,                             -- perumisen idempotenssiavain
    version INTEGER NOT NULL DEFAULT 1);         -- varauksen oma versio (perumisen versiotarkistus)
CREATE TABLE IF NOT EXISTS substitutions (
    id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL REFERENCES bookings(id),
    visit_date TEXT NOT NULL, cleaner_id INTEGER NOT NULL REFERENCES cleaners(id));
-- Aukkojen ennakoinnin kirjaukset (tuuraus tai avoin tehtävä): idempotenssiavain → tulos.
CREATE TABLE IF NOT EXISTS gap_actions (
    key TEXT PRIMARY KEY, booking_id INTEGER NOT NULL REFERENCES bookings(id), visit_date TEXT NOT NULL,
    cleaner_id INTEGER REFERENCES cleaners(id), created_at TEXT NOT NULL);
-- Käynnit, joilla vakiotekijä ei ole paikalla. covered_by NULL = avoin tehtävä toimistolle.
CREATE TABLE IF NOT EXISTS booking_gaps (
    id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL REFERENCES bookings(id),
    visit_date TEXT NOT NULL, reason_code TEXT NOT NULL, reason TEXT NOT NULL,
    covered_by INTEGER REFERENCES cleaners(id));
CREATE INDEX IF NOT EXISTS ix_bookings_cleaner ON bookings(cleaner_id);
CREATE INDEX IF NOT EXISTS ix_gaps_booking ON booking_gaps(booking_id);
-- Kalenterin versio kasvaa aina, kun tekijän poissaolot tai työsuhde muuttuvat,
-- kanavasta riippumatta (rajapinta, ERP:n oma käyttöliittymä, tuonti).
CREATE TRIGGER IF NOT EXISTS tr_abs_ins AFTER INSERT ON absences
    BEGIN UPDATE cleaners SET version = version + 1 WHERE id = NEW.cleaner_id; END;
CREATE TRIGGER IF NOT EXISTS tr_abs_upd AFTER UPDATE ON absences
    BEGIN UPDATE cleaners SET version = version + 1 WHERE id IN (OLD.cleaner_id, NEW.cleaner_id); END;
CREATE TRIGGER IF NOT EXISTS tr_abs_del AFTER DELETE ON absences
    BEGIN UPDATE cleaners SET version = version + 1 WHERE id = OLD.cleaner_id; END;
CREATE TRIGGER IF NOT EXISTS tr_employment AFTER UPDATE OF employment, start_date, end_date, workdays,
    day_start, day_end, weekly_hours ON cleaners
    BEGIN UPDATE cleaners SET version = version + 1 WHERE id = NEW.id; END;
CREATE INDEX IF NOT EXISTS ix_subs_booking ON substitutions(booking_id);
"""

# Tietomallin versio (PRAGMA user_version). Jos kanta on luotu vanhemmalla versiolla, se luodaan
# alusta ja demodata uudelleen (vain demo: ei migraatioita, Render luo datan joka käynnistyksellä).
SCHEMA_VERSION = 5
TABLES = ("gap_actions", "substitutions", "booking_gaps", "bookings", "customers", "absences", "cleaners", "meta")

SCHEMA_AFTER = """
CREATE UNIQUE INDEX IF NOT EXISTS ix_bookings_cancel_key ON bookings(cancel_key);
CREATE INDEX IF NOT EXISTS ix_bookings_day ON bookings(weekday, status);
-- Varauksen versio kasvaa, kun varaus, sen tuuraukset tai puuttuvat käynnit muuttuvat
-- (rajapinta, ERP:n oma käyttöliittymä, tuonti). Perumisen versiotarkistus nojaa tähän.
CREATE TRIGGER IF NOT EXISTS tr_booking_upd AFTER UPDATE OF cleaner_id, weekday, start_min, duration_min,
    step_weeks, first_date, end_date, status ON bookings
    BEGIN UPDATE bookings SET version = version + 1 WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS tr_sub_ins AFTER INSERT ON substitutions
    BEGIN UPDATE bookings SET version = version + 1 WHERE id = NEW.booking_id; END;
CREATE TRIGGER IF NOT EXISTS tr_sub_upd AFTER UPDATE ON substitutions
    BEGIN UPDATE bookings SET version = version + 1 WHERE id IN (OLD.booking_id, NEW.booking_id); END;
CREATE TRIGGER IF NOT EXISTS tr_sub_del AFTER DELETE ON substitutions
    BEGIN UPDATE bookings SET version = version + 1 WHERE id = OLD.booking_id; END;
CREATE TRIGGER IF NOT EXISTS tr_gap_upd AFTER UPDATE ON booking_gaps
    BEGIN UPDATE bookings SET version = version + 1 WHERE id IN (OLD.booking_id, NEW.booking_id); END;
CREATE TRIGGER IF NOT EXISTS tr_gap_del AFTER DELETE ON booking_gaps
    BEGIN UPDATE bookings SET version = version + 1 WHERE id = OLD.booking_id; END;
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or config.DB_PATH), check_same_thread=False, timeout=10,
                           isolation_level=None)  # autocommit; transaktiot avataan itse
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'bookings'").fetchone()
    if exists and version != SCHEMA_VERSION:
        for t in TABLES:   # taulun triggerit ja indeksit poistuvat taulun mukana
            conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.executescript(SCHEMA)
    conn.executescript(SCHEMA_AFTER)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def get_conn():
    """FastAPI-riippuvuus: yksi yhteys per pyyntö."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
