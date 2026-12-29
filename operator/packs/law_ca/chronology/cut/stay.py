"""A hospital stay as a page prints it, and the day of the stay a page's own stamps name. $0, no model.

A copy of the old route's ``tasks.medchron.visits.stay``, its rules unchanged.

* ``printed``: the stay a banner prints ("Adm: 02/20/2026  D/C: 02/22/2026", "Admission Date: ...
  Discharge Date: ..."), read by code when the reader gave none (``labels.page_label`` uses it exactly as
  a reader's stay);
* ``outside``: the reader named a date of the page's own care that falls outside the stay: such a page
  never keys to the stay;
* ``stamp_day``: inside a stay of several days, the day a page's own time stamps name: a date followed
  by a time of day ("signed by ... on 02/21/26 0915", a MAR row "02/21/26 0800", "02/21/2026 9:15 PM"),
  a "Performed <date>" line, or a flowsheet heading naming the weekday ("Vitals - Saturday February 21,
  2026"). Fax and print stamps never count. One day holding at least two thirds of them keys the page.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from packs.law_ca.chronology.cut import signals as S

Stay = tuple[str | None, str | None]

ADMIT = re.compile(
    r"(?i)\b(?:date\s+of\s+admission|admission\s+date|admit\s+date|admission|admitted|admit|adm)\b\.?\s*[:#-]?\s*"
)
DISCHARGE = re.compile(
    r"(?i)(?:\bdate\s+of\s+discharge|\bdischarge\s+date|\bdischarged|\bdischarge|\bdisch|\bd/c)\b\.?\s*[:#-]?\s*"
)
#: A time of day right after a date ("0915", "9:15 PM", "@ 21:05"; run in: "202502:15 PM").
TIME_AFTER = re.compile(
    r"(?i)^\s*(?:@|at)?\s*(?:(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\s*[ap]\.?m\.?)?|(?:[01]\d|2[0-3])[0-5]\d)\b"
)
PERFORMED_BEFORE = re.compile(r"(?i)\bperformed\s*(?:on|date)?\s*[:#-]?\s*$")
#: A flowsheet heading's weekday right before its date; never a word that only starts like one.
WEEKDAY_BEFORE = re.compile(
    r"(?i)\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)\.?,?\s*$"
)
BANNER_BEFORE = re.compile(r"(?i)\b(?:adm\w*|disch\w*|d/c)\b\.?\s*(?:date)?\s*[:#-]?\s*$")
PRINT_LINE = re.compile(r"(?i)\bprint(?:ed|\s+date)\b")
#: The share of a page's stamps one day must hold to key the page.
STAMP_SHARE = 2 / 3


def _after(rx: re.Pattern[str], text: str) -> str | None:
    """The date printed right after `rx`'s label, or None."""
    spans = S.date_spans(text)
    for m in rx.finditer(text):
        for start, _, iso in spans:
            if m.end() <= start <= m.end() + 2:
                return iso
    return None


def printed(text: str) -> Stay | None:
    """The stay the page's banner prints: (admit, discharge), or None without an admit date."""
    admit = _after(ADMIT, text or "")
    return (admit, _after(DISCHARGE, text or "")) if admit else None


def outside(row: dict[str, Any], stay: Stay | None, keying: frozenset[str]) -> bool:
    """The reader named a date of the page's own care outside `stay`."""
    if stay is None:
        return False
    admit, discharge = stay
    for d in row.get("dates") or []:
        if not isinstance(d, dict) or str(d.get("r") or "").strip().lower() not in keying:
            continue
        got = S.dates_in(str(d.get("d") or ""))
        if got and ((admit and got[0] < admit) or (discharge and got[0] > discharge)):
            return True
    return False


def stamps(text: str, stay: Stay) -> list[str]:
    """The dates inside `stay` the page's own stamps print (the module's shapes), one per stamp."""
    admit, discharge = stay
    out: list[str] = []
    for ln in (text or "").splitlines():
        if S.FAX_HEADER.search(ln) or PRINT_LINE.search(ln):
            continue
        for start, end, iso in S.date_spans(ln):
            if not (admit and discharge and admit <= iso <= discharge):
                continue
            before = ln[:start]
            if BANNER_BEFORE.search(before):
                continue  # the stay's own admit or discharge time names no day of care
            if TIME_AFTER.search(ln[end:]) or PERFORMED_BEFORE.search(before) or WEEKDAY_BEFORE.search(before):
                out.append(iso)
    return out


def stamp_day(text: str, stay: Stay) -> str | None:
    """The day of a stay of several days the page's stamps name, by STAMP_SHARE, or None."""
    got = Counter(stamps(text, stay))
    if not got:
        return None
    day, n = got.most_common(1)[0]
    return day if n >= STAMP_SHARE * sum(got.values()) else None
