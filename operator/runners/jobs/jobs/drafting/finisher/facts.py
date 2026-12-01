"""The finisher's fact check: each fact a row brings into its block, and where
it is found.

A fact (a date, dollar figure, number, name or quoted string, read by
``newfacts``) is NEW when its block does not already state it. Where a new fact
may come from depends on its kind:

* a NEW DATE, DOLLAR FIGURE OR NUMBER is sourced only by the request's own
  lines (quoted history and signature cut, ``asks.own_text``) or by the row's
  ``source``: a quote, word for word in its named file, that carries it. Each
  is compared BY VALUE ("3/5/2024" is "March 5, 2024"; "$1,250" is
  "1,250.00") against the facts that text states WHOLE (``newfacts.read``): a
  number is never matched by a digit of a date or a piece of a money value.
* a NEW NAME OR QUOTED STRING is also sourced when it appears as a whole word,
  case insensitive and normalised as ``grounding._norm`` normalises, anywhere
  in the whole base document or a supplied source file.

WHY (2026-11-30). The $0 replay on 22 real hand finals: of 1,048 facts the
block-only check flagged in GOOD finals, 924 were elsewhere in the base
document, so names and quotations are looked up there. A review then found the
whole-document lookup let a row TRANSPOSE a date or a figure from another part
of the brief (the wrong response's date into this one) unchallenged, and a
lone digit match any "3" anywhere: a value is now sourced only where the
attorney or a quoted record states it.

MARKERS. ``newfacts.read`` drops a ``{{...}}`` marker's contents (a repair that
leaves a marker for the attorney adds no fact), so a fact written inside an
``{{ATTORNEY: ...}}`` marker was never checked: two seeded wrong edits on one
real document got through that way. Here a marker's words are read as text
(:func:`unwrap`); ``newfacts`` itself is unchanged for its other callers.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .. import newfacts
from ..grounding import MIN_QUOTE, _norm
from .edits import Edit, Reason

#: A marker's opening (its label, when it has one) and its close.
_OPEN = re.compile(r"\{\{\s*(?:(?:ATTORNEY|NOT IN RECORD|CLIENT)\s*:?)?")
_CLOSE = re.compile(r"\}\}")


def unwrap(text: str) -> str:
    """``text`` with each marker's braces and label gone and its words kept."""
    return _CLOSE.sub(" ", _OPEN.sub(" ", text))


def new_in_block(text: str, block_text: str) -> list[tuple[str, str]]:
    """(kind, as printed) for each fact ``text`` states that its block does not,
    marker contents read on both sides."""
    return newfacts.new_facts(unwrap(text), newfacts.known(unwrap(block_text)))


#: The kinds sourced only by the request's own lines or a row's quote.
VALUES = ("date", "dollar figure", "number")


class Stated:
    """The facts one text states WHOLE, by value (``newfacts.read``): dates,
    month-days, money and whole numbers, never a digit token or a piece of a
    date or a money value. Names and quotations as ``newfacts.known`` reads them."""

    def __init__(self, text: str) -> None:
        t = unwrap(text)
        f = newfacts.read(t)
        self.dates = {d for d, _ in f.dates}
        self.month_days = {md for md, _ in f.month_days} | {(d.month, d.day) for d in self.dates}
        self.money = {v for v, _ in f.money}
        self.numbers = {n for n, _ in f.numbers}
        self._k = newfacts.known(t)

    def has_date(self, d: Any) -> bool:
        return d in self.dates

    def has_month_day(self, md: Any) -> bool:
        return md in self.month_days

    def has_money(self, v: Any) -> bool:
        return v in self.money

    def has_number(self, n: str) -> bool:
        return n in self.numbers

    def has_word(self, w: str) -> bool:
        return self._k.has_word(w)

    def has_quote(self, q: str) -> bool:
        return self._k.has_quote(q)


class Corpus:
    """Where a new fact may already be: values in the request's own lines;
    names and quotations in the base, the request, or a source."""

    def __init__(self, document: str, request: str, sources: Mapping[str, str]) -> None:
        self.request = Stated(request)
        self.places = [("document", _norm(unwrap(document))), ("request", _norm(unwrap(request)))]
        self.places += [(f"source:{name}", _norm(unwrap(text))) for name, text in sources.items()]

    def where(self, kind: str, raw: str) -> str | None:
        if kind in VALUES:
            return "request" if not newfacts.new_facts(raw, self.request) else None
        n = _norm(raw)
        if not n:
            return None
        return next((name for name, hay in self.places if f" {n} " in f" {hay} "), None)


def _said(facts: list[tuple[str, str]]) -> str:
    return ", ".join(f"{k} {raw!r}" for k, raw in facts)[:300]


def check(
    i: int, e: Edit, text: str, block_text: str, corpus: Corpus, sources: Mapping[str, str]
) -> tuple[list[Reason], dict[str, Any] | None]:
    """(refusals, the row's facts with where each was found) for one row whose
    block will read ``text``; None when it brings nothing new."""
    new = new_in_block(text, block_text)
    if not new:
        return [], None
    found = [{"kind": k, "fact": raw, "found_in": corpus.where(k, raw)} for k, raw in new]
    rest = [(f["kind"], f["fact"]) for f in found if f["found_in"] is None]
    out = {"edit": i, "facts": found}
    if not rest:
        return [], out
    src = e.source
    if src is None:
        return [Reason("unsourced_fact", i, f"new facts found nowhere, with no source: {_said(rest)}")], None
    if src.file not in sources:
        return [Reason("source_file_unknown", i, f"no source file {src.file[:80]!r}")], None
    if len(_norm(src.quote)) < MIN_QUOTE:
        return [Reason("source_quote_short", i, "the quote is too short to place in its file")], None
    if f" {_norm(src.quote)} " not in f" {_norm(sources[src.file])} ":
        return [Reason("source_quote_not_in_file", i, f"the quote is not in {src.file[:80]!r}")], None
    with_quote = newfacts.new_facts(unwrap(text), newfacts.Both(newfacts.known(unwrap(block_text)), Stated(src.quote)))
    left = [f for f in rest if f in with_quote]
    if left:
        return [Reason("fact_not_in_quote", i, _said(left))], None
    for f in found:
        if f["found_in"] is None:
            f["found_in"] = f"quote:{src.file}"
    out.update(file=src.file, page=src.page)
    return [], out


__all__ = ["VALUES", "Corpus", "Stated", "check", "new_in_block", "unwrap"]
