"""The page check's reading of numbers: the fact list's (``facts.numbers``) with the old route's page steps.
$0, no I/O.

Ported from the old route (``runners/tasks/tasks/stages/visit_check_rules.py``, its ``prep`` without ``v1``):
after citations and phone numbers are out, a slash between numbers is closed up ("6 /10" = "6/10"), a
score "6 of 10" reads "6/10", a bare comma between numbers is spaced, glued table cells are set apart, and
every date the cut reads is written m/d/yyyy (``_dates``, on the cut's own date reader). Then the fact
list's spellings follow.
"""

from __future__ import annotations

import re

from packs.law_ca.chronology.facts.numbers import (
    clinical_values,
    fact_number_list,
    fact_numbers,
    key_of,
    prep as _prep,
)
from packs.law_ca.chronology.values import date_spans

#: Spaces around a slash between two numbers ("6 /10", "128 / 84"): one value, printed loosely.
_SLASH = re.compile(r"(?<=\d)[ \t]*/[ \t]*(?=\d)")
#: A score out of ten in words ("6 of 10", "6 out of 10"): the same value as "6/10".
_OUT_OF_TEN = re.compile(r"(?i)\b(\d{1,2})\s+(?:out\s+)?of\s+10\b(?![./]?\d)")
#: A comma between two numbers with no space, not a thousands separator ("68,21", "Sep 5,2024").
_BARE_COMMA = re.compile(r"(?<=\d),(?=\d)(?!\d{3}(?!\d))")
#: Two table cells printed with no space between them (2026-12-05): a date's year run into the next
#: date ("Oct 09, 2024Sep 05, 2024", "10/09/202409/05/2024"), or a score out of ten run into the next
#: ("-3/107/10"). Read as one number, a true value is "on no page"; set apart, each is itself.
_GLUED_YEAR = re.compile(
    r"(\b\d{1,2}/\d{1,2}/\d{4}(?=\d)|\b[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}(?=\d)|\d{4}(?=[A-Z][a-z]{2,8}\.? \d))"
)
_GLUED_TEN = re.compile(r"(?<=\d/10)(?=\d{1,2}/10(?:\b|\d{1,2}/10))")


def unglue(t: str) -> str:
    """Adjacent table cells set apart (``_GLUED_YEAR``, ``_GLUED_TEN``): two dates, a date and the
    number printed after it, and two or more n/10 scores in a run."""
    return _GLUED_TEN.sub(" ", _GLUED_YEAR.sub(r"\1 ", t))


def _dates(t: str) -> str:
    """Every date the cut reads (``visits.signals``), in one spelling (m/d/yyyy), a time
    glued to its year set apart."""
    out, at = [], 0
    for a, b, iso in date_spans(t):
        if a >= at:
            y, m, d = iso.split("-")
            out += [t[at:a], f"{int(m)}/{int(d)}/{y}", " " * t[b : b + 1].isdigit()]
            at = b
    return "".join([*out, t[at:]])


def page_steps(t: str) -> str:
    """The old route's page-only steps, in its order."""
    return _dates(_BARE_COMMA.sub(", ", _OUT_OF_TEN.sub(r"\1/10", unglue(_SLASH.sub("/", t)))))


def prep(text: str) -> str:
    return _prep(text, before=page_steps)


def number_keys(text: str) -> list[str]:
    """The values `text` states outside its citations, one key each, in the page check's reading."""
    return sorted({key_of(t) for t in fact_numbers(prep(text))})


def key_pool(text: str) -> set[str]:
    """Every value `text` states, each spelling once, in the page check's reading."""
    return {key_of(t) for t in fact_number_list(prep(text))}


def values(text: str) -> set[str]:
    """The labs, vitals and doses `text` states, in the page check's reading."""
    return clinical_values(prep(text))


__all__ = ["key_pool", "number_keys", "page_steps", "prep", "unglue", "values"]
