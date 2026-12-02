"""Komponentin virhepolut: CRM:n katkokset, uudelleenyritys, 409 ja syötteiden tarkistus."""
import httpx

from app import adapter, config
from app.main import app
from tests.conftest import AUTH, login, page_csrf

Q12 = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "12"}


class FailingTransport(httpx.AsyncBaseTransport):
    """Simuloi verkkovirheen. `lose_post_response`: kutsu menee perille, mutta vastaus katoaa."""

    def __init__(self, error=None, lose_post_responses=0):
        self.inner = httpx.ASGITransport(app=app)
        self.error = error
        self.lose = lose_post_responses
        self.posts = 0

    async def handle_async_request(self, request):
        if self.error is not None:
            raise self.error("simuloitu virhe", request=request)
        resp = await self.inner.handle_async_request(request)
        if request.method == "POST":
            self.posts += 1
            if self.lose > 0:
                self.lose -= 1
                await resp.aread()
                raise httpx.ReadTimeout("vastaus katosi", request=request)
        return resp


def _cell(client, wd=2, st=480, q=Q12):
    return client.get("/api/ruutu", params={**q, "pv": wd, "alku": st}).json()


def _body(cell, cand, subs=True, **extra):
    versions = {str(cand["id"]): cand["version"]}
    chosen = cand["substitutes"] if subs else []
    versions.update({str(s["cleaner_id"]): s["version"] for s in chosen})
    return {"query": Q12, "weekday": cell["cell"]["weekday"], "start": cell["cell"]["start"],
            "cleaner_id": cand["id"], "versions": versions,
            "substitutions": [{"date": s["date"], "cleaner_id": s["cleaner_id"]} for s in chosen],
            "customer": {"name": "Virhe Testinen"}, **extra}


def _count(client, name="Virhe Testinen"):
    bs = client.get("/crm/api/bookings", headers=AUTH).json()["bookings"]
    return sum(1 for b in bs if b["customer_name"] == name)


def test_crm_timeout_and_connection_error_give_503(client):
    login(client)
    for err in (httpx.ConnectTimeout, httpx.ConnectError):
        app.state.crm_transport = FailingTransport(error=err)
        r = client.get("/api/kalenteri", params=Q12)
        assert r.status_code == 503 and "CRM ei vastaa" in r.json()["error"]
        assert client.get("/api/ruutu", params={**Q12, "pv": 2, "alku": 480}).status_code == 503
    app.state.crm_transport = None


def test_lost_response_is_retried_with_same_key_without_duplicate(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client)
    best = cell["candidates"][0]
    t = FailingTransport(lose_post_responses=1)
    app.state.crm_transport = t
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok},
                    json=_body(cell, best, idempotency_key="lomake-retry-1"))
    app.state.crm_transport = None
    assert r.status_code == 200, r.text
    assert t.posts == 2 and r.json()["replayed"]          # adapteri yritti uudelleen, CRM palautti saman
    assert _count(client) == 1


def test_user_retry_after_503_does_not_duplicate(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client)
    best = cell["candidates"][0]
    body = _body(cell, best, idempotency_key="lomake-retry-2")
    app.state.crm_transport = FailingTransport(lose_post_responses=2)   # molemmat yritykset "epäonnistuvat"
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=body)
    app.state.crm_transport = None
    assert r.status_code == 503 and r.json()["retry"]
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=body)   # käyttäjä painaa uudelleen
    assert r.status_code == 200 and r.json()["replayed"]
    assert _count(client) == 1


def test_conflict_then_refetch_gives_new_versions(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client)
    best = cell["candidates"][0]
    # Toinen järjestelmä kirjaa poissaolon kaukana tulevaisuudessa → versio kasvaa.
    r = client.post("/crm/api/absences", headers=AUTH,
                    json={"cleaner_id": best["id"], "start": "2031-03-03", "end": "2031-03-03", "kind": "vapaa"})
    assert r.status_code == 201
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=_body(cell, best))
    assert r.status_code == 409 and best["name"] in r.json()["changed"]
    fresh = _cell(client)
    again = next(c for c in fresh["candidates"] if c["id"] == best["id"])
    assert again["version"] > best["version"]
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=_body(fresh, again))
    assert r.status_code == 200, r.text


