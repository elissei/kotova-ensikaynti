"""Toistuvien sarjojen törmäys ilman ylärajaa (app/recurrence.py)."""
from datetime import date, timedelta

from app.recurrence import Series, first_collision

W = date(2027, 1, 6)   # keskiviikko


def wk(n: int) -> date:
    return W + timedelta(weeks=n)


def test_a_and_b_weeks_never_collide():
    assert first_collision(Series(W, 2, None, 1), Series(wk(1), 2, None, 1)) is None


def test_later_starting_series_collides_when_it_starts():
    # Tammikuussa alkava (joka 2. vk) ja kesäkuussa alkava (joka 4. vk) samalla pariteetilla.
    assert first_collision(Series(W, 2, None, 1), Series(wk(22), 4, None, 1)) == wk(22)
    # Myös toisin päin ja eri rytmillä: viikoittainen sarja kohtaa kumman tahansa.
    assert first_collision(Series(wk(23), 1, None, 1), Series(W, 2, None, 1)) == wk(24)


def test_series_that_ends_before_the_other_starts_does_not_collide():
    assert first_collision(Series(W, 2, wk(20), 1), Series(wk(22), 2, None, 1)) is None
    assert first_collision(Series(W, 2, wk(22), 1), Series(wk(22), 2, None, 1)) == wk(22)


def test_different_cleaners_do_not_collide():
    assert first_collision(Series(W, 1, None, 1), Series(W, 1, None, 2)) is None


def test_first_common_visit_is_exception_but_later_one_collides():
    new = Series(W, 2, None, 1, gaps=frozenset({W, wk(2)}))       # kaksi ensimmäistä käyntiä avoimia
    assert first_collision(new, Series(W, 2, None, 1)) == wk(4)
    sub = Series(W, 2, None, 1, subs=((W, 9),))                     # ensimmäinen tuurattu
    assert first_collision(sub, Series(W, 4, None, 1)) == wk(4)


def test_substitution_frees_main_but_books_substitute():
    existing = Series(W, 2, None, 1, subs=((wk(4), 2),))           # tekijä 2 tuuraa vk 4
    assert first_collision(Series(wk(4), 1, wk(4), 1), existing) is None    # vakiotekijä on vapaa
    assert first_collision(Series(wk(4), 1, wk(4), 2), existing) == wk(4)   # tuuraaja on varattu


def test_open_visit_does_not_book_anyone():
    existing = Series(W, 2, None, 1, gaps=frozenset({wk(6)}))
    assert first_collision(Series(wk(6), 1, wk(6), 1), existing) is None
    assert first_collision(Series(wk(6), 1, wk(8), 1), existing) == wk(8)
