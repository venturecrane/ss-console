"""What a records request asks for, held to the request's own words (ADR 0102).

The same test as the records lane's ``jobs/records/parse.py`` (``check``'s test and ``_norm``), here first so
the lane and a later work-runner kind can be moved onto one copy (nothing imports this yet): a record the
model named in words the sender did not write is never searched or sent.
"""

from __future__ import annotations

#: The most records one request may name.
MAX_ITEMS = 20


def norm(text: str) -> str:
    """Text as the test reads it: casefolded, every run of whitespace one space."""
    return " ".join(str(text or "").casefold().split())


def own_words(asked: str, request: str) -> bool:
    """Is ``asked`` a run of the request's own words (case and spacing aside)? Empty is never."""
    needle = norm(asked)
    return bool(needle) and needle in norm(request)


__all__ = ["MAX_ITEMS", "norm", "own_words"]
