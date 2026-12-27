"""Whether a value is in the quote it cites: the same words, or for a date the same day however it is spelled."""

from __future__ import annotations

from packs.law_ca.chronology import values


def _flat(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def holds(value: str, quote: str) -> bool:
    """Whether a value is in its own quote: the same words, or for a date the same day however it is spelled."""
    dates = values.dates_in(value)
    if dates and dates <= values.dates_in(quote):
        return True
    return bool(_flat(value)) and _flat(value) in _flat(quote)
