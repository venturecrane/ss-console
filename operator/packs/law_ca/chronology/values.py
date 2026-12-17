"""Dates, numbers, amounts and names as code compares them: each read the same way wherever it was written.

A record prints a date as 03/04/2025, 3/4/25, 2025-03-04, March 4, 2025, 4th March 2025, 04-Mar-2025,
04-Mar-25, 04Mar2025, OCR's 3/ 4/ 2025 or a date run into a time (04-Mar-202502:15 PM); an amount as
$385.00, 385.00 or $385; a name as "Dana Whitcombe" or "WHITCOMBE, DANA M." Code compares values, never
spellings, so every comparison in the chronology goes through these readers, the visit cut's included
(``cut.signals``): every date spelling has its one home here. A value they cannot read is None, and None
never agrees with anything.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

_MONTHS = {
    name: i + 1
    for i, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        )
    )
    for name in names
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
#: Every way a date is spelled that code reads, each a named group set.
_DATES = (
    re.compile(r"(?<!\d)(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?!\d)"),
    re.compile(r"(?<![\d/.-])(?P<m>\d{1,2})[/.-](?P<d>\d{1,2})[/.-](?P<y>\d{4})(?![\d/])"),
    # A two-digit year only with slashes or hyphens: 12.5.10 is a dose or a version, never a date.
    re.compile(r"(?<![\d/.-])(?P<m>\d{1,2})[/-](?P<d>\d{1,2})[/-](?P<y>\d{2})(?![\d/])"),
    # 8/ 16/ 2025: an OCR space after each slash, digits on both sides of both.
    re.compile(r"(?<![\d/-])(?P<m>\d{1,2})/ +(?P<d>\d{1,2})/ +(?P<y>\d{4}|\d{2})(?![\d/-])"),
    re.compile(rf"(?i)\b(?P<mn>{_MONTH})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>\d{{4}})\b"),
    re.compile(rf"(?i)\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<mn>{_MONTH})\.?,?\s+(?P<y>\d{{4}})\b"),
    # 14-Jan-2026, 14-Jan-26, 14Jan2026, 14JAN26: one separator (a hyphen or none) on both sides of the month.
    re.compile(rf"(?i)(?<![\w/-])(?P<d>\d{{1,2}})(?P<s>-?)(?P<mn>{_MONTH})(?P=s)(?P<y>\d{{4}}|\d{{2}})(?![\w/-])"),
    # The same with a time run into its four-digit year (14-Jun-202502:15 PM).
    re.compile(rf"(?i)(?<![\w/-])(?P<d>\d{{1,2}})(?P<s>-?)(?P<mn>{_MONTH})(?P=s)(?P<y>\d{{4}})(?=\d{{1,2}}:\d{{2}})"),
)
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_AMOUNT = re.compile(r"(?<![\w.])\$?\s?(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})(?!\d)")
#: Two-digit years at or below this are this century's.
_PIVOT = 40


def _iso(year: str, month: int, day: str) -> str | None:
    y = int(year)
    if len(year) == 2:
        y += 2000 if y <= _PIVOT else 1900
    try:
        return date(y, month, int(day)).isoformat()
    except ValueError:
        return None


def _of(match: re.Match[str]) -> str | None:
    found = match.groupdict()
    month = _MONTHS[found["mn"].lower()] if found.get("mn") else int(found["m"])
    return _iso(found["y"], month, found["d"])


def date_spans(text: str) -> list[tuple[int, int, str]]:
    """Every date printed in ``text`` as (start, end, ISO date), in order of appearance."""
    return sorted((m.start(), m.end(), iso) for pattern in _DATES for m in pattern.finditer(text) if (iso := _of(m)))


def dates_in(text: str) -> set[str]:
    """Every date printed in ``text``, as ISO dates."""
    return {iso for _, _, iso in date_spans(text)}


def dates_listed(text: str) -> list[str]:
    """Every date printed in ``text``, as ISO dates, each once, in order of appearance."""
    return list(dict.fromkeys(iso for _, _, iso in date_spans(text)))


def date_of(value: object) -> str | None:
    """The one date ``value`` spells, as ISO; None for anything that is not exactly one date."""
    if not isinstance(value, str):
        return None
    found = dates_in(value)
    return next(iter(found)) if len(found) == 1 else None


def number_of(value: object) -> str | None:
    """A number as code compares it: 385, 385.00 and 385.0 are one number; None when it is not one."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value).strip().lstrip("$").replace(",", "")
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return format(number.normalize(), "f")


def numbers_in(text: str) -> set[str]:
    """Every number printed in ``text``, as number_of gives it."""
    return {n for m in _NUMBER.finditer(text) if (n := number_of(m.group(0).rstrip(",")))}


def amounts_in(text: str) -> set[int]:
    """Every amount printed with cents in ``text`` ($385.00, 1,250.00), in cents."""
    return {int(m.group(1).replace(",", "")) * 100 + int(m.group(2)) for m in _AMOUNT.finditer(text)}


#: One amount printed alone, with or without cents: "$2,100", "50", "$1,250.00", "385.5".
_ALONE = re.compile(r"\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?")


def cents_of(value: object) -> int | None:
    """An amount as cents: from a printed amount ("$385.00", "$2,100", "50") or a number of dollars (385,
    385.5); None for anything that is not exactly one amount (a negative, a fraction of a cent)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        cents = Decimal(str(value)) * 100
        ok = cents.is_finite() and cents >= 0 and cents == cents.to_integral_value()
        return int(cents) if ok else None
    if not isinstance(value, str):
        return None
    alone = _ALONE.fullmatch(value.strip())
    if alone is not None:
        return int(alone.group(1).replace(",", "")) * 100 + int((alone.group(2) or "0").ljust(2, "0"))
    found = amounts_in(value)
    return next(iter(found)) if len(found) == 1 else None


def us_date(iso: str | None) -> str:
    """An ISO date as the notes and worksheet print it: 03/04/2025 ("" for none)."""
    if not iso:
        return ""
    year, month, day = iso.split("-")
    return f"{month}/{day}/{year}"


def money(cents: int) -> str:
    """Cents as the worksheet prints them: $1,250.00."""
    return f"${cents // 100:,}.{cents % 100:02d}"


def name_words(value: object) -> list[str]:
    """A printed name's words, lower case, without punctuation or single-letter initials."""
    if not isinstance(value, str):
        return []
    return [w for w in re.split(r"[^a-z']+", value.lower().replace("'", "")) if len(w) > 1]


def provider_key(value: object) -> str:
    """A provider's name as code compares two of them: case, spacing and punctuation do not count."""
    return " ".join(re.split(r"[^a-z0-9]+", str(value or "").lower())).strip()
