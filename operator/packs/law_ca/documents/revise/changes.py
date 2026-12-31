"""A paragraph's words as its sentences, abbreviations aside, and the capitalised words that name no one
(document_deliverables.support: a delivery's checks)."""

from __future__ import annotations

import re

_SENTENCE = re.compile(
    r"(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bNo\.)(?<!\bMrs\.)(?<!\bv\.)(?<!\bInc\.)(?<!\bSt\.)"
    r"(?<=[.!?])\s+(?=[A-Z\"“(])|\n+"
)


#: A capitalised word mid-sentence that names no one: the parties' roles and the papers' own words.
_COMMON = frozenset(
    "plaintiff plaintiffs defendant defendants responding propounding party parties court request requests "
    "response responses interrogatory interrogatories special form production admission admissions document "
    "documents exhibit exhibits code section civil procedure california evidence answer objection objections "
    "i the a an and or of to in on for no nos set one two three dated attorney attorneys counsel "
    "monday tuesday wednesday thursday friday saturday sunday "
    "admit admits admitted deny denies denied without waiving".split()
)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text or "") if s.strip()]


__all__ = [
    "sentences",
]
