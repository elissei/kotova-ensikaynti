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
    day_start INTEGER NOT NULL, day_end INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS absences (
    id INTEGER PRIMARY KEY, cleaner_id INTEGER NOT NULL REFERENCES cleaners(id),
    start_date TEXT NOT NULL, end_date TEXT NOT NULL, kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, area TEXT NOT NULL, address TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '', pets INTEGER NOT NULL DEFAULT 0, windows INTEGER NOT NULL DEFAULT 0,
    card_goals TEXT NOT NULL DEFAULT '', card_specifics TEXT NOT NULL DEFAULT '',
    card_dont TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
    cleaner_id INTEGER NOT NULL REFERENCES cleaners(id), weekday INTEGER NOT NULL, block INTEGER NOT NULL,
    duration_min INTEGER NOT NULL, step_weeks INTEGER NOT NULL, first_date TEXT NOT NULL, end_date TEXT,
    created_at TEXT NOT NULL, source TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,                 -- sama avain → sama varaus (uudelleenyritys)
    main_start TEXT, main_contract_end TEXT,     -- vakiotekijän työsuhde varaushetkellä
    ack_start INTEGER NOT NULL DEFAULT 0,        -- vahvistettu: vakiotekijä aloittaa myöhemmin
    ack_contract INTEGER NOT NULL DEFAULT 0,     -- vahvistettu: määräaikainen päättyy kesken
    ack_uncovered INTEGER NOT NULL DEFAULT 0);   -- vahvistettu: käyntejä jää ilman tekijää
CREATE TABLE IF NOT EXISTS substitutions (
    id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL REFERENCES bookings(id),
    visit_date TEXT NOT NULL, cleaner_id INTEGER NOT NULL REFERENCES cleaners(id));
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


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or config.DB_PATH), check_same_thread=False, timeout=10,
                           isolation_level=None)  # autocommit; transaktiot avataan itse
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init(conn: sqlite3.Connection) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(bookings)")}
    if cols and "idempotency_key" not in cols:
        # vanhan demoversion tietokanta: luodaan alusta (vain demo, ei migraatioita)
        for t in ("substitutions", "booking_gaps", "bookings", "customers", "absences", "cleaners", "meta"):
            conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.executescript(SCHEMA)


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
