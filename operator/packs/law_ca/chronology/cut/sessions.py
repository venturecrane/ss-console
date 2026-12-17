"""A page that carries several sessions, cut by line at its session headings. $0.

A copy of the old route's ``jobs.medchron.visits.sessions``, its rules unchanged.

A cumulative therapy note reprints its earlier sessions on one page; the reader gives two or more accepted
dates and the page keys to no one date. When code finds two or more of those dates on heading-shaped
session lines ("Therapy session 07/01/2024", "Visit 5, 04/02/2025", "Treatment 3 - 07/08/2024"): a
session, visit, treatment or encounter word at the line's start (up to three words before it) with the
date right after it, never a signature line (``signals.SIGNED``) and never a date its own words name as
another visit's or the birth date (``signals.own_words``, ``signals.OTHER_DATE``: a DOB printed on the
same heading line refuses only the birth date), the page is
cut by line at those headings, each line range keyed to its own date and cited to the same page. Every
heading date code accepts counts (``labels.session_dates``), whether or not the reader listed it. The
lines above the first heading continue the running section, else go with the first heading.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from packs.law_ca.chronology.cut import signals as S

#: What a session heading prints before its date.
HEAD = re.compile(
    r"(?i)\s*(?:[a-z][a-z/&.'-]*\s+){0,3}?(?:session|visit|treatment|tx|encounter)"
    r"(?:\s*(?:#|no\.?)?\s*\d{1,3}(?:\s+of\s+\d{1,3})?)?\s*(?:date\s*)?[-–:,#]?\s*"
)
#: A heading line is short and is not a sentence.
HEAD_MAX = 100
#: A heading whose date ends in a colon may run on with text on its line.
COLON = re.compile(r"\s*:")


def heading(line: str) -> tuple[str, str] | None:
    """(date, heading text) a session heading line states, or None. The heading text is the line through
    its date (and colon); a line whose date ends in a colon is a heading whatever follows it, any other is
    a heading only when short and not a sentence."""
    t = line.strip()
    spans = S.date_spans(t)
    if not t or not spans:
        return None
    start, end, iso = spans[0]
    colon = COLON.match(t, end)
    head = t[: colon.end()] if colon else t
    if not colon and (len(t) > HEAD_MAX or t.endswith((".", ",", ";"))):
        return None
    if S.SIGNED.search(head) or S.OTHER_DATE.search(S.own_words(t, start, end)):
        return None  # a signature line, or a date its own words name as another visit's or the birth date
    return (iso, head) if HEAD.fullmatch(t[:start]) else None


def heading_date(line: str) -> str | None:
    """The date a session heading line states, or None."""
    got = heading(line)
    return got[0] if got else None


def cuts(lines: Sequence[str], accepted: Iterable[str]) -> list[tuple[int, str]] | None:
    """(line index, date) of each session heading whose date is among `accepted`, when there are two or
    more such dates; else None. A page of one heading never cuts."""
    accepted = frozenset(accepted)
    heads = [(i, d) for i, ln in enumerate(lines) if (d := heading_date(ln)) is not None and d in accepted]
    return heads if len({d for _, d in heads}) >= 2 else None
