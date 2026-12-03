"""Demon asetukset ja säädettävät luvut yhdessä paikassa.

Kaikki luvut ovat kuvitteellisia arvioita. Oikeassa käytössä alueet ja matka-ajat tulisivat
ERP:stä ja reitityspalvelusta, ja painot säädettäisiin käyttäjien palautteen perusteella.
"""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

log = logging.getLogger("ensikaynti")

TZ = "Europe/Helsinki"
BASE_DIR = Path(__file__).resolve().parent.parent

# ------------------------------------------------------------------ salaisuudet
# Salasanaa ei kovakoodata. Jos muuttujaa ei ole asetettu, prosessi arpoo kertakäyttöisen
# salasanan ja kirjoittaa sen lokiin (paikallinen kehitys). Renderissä arvo annetaan hallintapaneelissa.
DEMO_USER = "demo"
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD") or ""
if not DEMO_PASSWORD:
    DEMO_PASSWORD = secrets.token_urlsafe(9)
    GENERATED_PASSWORD = True
else:
    GENERATED_PASSWORD = False

SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_urlsafe(32)
# Demo-CRM:n rajapinnan avain. Komponentti käyttää samaa avainta (oikeassa käytössä
# integraatiotunnus, joka annetaan komponentille ympäristömuuttujana).
CRM_API_TOKEN = os.environ.get("CRM_API_TOKEN") or secrets.token_urlsafe(24)
# Tyhjä = CRM on samassa prosessissa (httpx + ASGITransport). Muuten esim. https://crm.example.fi
CRM_BASE_URL = os.environ.get("CRM_BASE_URL", "")

DB_PATH = Path(os.environ.get("ENSIKAYNTI_DB", str(BASE_DIR / "ensikaynti.db")))
RESEED_ON_START = os.environ.get("RESEED_ON_START", "0") == "1"
# Oletuksena pois: data luodaan uudelleen viikon vaihtuessa vain, jos tämä on asetettu.
RESEED_WEEKLY = os.environ.get("RESEED_WEEKLY", "0") == "1"
# Istuntoevästeen Secure-lippu: päällä Renderissä (RENDER-muuttuja) tai kun HTTPS_ONLY=1.
HTTPS_ONLY = os.environ.get("HTTPS_ONLY", "1" if os.environ.get("RENDER") else "0") == "1"
# Kirjautumisyritysten rajoitus: epäonnistuneita yrityksiä per IP-osoite aikaikkunassa.
LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_S = 10 * 60

# ------------------------------------------------------------------ alueet
# avain: (nimi, kaupunki, leveys, pituus). Likimääräiset keskipisteet.
AREAS: dict[str, tuple[str, str, float, float]] = {
    "keskusta": ("Keskusta", "Helsinki", 60.1686, 24.9416),
    "kallio": ("Kallio–Vallila", "Helsinki", 60.1880, 24.9530),
    "lansi-helsinki": ("Munkkiniemi–Pitäjänmäki", "Helsinki", 60.2050, 24.8700),
    "pohjois-helsinki": ("Malmi–Pukinmäki", "Helsinki", 60.2510, 25.0110),
    "ita-helsinki": ("Itä-Helsinki (Itäkeskus–Herttoniemi)", "Helsinki", 60.2050, 25.0650),
    "vuosaari": ("Vuosaari", "Helsinki", 60.2090, 25.1440),
    "leppavaara": ("Leppävaara", "Espoo", 60.2190, 24.8130),
    "tapiola": ("Tapiola–Otaniemi", "Espoo", 60.1760, 24.8050),
    "matinkyla": ("Matinkylä–Olari", "Espoo", 60.1590, 24.7390),
    "espoon-keskus": ("Espoon keskus", "Espoo", 60.2050, 24.6560),
    "nuuksio": ("Nuuksio–Vanha-Nuuksio", "Espoo", 60.3080, 24.5650),
    "myyrmaki": ("Myyrmäki", "Vantaa", 60.2610, 24.8540),
    "tikkurila": ("Tikkurila", "Vantaa", 60.2925, 25.0440),
    "koivukyla": ("Koivukylä–Hakunila", "Vantaa", 60.3050, 25.0900),
}
DEFAULT_AREA = "ita-helsinki"

# Kulkutapa: kiinteä aika (pysäköinti / pysäkille) + minuuttia per tieverkon km.
TRAVEL = {
    "auto": {"label": "auto", "overhead_min": 8, "min_per_km": 1.5},
    "julkinen": {"label": "julkiset", "overhead_min": 12, "min_per_km": 2.2},
}
ROAD_FACTOR = 1.25          # linnuntie → tieverkko
MAX_TRAVEL_MIN = 35         # pidempää kotimatkaa ei tarjota vakiopaikaksi

