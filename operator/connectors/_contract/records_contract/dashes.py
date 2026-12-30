"""One home for the ways a person or a program writes a hyphen (2026-12-30).

A case number, a date or a Social Security number is the same value whichever dash joins its parts, so every check that
looks for one reads the text through here, on the seat, in the broker and in the workspace. Only for looking: the text
that is sent or saved is never changed. Standard library only: every interpreter that checks text runs this file.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

#: Hyphen, non-breaking hyphen, figure dash, en dash, em dash, horizontal bar, minus, small em, small, full-width.
DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
_PLAIN = str.maketrans(dict.fromkeys(DASHES, "-"))


def fold(text: str) -> str:
    """``text`` with every dash as "-", one character for one, so an offset in it is an offset in ``text``."""
    return text.translate(_PLAIN)


def finditer(pattern: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """Every match of ``pattern`` in ``text`` as written, then those only its folded reading has. Both readings, because
    a dash after a value also ends it: "2026-03-04\u2014moved" is a date, and folded alone it would read as part of one."""
    seen = set()
    for match in pattern.finditer(text):
        seen.add(match.span())
        yield match
    if (plain := fold(text)) != text:
        yield from (m for m in pattern.finditer(plain) if m.span() not in seen)


def search(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    return next(finditer(pattern, text), None)


__all__ = ["DASHES", "finditer", "fold", "search"]
