"""Sovellus: demo-CRM (`/crm/api`) ja ensikäynnin komponentti (`/`) samassa palvelussa."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import config, crm_api, web
from .crm_db import connect, init
from .crm_seed import ensure_fresh, seed

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # sisäiset CRM-kutsut eivät täytä lokia


@asynccontextmanager
async def lifespan(_app: FastAPI):
    conn = connect()
    try:
        init(conn)
        if config.RESEED_ON_START:
            seed(conn)
        else:
            ensure_fresh(conn)
    finally:
        conn.close()
    if config.GENERATED_PASSWORD:
        # Vain paikalliseen kehitykseen: tuotannossa DEMO_PASSWORD asetetaan aina.
        config.log.warning("DEMO_PASSWORD puuttuu. Tämän käynnistyksen kertakäyttöinen salasana "
                           "tunnukselle '%s': %s", config.DEMO_USER, config.DEMO_PASSWORD)
    yield


# Rajapintakuvausta ei julkaista (CRM:n rajapinta on dokumentoitu README:ssä).
app = FastAPI(title="Ensikäynnin kalenteri", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.state.crm_transport = None
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, same_site="lax", max_age=60 * 60 * 8,
                   https_only=config.HTTPS_ONLY)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(crm_api.router)
app.include_router(web.router)
