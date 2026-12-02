"""Arvioijan kokeilupolku (SUUNNITELMA.md, kohta 9) päästä päähän: varaus, peruminen ja aukot.

Data luodaan suhteessa päivään, ja Render luo sen uudelleen joka käynnistyksellä.
Siksi polku tarkistetaan usealla "tällä päivällä".
"""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.crm_db import connect, init
from app.crm_seed import seed
from app.main import app
from tests.conftest import AUTH, login, page_csrf

Q3 = {"alue": "ita-helsinki", "rytmi": "2", "vaihe": "0", "kesto": "180", "janne": "3"}
Q12 = {**Q3, "janne": "12"}


def cells(c, q):
    return {(x["weekday"], x["start"]): x for x in c.get("/api/kalenteri", params=q).json()["cells"]}


@pytest.mark.parametrize("offset", [0, 1, 7, 14, 30, 60])
def test_trail(offset):
    clock.override = date(2026, 12, 1) + timedelta(days=offset)
    conn = connect()
    init(conn)
    seed(conn)
    conn.close()
    try:
        with TestClient(app) as c:
            # 1. kirjautuminen ja Itä-Helsinki, 2 krt/kk, 3 kk
            login(c)
            tok = page_csrf(c)
            home = c.get("/").text                                   # nimi ja näkymien nimet yläpalkissa
            assert "<title>Uusi asiakkuus · Vuorovarmuus</title>" in home and "Vuorovarmuus" in home
            assert "Uusi asiakkuus" in home and "Tehdyt varaukset" in home and "Tulevat aukot" in home
            g3 = cells(c, Q3)
            st3 = [x["status"] for x in g3.values()]
            assert st3.count("green") >= 8 and "red" in st3

            # 2. 12 kk: kuva muuttuu, vihreää vähemmän ja keltaista enemmän (35 ruutua: 7 aloitusta × 5 pv)
            g12 = cells(c, Q12)
            st12 = [x["status"] for x in g12.values()]
            assert len(st12) == 35
            assert st12.count("green") <= st3.count("green") - 4 and st12.count("yellow") > st3.count("yellow")
            assert sum(1 for k in g3 if g3[k]["status"] != g12[k]["status"]) >= 6

            # 3. keltainen ruutu: paras tekijä on kesälomalla ja hänelle ehdotetaan tuuraajaa
            target = g12[(2, 480)]
            assert g3[(2, 480)]["status"] == "green" and target["status"] == "yellow" and target["count"] >= 2
            d = c.get("/api/ruutu", params={**Q12, "pv": 2, "alku": 480}).json()
            best = d["candidates"][0]
            assert best["name"] == "Sari Laaksonen" and target["count"] == 3
            holiday = [w for w in best["weeks"] if w["reason"] == "kesäloma"]
            assert holiday and all(w["sub"] for w in holiday)
            assert best["substitutes"]

            # 4. varaus: luku pienenee ja varaus näkyy CRM:ssä
            versions = {str(best["id"]): best["version"]}
            versions.update({str(s["cleaner_id"]): s["version"] for s in best["substitutes"]})
            r = c.post("/api/varaa", headers={"X-CSRF-Token": tok}, json={
                "query": Q12, "weekday": 2, "start": 480, "cleaner_id": best["id"], "versions": versions,
                "substitutions": [{"date": s["date"], "cleaner_id": s["cleaner_id"]} for s in best["substitutes"]],
                "customer": {"name": "Polku Testinen"}, "site_card": {"goals": "keittiö"}})
            assert r.status_code == 200, r.text
            assert cells(c, Q12)[(2, 480)]["count"] == 2
            crm = c.get(f"/crm/api/bookings/{r.json()['booking_id']}", headers=AUTH).json()
            assert crm["substitutions"] and len(crm["site_card"]["shared_with"]) >= 2

            # 5. punainen ruutu: syy ja lähin vihreä
            red = cells(c, Q3)[(4, 840)]
            assert red["status"] == "red" and red["reason"] == "soveltuvat tekijät varattu" and red["nearest"]
            rd = c.get("/api/ruutu", params={**Q3, "pv": 4, "alku": 840}).json()
            assert rd["reason_lines"]

            # 6. peruminen: varaus löytyy listasta, ja perumisen jälkeen luku palaa (2 → 3)
            assert f"/varaus/{crm['id']}" in c.get("/varaukset").text
            r = c.post(f"/api/varaus/{crm['id']}/peru", headers={"X-CSRF-Token": tok},
                       json={"version": crm["version"], "idempotency_key": f"polku-peru-{offset}"})
            assert r.status_code == 200, r.text
            assert cells(c, Q12)[(2, 480)]["count"] == 3

            # 7. aukot nykyisissä varauksissa: lähiviikkojen loma ja päättyvä sopimus, tuuraajan vahvistus
            page = c.get("/aukot").text
            assert "<h1>Tulevat aukot</h1>" in page and "<title>Tulevat aukot · Vuorovarmuus</title>" in page
            assert "poissaolo: loma" in page and "määräaikainen sopimus päättyy" in page
            m = re.search(r'data-booking="(\d+)" data-version="(\d+)"\s+data-date="([^"]+)" '
                          r'data-cleaner="(\d+)" data-cleaner-version="(\d+)"', page)
            b, v, day, sub, sv = m.groups()
            r = c.post("/api/aukot/vahvista", headers={"X-CSRF-Token": tok}, json={
                "booking_id": int(b), "booking_version": int(v), "date": day, "cleaner_id": int(sub),
                "cleaner_version": int(sv), "idempotency_key": f"polku-aukko-{offset}"})
            assert r.status_code == 200, r.text
    finally:
        clock.override = None
