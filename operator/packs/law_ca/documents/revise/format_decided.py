"""Whether a revision request about formatting asks for formatting and NOTHING else: code's checks of two reads.

WHY (2026-12-14). Four designs in a row read the firm's request with word patterns (a refusal, clause splitting, a
caption cue, an allowlist), and each one either dropped a change of words a reader did not recognise or held a
plain request whose ordinary prose it could not account for (the firm's two real asks left 35 and 41 words over).
Word patterns cannot read a natural request. As the planner's set decisions do (design of #4611, "two reads that
must agree"), the meaning is read by two AI reads inside the declared step (format_reads.py), and code checks only
what code checks reliably:

* each read's SHAPE: JSON with ``formatting`` (a list of {property, value, part, quote}), ``word_changes`` (a list
  of {quote}) and ``unsure`` (a bool);
* each QUOTE, in both lists, is the request's own words: an exact substring of the request once whitespace and
  quotation marks are read alike (``flat``); an empty quote fails;
* each PROPERTY, VALUE and PART is from the fixed lists (``PROPERTIES``, ``VALUES``, ``PARTS`` and the set types of
  the delivered documents);
* the two reads AGREE: both name no change of words, neither is unsure, neither names a property or value code
  cannot write (``other``), and both name the same set of (property, value, part).

Only then is the request formatting-only (``Decision.formatting_only``), with the agreed asks. Anything else, a
read failing a check included, holds the request exactly as the revise path always has (named.py, the formatting
refusal): a disagreement is never settled by a third read, because holding is the safe ending and costs only the
reads. What failed is kept as a code, never the request's words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

PROPERTIES = ("spacing", "underline", "general", "other")
#: The values code writes, by property. ``as_examples``: no value named ("fix the formatting", "fix the spacing"),
#: so the firm's examples decide it. ``other`` (or any value not listed) is one code cannot write.
VALUES: dict[str, dict[str, float | bool | None]] = {
    "spacing": {"single": 1.0, "1.5": 1.5, "double": 2.0, "as_examples": None},
    "underline": {"on": True, "off": False, "as_examples": None},
    "general": {"as_examples": None},
}
PARTS = ("caption", "headings", "body", "whole")


@dataclass(frozen=True)
class Asked:
    """One agreed ask: its property ("spacing" | "underline"), the value code writes (lines of spacing; True or
    False for underlining; None: as the firm's examples have it, nothing of the request's own written), the part
    (caption, headings, body, whole), and the set type of the documents it is asked of ("": every document)."""

    prop: str
    value: float | bool | None
    part: str
    set: str = ""


@dataclass
class Decision:
    """What the two reads, checked, decide: formatting only (with its asks), or a hold and why (a code)."""

    formatting_only: bool
    asks: list[Asked] = field(default_factory=list)
    why: str = ""
    #: Each read that failed a check, by its place (0 for A, 1 for B): run once more under its own key.
    again: list[int] = field(default_factory=list)
    #: Every part the agreed formatting names, a value or not ("fix the formatting of the RFPs": that set).
    parts: set[str] = field(default_factory=set)


def flat(text: str) -> str:
    """Text read for a quote: every run of whitespace one space, curly quotation marks straight, ends trimmed."""
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


def _quoted(quote: Any, request: str) -> bool:
    return isinstance(quote, str) and bool(flat(quote)) and flat(quote) in flat(request)


def _quoted_whole(quote: Any, request: str) -> bool:
    """A formatting row's quote: the request's own words, at least two of them, starting and ending on a word's
    edge (never one letter or part of a word, which any request would contain)."""
    if not _quoted(quote, request) or len(flat(quote).split()) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(flat(quote))}(?!\w)", flat(request)) is not None


def check(read: Any, request: str, set_types: tuple[str, ...]) -> tuple[list[tuple[str, str, str]], bool, bool] | str:
    """One read checked: (its formatting as (property, value, part), whether it names a change of words, whether
    it is unsure), or the code of the check it fails."""
    if not isinstance(read, dict) or not {"formatting", "word_changes", "unsure"} <= set(read):
        return "shape"
    rows, changes, unsure = read["formatting"], read["word_changes"], read["unsure"]
    if not isinstance(rows, list) or not isinstance(changes, list) or not isinstance(unsure, bool):
        return "shape"
    if any(not isinstance(c, dict) or not _quoted(c.get("quote"), request) for c in changes):
        return "quote_not_in_request"
    out = []
    for row in rows:
        if not isinstance(row, dict):
            return "shape"
        if not _quoted_whole(row.get("quote"), request):
            return "quote_not_in_request"
        prop, value, part = (str(row.get(k) or "").strip().lower() for k in ("property", "value", "part"))
        if prop not in PROPERTIES or part not in (*PARTS, *set_types):
            return "not_in_lists"
        out.append((prop, value, part))
    return out, bool(changes), unsure


def settle(reads: list[Any], request: str, set_types: tuple[str, ...]) -> Decision:
    """The decision from read A and read B (``reads``, in that order): formatting only when both pass every check
    and agree; else the hold and the first reason, as a code. ``again``: the reads to run once more (a bad shape or
    a quote not the request's: a run's own fault, which one more run may not repeat)."""
    checked = [check(r, request, set_types) for r in reads]
    bad = [i for i, c in enumerate(checked) if isinstance(c, str)]
    if bad:
        return Decision(False, why=f"read_{'ab'[bad[0]]}:{checked[bad[0]]}", again=bad)
    (rows_a, changes_a, unsure_a), (rows_b, changes_b, unsure_b) = checked  # type: ignore[misc]
    if changes_a or changes_b:
        return Decision(False, why="word_changes")
    if unsure_a or unsure_b:
        return Decision(False, why="unsure")
    if not rows_a and not rows_b:
        return Decision(False, why="no_formatting_read")
    if any(p == "other" or v not in VALUES.get(p, {}) for p, v, _ in (*rows_a, *rows_b)):
        return Decision(False, why="value_code_cannot_write")
    if set(rows_a) != set(rows_b):
        return Decision(False, why="disagreed")
    asks = [Asked(p, VALUES[p][v], part) for p, v, part in sorted(set(rows_a))]
    return Decision(True, asks=asks, parts={part for _p, _v, part in rows_a})


__all__ = ["PARTS", "PROPERTIES", "VALUES", "Asked", "Decision", "check", "flat", "settle"]
