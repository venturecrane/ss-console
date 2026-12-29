"""Each record page's date and facility, as a reader states them and code accepts them. $0 here.

A copy of the old route's ``tasks.medchron.visits.labels`` (its acceptance rules; the reader itself is
the kind's to run). A reader answers per page: at most three dates that could key the page, each with its
role (``d``, ``r``), the facility, whether a new document starts on it (``starts``), and a stay's admit and
discharge dates::

    {"dates": [{"d": "01/14/2026", "r": "service"}], "facility": "...", "starts": true,
     "stay": {"admit": "01/14/2026", "discharge": "01/19/2026"}}

Code finds each date on the page's own lines, so the reader quotes none. A date keys a page only when all
of these hold:

* its role is service, performed or collected (``KEYING_ROLES``);
* the chronology's date reader finds it on a line of the page after ``signals.clean``;
* at least one line printing it matches none of ``signals.NEVER``, ``signals.FAX_HEADER`` or
  ``REFUSED_LINE`` (a date of loss, injury or accident, a print date, a "From:" line, an "Updated by"
  line);
* it is not the client's date of birth (read in either century);
* inside a stay (the page states an admit date), it falls within admit through discharge.

A page with no accepted date whose stay (the reader's, else the banner code reads, ``stay.printed``) has
its admit and discharge both printed on the page keys to the stay (``stay_key``), unless the reader named
a date of the page's own care outside it (``stay.outside``): a stay of one day keys to that day; in a
longer stay, to the day its own time stamps name (``stay.stamp_day``, ``Label.by_stamps``), else to the
discharge day (``Label.by_stay``).

A page with one accepted date is labelled with it (``Label.date``); a page with two keeps both
(``Label.dates``) and no single date: unless the line cutter splits it by its own opening lines, it is
residual (``sections.cut_file``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from packs.law_ca.chronology.cut import sessions as SN, signals as S, stay as ST

KEYING_ROLES = frozenset({"service", "performed", "collected"})
#: A line naming one of these dates never keys a page by any date it prints.
_LOSS = r"date\s+of\s+(?:loss|injury|accident|incident|bite)|(?:loss|injury|accident|incident)\s+date|d\.?o\.?[il]\b"
REFUSED_LINE = re.compile(rf"(?i)\b(?:{_LOSS}|printed|from\s*:|updated\s+by)")


@dataclass(frozen=True)
class Label:
    """What keys one page: its accepted date (None: none, or more than one), the facility the reader
    names, whether a new document starts on it, a stay."""

    date: str | None
    facility: str | None = None
    starts_document: bool = False
    stay: tuple[str | None, str | None] | None = None
    #: Every accepted date; two or more and the page has no single date.
    dates: tuple[str, ...] = ()
    #: The page has no accepted date of its own and keys to its stay's discharge day (``stay_key``).
    by_stay: bool = False
    #: The page keys to the day of its stay its own time stamps name (``stay.stamp_day``).
    by_stamps: bool = False
    #: The reader's facility is printed on the page (``signals.printed``): it names the page's facility.
    facility_printed: bool = False
    #: The dates of the page's session headings code accepts (``session_dates``).
    sessions: tuple[str, ...] = ()


def iso(text: Any) -> str | None:
    got = S.dates_in(str(text or ""))
    return got[0] if got else None


def stay_of(row: dict[str, Any]) -> tuple[str | None, str | None] | None:
    s = row.get("stay")
    if not isinstance(s, dict):
        return None
    admit, discharge = iso(s.get("admit")), iso(s.get("discharge"))
    return (admit, discharge) if admit else None


def is_birth(date: str, dob: str) -> bool:
    """`date` is the date of birth `dob`, a two-digit year read in either century."""
    return date[4:] == dob[4:] and date[2:4] == dob[2:4]


def refused(line: str) -> bool:
    return bool(S.NEVER.search(line) or S.FAX_HEADER.search(line) or REFUSED_LINE.search(line))


def acceptable(date: str, text: str, dob: str | None, stay: tuple[str | None, str | None] | None) -> bool:
    """`date` may key the page whose text is `text` (the module's rules, role aside)."""
    if dob and is_birth(date, dob):
        return False
    lines = [ln for ln in S.clean(text).splitlines() if date in S.dates_in(ln)]
    if not any(not refused(ln) for ln in lines):
        return False
    if stay is not None:
        admit, discharge = stay
        if (admit and date < admit) or (discharge and date > discharge):
            return False
    return True


def session_dates(text: str, dob: str | None, stay: ST.Stay | None) -> tuple[str, ...]:
    """The dates of the page's session headings (``sessions.heading``) that pass the checks a reader's
    date passes, on the heading itself: not a refused line, not the date of birth, inside the stay."""
    out: set[str] = set()
    for ln in S.clean(text).splitlines():
        got = SN.heading(ln)
        if got is None or refused(got[1]) or (dob and is_birth(got[0], dob)):
            continue
        if stay is not None and ((stay[0] and got[0] < stay[0]) or (stay[1] and got[0] > stay[1])):
            continue
        out.add(got[0])
    return tuple(sorted(out))


def accepted(row: dict[str, Any], text: str, dob: str | None, stay: ST.Stay | None) -> tuple[str, ...]:
    """The dates of one page's answer row that may key the page, in date order."""
    out: set[str] = set()
    for d in row.get("dates") or []:
        if not isinstance(d, dict) or str(d.get("r") or "").strip().lower() not in KEYING_ROLES:
            continue
        date = iso(d.get("d"))
        if date and acceptable(date, text, dob, stay):
            out.add(date)
    return tuple(sorted(out))


def stay_key(stay: tuple[str | None, str | None] | None, text: str) -> str | None:
    """The date a page with no accepted date of its own keys to by its stay banner: the discharge date,
    when the admit and discharge dates are both parsed and both printed on a line of the page."""
    if stay is None or not stay[0] or not stay[1] or stay[1] < stay[0]:
        return None
    # The page's own lines, its patient banner kept: a hospital prints the stay beside the name and MRN.
    printed = {d for ln in str(text or "").splitlines() for d in S.dates_in(ln)}
    return stay[1] if {stay[0], stay[1]} <= printed else None


def page_label(row: dict[str, Any], text: str, dob: str | None, canon: Any = None) -> Label:
    """The label of one page from its answer row, accepted by code; a page with no accepted date keys to
    its printed stay (``stay_key``, the module's rules)."""
    stay = stay_of(row) or ST.printed(text)
    dates = accepted(row, text, dob, stay)
    raw = str(row.get("facility") or "").strip() or None
    fac = canon(raw) if raw and canon is not None else raw
    base = Label(None, fac, bool(row.get("starts")), stay, facility_printed=S.printed(raw, text),
                 sessions=session_dates(text, dob, stay))  # fmt: skip
    if not dates and stay is not None and not ST.outside(row, stay, KEYING_ROLES) and (day := stay_key(stay, text)):
        if stay[0] != stay[1] and (stamped := ST.stamp_day(text, stay)):
            return replace(base, date=stamped, dates=(stamped,), by_stamps=True)
        return replace(base, date=day, dates=(day,), by_stay=True)
    return replace(base, date=dates[0] if len(dates) == 1 else None, dates=dates)
