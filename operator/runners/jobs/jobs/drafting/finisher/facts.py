"""The finisher's fact check: each fact a row brings into its block, and where
it is found.

A fact (a date, dollar figure, number, name or quoted string, read by
``newfacts``) is NEW when its block does not already state it. A new fact is
sourced, with no quote needed, when it appears as a whole word, case
insensitive and normalised as ``grounding._norm`` normalises, anywhere in the
whole base document, the request email, or a supplied source file; the report
says which. Only a fact found in none of them needs the row's ``source``: a
quote, word for word in its named file, that carries the fact.

WHY (2026-11-30, the $0 replay on 22 real hand finals). Of 1,048 facts the
block-only check flagged in GOOD finals, 924 were elsewhere in the base
document, 4 only in the request, 113 only in a matter source, 7 nowhere: the
block-only check flagged 21 of 22 good finals and 21 of 22 wrong first rounds
alike, so it told them apart not at all.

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


class Corpus:
    """Where a new fact may already be: the base, the request, each source."""

    def __init__(self, document: str, request: str, sources: Mapping[str, str]) -> None:
        self.places = [("document", _norm(unwrap(document))), ("request", _norm(unwrap(request)))]
        self.places += [(f"source:{name}", _norm(unwrap(text))) for name, text in sources.items()]

    def where(self, raw: str) -> str | None:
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
    found = [{"kind": k, "fact": raw, "found_in": corpus.where(raw)} for k, raw in new]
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
    with_quote = newfacts.new_facts(unwrap(text), newfacts.known(unwrap(block_text)).plus(unwrap(src.quote)))
    left = [f for f in rest if f in with_quote]
    if left:
        return [Reason("fact_not_in_quote", i, _said(left))], None
    for f in found:
        if f["found_in"] is None:
            f["found_in"] = f"quote:{src.file}"
    out.update(file=src.file, page=src.page)
    return [], out


__all__ = ["Corpus", "check", "new_in_block", "unwrap"]
