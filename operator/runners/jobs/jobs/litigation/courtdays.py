"""`courtdays`: California court days, for a discovery response's due date.

A court day is a weekday that is not a judicial holiday. The judicial holidays
are those of Code of Civil Procedure section 135, which takes every full-day
holiday of Government Code section 6700: New Year's Day, Martin Luther King Jr.
Day, Lincoln Day, Washington Day, Cesar Chavez Day, Memorial Day, Juneteenth,
Independence Day, Labor Day, Native American Day, Veterans Day, Thanksgiving and
the day after, and Christmas (Columbus Day is not one: CCP 135 excludes it). A
holiday on a Sunday is observed the Monday after, one on a Saturday the Friday
before (California Rules of Court, rule 1.11).

The last day of a period that falls on a weekend or holiday moves to the next
court day (CCP 12a). A court's own closure days are not known here; a firm that
needs them sees the due date's source and checks it.
"""

from __future__ import annotations

import datetime as dt
import functools

_MON, _THU, _FRI, _SAT, _SUN = 0, 3, 4, 5, 6


def _nth(year: int, month: int, weekday: int, n: int) -> dt.date:
    """The ``n``th ``weekday`` of the month (n = -1: the last)."""
    if n < 0:
        last = (dt.date(year + (month == 12), month % 12 + 1, 1)) - dt.timedelta(days=1)
        return last - dt.timedelta(days=(last.weekday() - weekday) % 7)
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _observed(d: dt.date) -> dt.date:
    if d.weekday() == _SUN:
        return d + dt.timedelta(days=1)
    if d.weekday() == _SAT:
        return d - dt.timedelta(days=1)
    return d


@functools.lru_cache(maxsize=None)
def holidays(year: int) -> frozenset[dt.date]:
    """The judicial holidays observed in ``year`` (a Saturday New Year's Day
    of the next year is observed on this year's December 31)."""
    out = set()
    for y in (year, year + 1):
        fixed = [dt.date(y, 1, 1), dt.date(y, 2, 12), dt.date(y, 3, 31), dt.date(y, 6, 19)]
        fixed += [dt.date(y, 7, 4), dt.date(y, 11, 11), dt.date(y, 12, 25)]
        out |= {_observed(d) for d in fixed}
        thanksgiving = _nth(y, 11, _THU, 4)
        out |= {_nth(y, 1, _MON, 3), _nth(y, 2, _MON, 3), _nth(y, 5, _MON, -1), _nth(y, 9, _MON, 1)}
        out |= {_nth(y, 9, _FRI, 4), thanksgiving, thanksgiving + dt.timedelta(days=1)}
    return frozenset(d for d in out if d.year == year)


def is_court_day(d: dt.date) -> bool:
    return d.weekday() < _SAT and d not in holidays(d.year)


def roll_forward(d: dt.date) -> dt.date:
    """``d``, or the next court day when ``d`` is not one (CCP 12a)."""
    while not is_court_day(d):
        d += dt.timedelta(days=1)
    return d


def add_court_days(d: dt.date, n: int) -> dt.date:
    """The ``n``th court day after ``d``."""
    for _ in range(n):
        d += dt.timedelta(days=1)
        while not is_court_day(d):
            d += dt.timedelta(days=1)
    return d
