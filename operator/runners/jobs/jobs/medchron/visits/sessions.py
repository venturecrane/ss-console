"""A page that carries several sessions, cut by line at its session headings. $0.

A cumulative therapy note reprints its earlier sessions on one page; the
reader gives two or more accepted dates and the page keys to no one date.
When code finds two or more of those dates on heading-shaped session lines
("Therapy session 07/01/2024", "Visit 5, 04/02/2025", "Treatment 3 - 07/08/2024"):
a session, visit, treatment or encounter word at the line's start (up to
three words before it) with the date right after it, never a line naming
another visit (next, last, return, follow-up, prior, previous, scheduled)
or a signature (``signals.NEVER``), the page is cut by line at those
headings, each line range keyed to its own date and cited to the same page.
Every heading date code accepts counts (``labels.session_dates``), whether or
not the reader listed it: a reader that lists two of a page's three sessions
must not leave the third riding with the second.
The lines above the first heading continue the running section, else go
with the first heading (plan, piece 1, design point 1: line-level sections).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from . import signals as S

#: What a session heading prints before its date.
HEAD = re.compile(
    r"(?i)\s*(?:[a-z][a-z/&.'-]*\s+){0,3}?(?:session|visit|treatment|tx|encounter)"
    r"(?:\s*(?:#|no\.?)?\s*\d{1,3}(?:\s+of\s+\d{1,3})?)?\s*(?:date\s*)?[-–:,#]?\s*"
)
#: A heading line is short and is not a sentence.
HEAD_MAX = 100


#: A heading whose date ends in a colon may run on with text on its line
#: ("Patient's therapy encounter 03/20/2024: tolerated well").
COLON = re.compile(r"\s*:")


def heading(line: str) -> tuple[str, str] | None:
    """(date, heading text) a session heading line states, or None. The
    heading text is the line through its date (and colon); a line whose date
    ends in a colon is a heading whatever follows it, any other is a heading
    only when short and not a sentence."""
    t = line.strip()
    spans = S.date_spans(t)
    if not t or not spans:
        return None
    start, end, iso = spans[0]
    colon = COLON.match(t, end)
    head = t[: colon.end()] if colon else t
    if not colon and (len(t) > HEAD_MAX or t.endswith((".", ",", ";"))):
        return None
    return (iso, head) if HEAD.fullmatch(t[:start]) and not S.NEVER.search(head) else None


def heading_date(line: str) -> str | None:
    """The date a session heading line states, or None."""
    got = heading(line)
    return got[0] if got else None


def cuts(lines: Sequence[str], accepted: Iterable[str]) -> list[tuple[int, str]] | None:
    """(line index, date) of each session heading whose date is among
    `accepted` (``labels.session_dates``: every heading date code accepts,
    listed by the reader or not), when there are two or more such dates;
    else None. A page of one heading never cuts."""
    accepted = frozenset(accepted)
    heads = [(i, d) for i, ln in enumerate(lines) if (d := heading_date(ln)) is not None and d in accepted]
    return heads if len({d for _, d in heads}) >= 2 else None
