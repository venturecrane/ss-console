"""How a person names a document on a "set up our ..." list, other than by its number (``library_setup_choose``).

The question names no words to answer with, so the reader takes the ones people use: the date the list printed, the
matter's number, "the second one", "number two", "the newest one", "the one you recommend". Code picks only what is on
the list; anything it cannot place is asked again, never guessed.
"""

from __future__ import annotations

import re
from typing import Any

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(\d{4}))?"
_DATES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"(?i)\b{_MONTH}\s+{_DAY}\b{_YEAR}"), "mdy"),
    (re.compile(rf"(?i)\b(?:the\s+)?{_DAY}\s+(?:of\s+)?{_MONTH}{_YEAR}(?!\w)"), "dmy"),
    (re.compile(r"(?<![\w/.-])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\w/-])"), "mdy"),
    (re.compile(r"(?<![\w/.@-])(\d{4})-(\d{2})-(\d{2})(?![\w/@-])"), "ymd"),
)
#: A date as it is carried through the line, year 0000 when they gave none.
_CARRIED = re.compile(r"@(\d{4})-(\d{2}-\d{2})@")
_DEADLINE = re.compile(r"(?i)\b(?:by|before|until|after|due(?:\s+on)?)\s+@[\d-]+@")
_COUNTS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_THING = r"(?:one|document|file|item|option|choice)\b"
_ORD = rf"({'|'.join(_ORDINALS)}|\d{{1,2}}(?:st|nd|rd|th))"
_END = r"\s*(?:please\b|and\b|for\b|on\s+the\s+list\b|[.,;!)]|$)"
_NTH = re.compile(rf"(?i)\bthe\s+{_ORD}(?=\s+{_THING}|{_END})|\b{_ORD}(?=\s+{_THING})|^\W*{_ORD}\W*$")
_COUNT = re.compile(rf"(?i)\b(?:number|no\.|item|option)\s+({'|'.join(_COUNTS)})\b|^\W*({'|'.join(_COUNTS)})\W*$")
_BY_AGE = re.compile(rf"(?i)\b(most\s+recent|newest|latest|oldest)(?=\s+{_THING}|{_END})")
_RECOMMENDED = re.compile(r"(?i)\brecommend\w*\b")
#: A line that turns something down chooses nothing: "not the second one".
REFUSES = re.compile(r"(?i)\b(?:not|never|don['\u2019]?t|except|other\s+than|rather\s+than|instead\s+of)\b")
#: Whether a piece of a line says which document, or to leave the kind alone.
CHOOSES = re.compile(
    rf"(?i)\d|{_NTH.pattern[4:]}|{_COUNT.pattern[4:]}|{_BY_AGE.pattern[4:]}|\brecommend|\bkeep\b|\bleave\b"
)


def _carried(match: re.Match[str], order: str) -> str:
    got = dict(zip(order, match.groups(), strict=True))
    month = got["m"].lower()[:3]
    m = _MONTHS.index(month) + 1 if month in _MONTHS else int(month)
    year = got["y"] or "0000"
    if not (1 <= m <= 12 and 1 <= int(got["d"]) <= 31):
        return match.group(0)
    return f" @{'20' + year if len(year) == 2 else year}-{m:02d}-{int(got['d']):02d}@ "


def with_dates(line: str) -> str:
    """``line`` with each date outside quotes carried whole, so no part of one is read as a number on the list."""
    pieces = re.split(r"([\"\u201c][^\"\u201d\n]*[\"\u201d])", line)
    for pattern, order in _DATES:
        pieces[0::2] = [pattern.sub(lambda m, o=order: _carried(m, o), x) for x in pieces[0::2]]
    return "".join(pieces)


def _nth(line: str) -> set[int]:
    out = set()
    for m in _NTH.finditer(line):
        word = next(g for g in m.groups() if g).lower()
        out.add(_ORDINALS.index(word) if word in _ORDINALS else int(word[:-2]) - 1)
    for m in _COUNT.finditer(line):
        out.add(_COUNTS.index(next(g for g in m.groups() if g).lower()))
    return out


def _by_age(line: str, candidates: list[dict[str, Any]]) -> list[set[int]]:
    saved = [str(c.get("saved_on") or "") for c in candidates]
    ends = (
        {(min if m.group(1).lower() == "oldest" else max)(saved) for m in _BY_AGE.finditer(line)} if all(saved) else ()
    )
    return [{i for i, day in enumerate(saved) if day == end} for end in ends]


def described(line: str, candidates: list[dict[str, Any]]) -> set[int] | None:
    """The listed documents ``line`` names without a list number, or ``None`` when one name fits two of them. A date
    or number that is on no listed document names nothing, and neither does a deadline."""
    line = _DEADLINE.sub(" ", with_dates(line))
    found = _by_age(line, candidates)
    for year, day in _CARRIED.findall(line):
        want = day if year == "0000" else f"{year}-{day}"
        found.append({i for i, c in enumerate(candidates) if str(c.get("saved_on") or "")[:10].endswith(want)})
    for word in {w.strip(".").lower() for w in re.findall(r"[\w.-]*\d[\w.-]*", line)}:
        if not re.fullmatch(r"\d{1,3}", word):  # that short is a number on the list
            found.append({i for i, c in enumerate(candidates) if str(c.get("matter_number") or "").lower() == word})
    if any(len(f) > 1 for f in found):
        return None
    picked = {i for f in found for i in f} | {i for i in _nth(line) if i < len(candidates)}
    if not picked and candidates and _RECOMMENDED.search(line) and not _NUMBERED.search(line):
        return {0}
    return picked


_NUMBERED = re.compile(r"(?<![\w@-])\d{1,3}(?![\w@-])")

__all__ = ["CHOOSES", "REFUSES", "described", "with_dates"]
