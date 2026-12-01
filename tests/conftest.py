import os
import sys
import tempfile
from pathlib import Path

# Testit käyttävät omaa tietokantaa ja omia avaimia. Asetetaan ennen sovelluksen tuontia.
_tmp = Path(tempfile.mkdtemp(prefix="ensikaynti-test-"))
os.environ["ENSIKAYNTI_DB"] = str(_tmp / "test.db")
os.environ["DEMO_PASSWORD"] = "testisalasana"
os.environ["CRM_API_TOKEN"] = "testitoken"
os.environ.pop("CRM_BASE_URL", None)
os.environ.pop("RESEED_ON_START", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import re  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clock  # noqa: E402
from app.crm_db import connect, init  # noqa: E402
from app.crm_seed import seed  # noqa: E402
from app import web  # noqa: E402
from app.main import app  # noqa: E402

AUTH = {"Authorization": "Bearer testitoken"}


@pytest.fixture
def client():
    """Sovellus tuoreella esimerkkidatalla."""
    clock.override = None
    web._failures.clear()
    app.state.crm_transport = None
    conn = connect()
    init(conn)
    seed(conn)
    conn.close()
    with TestClient(app) as c:
        yield c
    clock.override = None


def login(c: TestClient, password: str = "testisalasana", user: str = "demo"):
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)
    return c.post("/login", data={"csrf": tok, "username": user, "password": password})


def page_csrf(c: TestClient) -> str:
    return re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").text).group(1)


@pytest.fixture(autouse=True)
def _reset_shared_state():
    """Kirjautumisrajoitin ja simuloitu CRM-yhteys ovat prosessin yhteistä tilaa."""
    web._failures.clear()
    app.state.crm_transport = None
    yield
    web._failures.clear()
    app.state.crm_transport = None
