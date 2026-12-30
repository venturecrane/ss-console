"""`courtdays`: California court days, for a discovery response's due date.

From the statute text as leginfo.legislature.ca.gov shows it (read 2026-12-03):

* CCP 2016.060 (the Discovery Act): "When the last day to perform or complete
  any act provided for in this title falls on a Saturday, Sunday, or holiday as
  specified in Section 10, the time limit is extended until the next court day
  closer to the trial date." A response is due after service, so "closer to
  the trial date" is the next court day after (``roll_forward``).
* CCP 10: the holidays of this code are "every Sunday and any other days that
  are specified or provided for as judicial holidays in Section 135." So the
  Discovery Act's holidays ARE the judicial holidays: one list serves both the
  roll and the court days e-service adds (CCP 1010.6(a)(3)(B)).
* CCP 135 (as amended effective 2026-01-01): every full-day holiday of
  Government Code section 6700, and Thanksgiving, EXCEPT Lunar New Year,
  Diwali, Genocide Remembrance Day, Admission Day (September 9) and Columbus
  Day (second Monday in October); every Saturday and the day after
  Thanksgiving are judicial holidays. Gov 6700's full days: January 1, the
  third Monday in January, February 12 (Lincoln Day), the third Monday in
  February, March 31 (April 10 from 2027), the last Monday in May, June 19 (Juneteenth), July 4,
  the first Monday in September, the fourth Friday in September (Native
  American Day), November 11, December 25 (Good Friday is noon to 3, not a
  full day).
* The years each changed (the chaptered bills on leginfo):
  Juneteenth was added to Gov 6700 by AB 1655 (2021-22 session, chaptered
  2022-09-29, no urgency clause), in effect 2023-01-01: a judicial holiday
  from 2023 on. AB 855 (2021-22 session, chaptered 2021-09-24), in effect
  2022-01-01, took Native American Day off CCP 135's exclusions and put
  Columbus Day on them: before 2022 Columbus Day was a judicial holiday and
  Native American Day was not.
  Farmworkers Day (Cesar Chavez Day until 2026) is March 31 through 2026 and
  April 10 from 2027: the courts' own list has it on Tuesday, March 31, 2026 and
  Friday, April 9, 2027 (https://courts.ca.gov/about/court-holidays, read
  2026-12-29; SB 1394, Stats. 2026, ch. 708, as a secondary source names it).
* CCP 135: "If a judicial holiday falls on a Saturday or a Sunday, the Judicial
  Council may designate an alternative day." It has: California Rules of
  Court, rule 1.11 (amended and renumbered effective 2007-01-01;
  https://courts.ca.gov/cms/rules/index/one/rule1_11): "When a judicial
  holiday specified by Code of Civil Procedure section 135 falls on a
  Saturday, the courts must observe the holiday on the preceding Friday. When
  [it] falls on a Sunday, the courts must observe the holiday on the following
  Monday." So the observed day moves by that rule (``_observed``).

A court's own closure days are not known here; a firm that needs them sees
the due date's source and checks it.
"""

from __future__ import annotations

import datetime as dt
import functools

_MON, _THU, _FRI, _SAT, _SUN = 0, 3, 4, 5, 6
#: The first year June 19 is a judicial holiday (AB 1655, in effect 2023-01-01;
#: https://leginfo.legislature.ca.gov/faces/billTextClient.xhtml?bill_id=202120220AB1655).
JUNETEENTH_FROM = 2023
#: The first year Native American Day is a judicial holiday and Columbus Day is
#: not (AB 855, in effect 2022-01-01;
#: https://leginfo.legislature.ca.gov/faces/billTextClient.xhtml?bill_id=202120220AB855).
NATIVE_AMERICAN_DAY_FROM = 2022
#: The first year Farmworkers Day is April 10, not March 31 (the docstring).
FARMWORKERS_DAY_MOVED = 2027
#: When this list and ``respdue.py``'s rules are next to be held against the law. By then the year's bills are signed,
#: and due dates are about to fall in the next year. Session start shows it once past (.claude/hooks/lib/sos-brief.mjs);
#: whoever checks them moves it on a year.
LAW_CHECK_DUE = "2027-11-01"
#: The rule a discovery deadline's last day is rolled by.
ROLL_RULE = "CCP 2016.060"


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
    # The list: Gov 6700 less CCP 135's exclusions, as the docstring sets out
    # (https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=GOV&sectionNum=6700,
    # https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CCP&sectionNum=135).
    out = set()
    for y in (year, year + 1):
        fixed = [dt.date(y, 1, 1), dt.date(y, 2, 12), dt.date(y, 7, 4)]
        fixed.append(dt.date(y, 4, 10) if y >= FARMWORKERS_DAY_MOVED else dt.date(y, 3, 31))
        fixed += [dt.date(y, 11, 11), dt.date(y, 12, 25)] + ([dt.date(y, 6, 19)] if y >= JUNETEENTH_FROM else [])
        out |= {_observed(d) for d in fixed}
        thanksgiving = _nth(y, 11, _THU, 4)
        out |= {_nth(y, 1, _MON, 3), _nth(y, 2, _MON, 3), _nth(y, 5, _MON, -1), _nth(y, 9, _MON, 1)}
        out |= {thanksgiving, thanksgiving + dt.timedelta(days=1)}
        out.add(_nth(y, 9, _FRI, 4) if y >= NATIVE_AMERICAN_DAY_FROM else _nth(y, 10, _MON, 2))
    return frozenset(d for d in out if d.year == year)


def is_court_day(d: dt.date) -> bool:
    return d.weekday() < _SAT and d not in holidays(d.year)


def roll_forward(d: dt.date) -> dt.date:
    """``d``, or the next court day when ``d`` is not one (CCP 2016.060 for a
    discovery deadline; CCP 12a reads the same for a period running forward)."""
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
