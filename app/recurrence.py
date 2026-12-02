"""Toistuvien käyntisarjojen törmäys ilman ylärajaa. Puhdas funktio: ei tietokantaa eikä HTTP:tä.

Varaus jatkuu toistaiseksi, joten kahden sarjan päällekkäisyys ei voi riippua tarkistusjaksosta.
Rytmit ovat 1, 2 ja 4 viikkoa, joten yhteiset käyntipäivät toistuvat lcm(väli1, väli2) viikon
välein, jos sarjojen viikkoero on jaollinen syt(väli1, väli2):llä. Poikkeuksia (tuuraukset ja
avoimet käynnit) on äärellinen määrä, joten riittää käydä yhteiset päivät läpi viimeiseen
poikkeukseen asti ja yksi jakso sen yli.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import gcd


@dataclass(frozen=True)
class Series:
    """Yksi toistuva käyntisarja samalla viikonpäivällä ja ajalla."""
    first: date
    step_weeks: int
    end: date | None             # None = toistaiseksi
    main: int                    # vakiotekijä
    gaps: frozenset[date] = frozenset()                 # vakiotekijä ei tee käyntiä (tuurattu tai avoin)
    subs: tuple[tuple[date, int], ...] = field(default_factory=tuple)   # (päivä, tuuraaja)

    def occurs(self, d: date) -> bool:
        return (d >= self.first and (self.end is None or d <= self.end)
                and (d - self.first).days % (7 * self.step_weeks) == 0)

    def worker(self, d: date) -> int | None:
        """Kuka tekee käynnin päivänä d: tuuraaja, vakiotekijä tai ei kukaan (avoin käynti)."""
        for sd, cid in self.subs:
            if sd == d:
                return cid
        return None if d in self.gaps else self.main

    def exceptions(self) -> set[date]:
        return set(self.gaps) | {d for d, _ in self.subs}


def first_collision(a: Series, b: Series) -> date | None:
    """Ensimmäinen päivä, jona sama tekijä tekisi molempien sarjojen käynnin. Kutsujan vastuulla on
    tarkistaa, että sarjat ovat samalla viikonpäivällä ja niiden kellonajat menevät päällekkäin."""
    if a.first.weekday() != b.first.weekday():
        return None
    g = gcd(a.step_weeks, b.step_weeks)
    lcm_weeks = a.step_weeks * b.step_weeks // g
    if ((b.first - a.first).days // 7) % g:
        return None                                   # pariteetti ei koskaan kohtaa (esim. A- ja B-viikot)
    start = max(a.first, b.first)
    # a:n ensimmäinen käynti, joka on >= start
    d = a.first
    if d < start:
        k = -(-(start - d).days // (7 * a.step_weeks))
        d = a.first + timedelta(weeks=a.step_weeks * k)
    for _ in range(lcm_weeks // a.step_weeks + 1):     # ensimmäinen yhteinen käynti löytyy yhden lcm-jakson sisältä
        if b.occurs(d) or (b.end is not None and d > b.end):
            break
        d += timedelta(weeks=a.step_weeks)
    ends = [e for e in (a.end, b.end) if e is not None]
    exc = a.exceptions() | b.exceptions()
    bound = max(exc | {d}) + timedelta(weeks=lcm_weeks)   # viimeisen poikkeuksen jälkeen yksi kokonainen jakso
    if ends:
        bound = min([bound] + ends)
    while d <= bound:
        if a.occurs(d) and b.occurs(d):
            w = a.worker(d)
            if w is not None and w == b.worker(d):
                return d
        d += timedelta(weeks=lcm_weeks)
    return None
