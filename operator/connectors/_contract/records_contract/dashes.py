"""One home for the ways a person or a program writes the hyphens of a number (2026-12-30).

A case number, a date in digits or a Social Security number is the same value whichever dash joins its parts, so the
checks that look for one read the text through here, on the seat, in the broker and in the workspace. Only for looking:
the text that is sent or saved is never changed. Standard library only: every interpreter that checks text runs this file.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

#: Hyphen, non-breaking hyphen, figure dash, en dash, em dash, horizontal bar, minus, small em, small, full-width.
DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
#: A space beside a dash, or after a figure: words side by side, not one number.
_SPACED = re.compile(r"\s-|-\s|\d\s+\S")


def finditer(pattern: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """Every match of ``pattern`` in ``text`` as written, then the numbers one kind of dash joins throughout, read as
    hyphens. The two trade places, so a value of mixed dashes ("A\u20142026-01-04") is what it is: two things side by
    side. One character for one, so a span is a span of ``text``."""
    yield from pattern.finditer(text)
    for dash in sorted(set(DASHES).intersection(text)):
        for match in pattern.finditer(text.translate({ord(dash): "-", ord("-"): dash})):
            if "-" in match[0] and not _SPACED.search(match[0]):
                yield match


def search(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    return next(finditer(pattern, text), None)


__all__ = ["DASHES", "finditer", "search"]