# ------------------------------------------------------------------ kalenteri
WEEKDAYS = ["ma", "ti", "ke", "to", "pe"]
WEEKDAY_NAMES = ["maanantai", "tiistai", "keskiviikko", "torstai", "perjantai"]
# Aloitusajat tasatunnein. Käynti mahtuu riville, jos aloitus + kesto ≤ päivän loppu.
# (CRM hyväksyy minkä tahansa 15 minuutin aloituksen; komponentti tarjoaa demossa vain tasatunnit.)
DAY_START_MIN = 8 * 60
DAY_END_MIN = 17 * 60
START_STEP_MIN = 60
# Lyhyet käynnit yksiöihin ja studioihin, 4 h isompiin koteihin.
DURATIONS = [60, 90, 120, 150, 180, 240]
DEFAULT_DURATION = 180
# Ilmainen arviointikäynti ennen toistuvaa sarjaa: 1 h, samana viikonpäivänä ja kellonaikana viikkoa ennen.
ASSESSMENT_MIN = 60
# tarkistusjakso kk → viikkoja (varaus jatkuu toistaiseksi; saatavuus tarkistetaan tälle jaksolle)
HORIZONS = {1: 4, 3: 13, 6: 26, 12: 52}
DEFAULT_HORIZON = 3
# rytmin koodi → käyntiväli viikkoina: 4 = viikoittain, 2 = joka 2. viikko, 1 = joka 4. viikko
# ("1 krt/kk" on siis joka neljäs viikko eli 13 käyntiä vuodessa, ei 12)
RHYTHMS = {1: 4, 2: 2, 4: 1}
DEFAULT_RHYTHM = 2

# Keltainen vaatii vähintään tämän kattavuuden. Pienempi lasketaan punaiseksi
# (esim. määräaikainen päättyy alkupuolella jaksoa, eikä paikkaa kannata luvata).
MIN_PARTIAL_COVERAGE = 0.6

# ------------------------------------------------------------------ pisteytys
SCORE = {
    "per_km": -1.5,             # kilometrikorvaus ja matka-aika
    "per_deficit_hour": 2.0,    # tuntivajeen täyttyminen (enintään käynnin kesto)
    "coverage": 40.0,           # × ajallisesti painotettu kattavuus 0..1 (ks. COVERAGE_TIME_WEIGHT)
    "permanent": 10.0,          # toistaiseksi voimassa oleva sopimus
    "first_visit_missing": -15.0,  # vakiotekijä ei pääse jakson ensimmäiselle käynnille
}
# Lupaus "aina sama tekijä" tarkoittaa, että asiakas tapaa vakiotekijän heti alussa. Siksi
# jakson alun käynnit painavat kattavuudessa enemmän kuin loppupään käynnit.
# Käynnin paino = 1 + (early_weight - 1) × 0.5 ** (viikkoja jakson alusta / half_life_weeks)
# → ensimmäinen viikko 3, viikko 8 noin 2, puolen vuoden päässä noin 1.
COVERAGE_TIME_WEIGHT = {"early_weight": 3.0, "half_life_weeks": 8.0}
# Tuuraajan valinnassa sama henkilö kaikille puuttuville viikoille on arvokas (asiakas tutustuu yhteen).
SUB_SCORE = {"per_km": -1.5, "per_week_covered": 8.0}

SKILL_LABELS = {"ikkunat": "ikkunanpesu"}

# ------------------------------------------------------------------ palvelut ja työympäristö
# Palvelut Kotovan sivuston palvelulistan mukaan. Demo varaa toistuvia käyntejä, joten
# kertaluonteiset palvelut näytetään valikossa harmaina (rajaus, ks. README).
# env = työympäristö, joka tekijän sopimukseen pitää kuulua. Työympäristöt ovat käyttäjän
# oletus demoa varten, eivät Kotovan tieto.
SERVICES: dict[str, dict] = {
    "kotisiivous": {"label": "Säännöllinen kotisiivous (ylläpitosiivous)", "short": "kotisiivous",
                    "recurring": True, "env": "koti"},
    "sosiaalipalvelu": {"label": "Sosiaalipalvelusiivous", "short": "sosiaalipalvelusiivous",
                        "recurring": True, "env": "koti"},
    "toimistosiivous": {"label": "Toimistosiivous (yritykset)", "short": "toimistosiivous",
                        "recurring": True, "env": "liike"},
    "kertasiivous": {"label": "Kertasiivous", "short": "kertasiivous", "recurring": False, "env": "koti"},
    "muuttosiivous": {"label": "Muuttosiivous", "short": "muuttosiivous", "recurring": False, "env": "koti"},
    "ikkunanpesu": {"label": "Ikkunanpesu", "short": "ikkunanpesu", "recurring": False, "env": "koti"},
}
DEFAULT_SERVICE = "kotisiivous"
ENVIRONMENTS = {"koti": "kotitaloudet", "liike": "liike- ja toimitilat"}
MAX_AREA_M2 = 100_000


def recurring_service(code: str | None) -> str:
    """Palvelukoodi, jonka voi varata toistuvana. Tuntematon tai kertaluonteinen → oletuspalvelu."""
    return code if code in SERVICES and SERVICES[code]["recurring"] else DEFAULT_SERVICE


# ------------------------------------------------------------------ ajat

def start_rows(duration_min: int) -> list[int]:
    """Kalenterin rivit: tasatuntiset aloitukset, joista käynti ehtii loppuun päivän aikana."""
    return list(range(DAY_START_MIN, DAY_END_MIN - duration_min + 1, START_STEP_MIN))


def fmt_time(minutes: int) -> str:
    """480 → "8", 630 → "10.30" (suomalainen kellonaika)."""
    h, m = divmod(minutes, 60)
    return f"{h}" if m == 0 else f"{h}.{m:02d}"


def fmt_hours(minutes: int) -> str:
    """90 → "1,5 h", 240 → "4 h"."""
    return f"{minutes / 60:g}".replace(".", ",") + " h"


def time_range(start_min: int, duration_min: int) -> str:
    return f"{fmt_time(start_min)}–{fmt_time(start_min + duration_min)}"


def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """Kaksi käyntiä menee päällekkäin, jos aikavälit leikkaavat (loppu = seuraavan alku sallitaan)."""
    return a_start < b_end and b_start < a_end