def test_substitute_validation_rejections(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client)
    sari = cell["candidates"][0]
    summer = next(w for w in sari["weeks"] if not w["ok"])["date"]
    present = sari["weeks"][0]["date"]
    ppl = {c["name"]: c for c in client.get("/crm/api/cleaners", headers=AUTH).json()["cleaners"]}
    mikko, laura = ppl["Mikko Heinonen"], ppl["Laura Salminen"]

    def post(subs, extra_versions):
        b = _body(cell, sari, subs=False, acknowledge_uncovered=True)
        b["substitutions"] = subs
        b["versions"].update(extra_versions)
        return client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=b)

    lv = {str(laura["id"]): laura["version"]}
    r = post([{"date": present, "cleaner_id": laura["id"]}], lv)
    assert r.status_code == 422 and "vakiotekijä on paikalla" in r.json()["error"]
    r = post([{"date": summer, "cleaner_id": mikko["id"]}], {str(mikko["id"]): mikko["version"]})
    assert r.status_code == 422 and "ei pääse" in r.json()["error"]          # sopimus päättynyt kesällä
    r = post([{"date": summer, "cleaner_id": laura["id"]}] * 2, lv)
    assert r.status_code == 422 and "kaksi tuuraajaa" in r.json()["error"]
    r = post([{"date": summer, "cleaner_id": 9999}], {"9999": 1})
    assert r.status_code == 422 and "Tuntematon" in r.json()["error"]
    assert _count(client) == 0


def test_uncovered_visits_need_confirmation_and_become_open_tasks(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client)
    sari = cell["candidates"][0]
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=_body(cell, sari, subs=False))
    assert r.status_code == 422 and "ilman tekijää" in r.json()["error"]
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok},
                    json=_body(cell, sari, subs=False, acknowledge_uncovered=True))
    assert r.status_code == 200 and "avoimina tehtävinä" in r.json()["message"]
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert len(b["open_tasks"]) == sari["missing"] and all(t["reason"] == "kesäloma" for t in b["open_tasks"])
    assert b["acknowledged"]["uncovered_visits"]
    page = client.get(r.json()["url"]).text
    assert "Avoimet tehtävät" in page and "tekijä sovitaan erikseen" in page


def test_late_starter_needs_start_confirmation(client):
    login(client)
    tok = page_csrf(client)
    cell = _cell(client)
    aleksi = next(c for c in cell["candidates"] if c["start_warning"])
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok}, json=_body(cell, aleksi, acknowledge_uncovered=True))
    assert r.status_code == 422 and "aloittaa myöhemmin" in r.json()["error"]
    r = client.post("/api/varaa", headers={"X-CSRF-Token": tok},
                    json=_body(cell, aleksi, acknowledge_uncovered=True, acknowledge_start=True))
    assert r.status_code == 200, r.text
    b = client.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
    assert b["acknowledged"]["late_start"] and b["main_employment"]["start"] > b["first_date"]


def test_malformed_input_gives_400_and_long_text_422(client):
    login(client)
    tok = page_csrf(client)
    h = {"X-CSRF-Token": tok}
    assert client.post("/api/varaa", headers=h, content=b"not json").status_code == 400
    assert client.post("/api/varaa", headers=h, json=[1, 2]).status_code == 400
    assert client.post("/api/varaa", headers=h, json={"weekday": 2, "start": 480, "cleaner_id": 1,
                                                      "customer": "merkkijono"}).status_code == 400
    cell = _cell(client)
    body = _body(cell, cell["candidates"][0])
    body["customer"]["name"] = "x" * 200
    r = client.post("/api/varaa", headers=h, json=body)
    assert r.status_code == 422 and "Asiakkaan nimi" in r.json()["error"]


def test_crm_validation_error_is_translated():
    detail = [{"type": "string_too_long", "loc": ["body", "customer", "name"], "ctx": {"max_length": 120}},
              {"type": "missing", "loc": ["body", "site_card", "goals"]}]
    text = adapter.friendly_detail(detail)
    assert text == "Tarkista tiedot: asiakkaan nimi on liian pitkä (enintään 120 merkkiä), tavoitteet puuttuu."


def test_for_app_uses_crm_base_url_when_set(monkeypatch):
    monkeypatch.setattr(config, "CRM_BASE_URL", "https://erp.example.fi")
    monkeypatch.setattr(config, "CRM_API_TOKEN", "erp-avain")
    c = adapter.CrmClient.for_app(app)
    assert c._base_url == "https://erp.example.fi" and c._transport is None and c._token == "erp-avain"
    monkeypatch.setattr(config, "CRM_BASE_URL", "")
    assert isinstance(adapter.CrmClient.for_app(app)._transport, httpx.ASGITransport)


def test_login_attempts_are_limited(client):
    for _ in range(config.LOGIN_MAX_FAILURES):
        assert "Väärä tunnus" in login(client, password="väärin").text
    r = login(client)          # oikea salasana, mutta liian monta yritystä
    assert "Liian monta" in r.text


def test_login_limiter_ignores_spoofed_forwarded_for(client):
    for i in range(config.LOGIN_MAX_FAILURES):
        client.headers["X-Forwarded-For"] = f"10.0.0.{i}, 203.0.113.7"   # alku vaihtuu, välityspalvelimen osa ei
        login(client, password="väärin")
    client.headers["X-Forwarded-For"] = "10.9.9.9, 203.0.113.7"
    assert "Liian monta" in login(client).text
    del client.headers["X-Forwarded-For"]
