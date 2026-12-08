"""Every date a text prints, in any spelling the old route's cut read, for the page check's number reading.
$0, no I/O.

Copied from the old route (``runners/jobs/jobs/medchron/visits/signals.py``: ``date_spans`` and its
patterns) for ``numbers.prep``'s page reading: m/d/yyyy and m-d-yy, yyyy-mm-dd, "Jan 5, 2025", "5 Jan
2025", 14-Jan-2026 and 04Mar2025 (a time glued to the year too), and the OCR's "8/ 16/ 2025". The parity
test runs both on the same made-up text until the old route is removed.
"""

from __future__ import annotations

import re

MONTHS = {
    m: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        1,
    )
    for m in names
}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_MDY = re.compile(r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})(?![\d/-])")
_ISO = re.compile(r"(?<![\d/-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d/-])")
_MDY_NAME = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NAME = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
#: 14-Jan-2026, 14-Jan-26, 14Jan2026, 14JAN26: the same separator (a hyphen or
#: none) on both sides of the month.
_DMON = re.compile(rf"(?<![\w/-])(\d{{1,2}})(-?)({_MON})\2(\d{{4}}|\d{{2}})(?![\w/-])", re.I)
#: The same with a time glued to its four-digit year ("14-Jun-202502:15 PM").
_DMON_TIME = re.compile(rf"(?<![\w/-])(\d{{1,2}})(-?)({_MON})\2(\d{{4}})(?=\d{{1,2}}:\d{{2}})", re.I)
#: 8/ 16/ 2025: an OCR space after each slash, digits on both sides of both.
_MDY_SPACED = re.compile(r"(?<![\d/-])(\d{1,2})/ +(\d{1,2})/ +(\d{4}|\d{2})(?![\d/-])")


def _iso(y: int, m: int, d: int) -> str | None:
    if y < 100:
        y += 2000
    if not (1 <= m <= 12 and 1 <= d <= 31 and 1900 <= y <= 2100):
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


def date_spans(text: str) -> list[tuple[int, int, str]]:
    """Every date `text` prints as (start, end, ISO), in order of appearance."""
    t = text or ""
    found: list[tuple[int, int, str]] = []

    def add(m: re.Match[str], y: str, mo: str, d: str) -> None:
        """One match; `mo` is a month number or a month name."""
        if iso := _iso(int(y), int(mo) if mo.isdigit() else MONTHS[mo.lower()], int(d)):
            found.append((m.start(), m.end(), iso))

    for m in _ISO.finditer(t):
        add(m, m.group(1), m.group(2), m.group(3))
    for rx in (_MDY, _MDY_SPACED):
        for m in rx.finditer(t):
            add(m, m.group(3), m.group(1), m.group(2))
    for m in _MDY_NAME.finditer(t):
        add(m, m.group(3), m.group(1), m.group(2))
    for m in _DMY_NAME.finditer(t):
        add(m, m.group(3), m.group(2), m.group(1))
    for rx in (_DMON, _DMON_TIME):
        for m in rx.finditer(t):
            add(m, m.group(4), m.group(3), m.group(1))
    return sorted(found)


__all__ = ["MONTHS", "date_spans"]
