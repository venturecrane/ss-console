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
The lines above the first heading continue the running section, else go
with the first heading (plan, piece 1, design point 1: line-level sections).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from . import signals as S

#: What a session heading prints before its date.
HEAD = re.compile(
    r"(?i)\s*(?:[a-z][a-z/&.'-]*\s+){0,3}?(?:session|visit|treatment|tx|encounter)"
    r"(?:\s*(?:#|no\.?)?\s*\d{1,3}(?:\s+of\s+\d{1,3})?)?\s*(?:date\s*)?[-–:,#]?\s*"
)
#: A heading line is short and is not a sentence.
HEAD_MAX = 100


def heading_date(line: str) -> str | None:
    """The date a session heading line states, or None."""
    t = line.strip()
    if not t or len(t) > HEAD_MAX or t.endswith((".", ",", ";")) or S.NEVER.search(t):
        return None
    spans = S.date_spans(t)
    if not spans:
        return None
    start, _, iso = spans[0]
    return iso if HEAD.fullmatch(t[:start]) else None


def cuts(lines: Sequence[str], accepted: tuple[str, ...]) -> list[tuple[int, str]] | None:
    """(line index, date) of each session heading whose date is among
    `accepted`, when there are two or more such dates; else None."""
    heads = [(i, d) for i, ln in enumerate(lines) if (d := heading_date(ln)) is not None and d in accepted]
    return heads if len({d for _, d in heads}) >= 2 else None
