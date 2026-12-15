"""Every delivered set the request names gets at least one admitted change, or nothing is filed.

A request about several sets ("make the same correction in all three sets", "fix the RFP, RFA and SROG
responses") was answered on 2026-12-14 by a reply that changed one set and left the other two as they were;
had the reply passed its other checks, code would have filed an incomplete revision as finished. So before any
document is written, code reads from the request's own words which delivered sets it names, and holds the job
(``revise_set_unchanged``, the firm's workspace finishes it) when any of them has no admitted change. It runs
on every path that writes a revision (flow.py ``build``): a pinned request and a located one alike, so any
model's reading of which sets are named is checked against code's.

A set is named, read by code from the request alone:

* by its SET TYPE ("the special interrogatories", "RFP and RFA"): every delivered set of that type, narrowed
  to one party's papers when the request names the party (named.py ``_for_party``). A set named only as where
  something already is ("to match SROG 5", "as identified in the RFP responses") is named as a reference,
  not as a set to change;
* by its TITLE: the delivered file's own name, its words in order in the request;
* by an EVERY-SET phrasing ("all three sets", "each set", "every one of the discovery responses", "both
  sets"): every delivered set.

Only delivered documents with numbered items are sets; a brief, a memo or an index of exhibits is never one.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from records_contract import set_names

from packs.law_ca.documents.revise import named

SET_UNCHANGED = "revise_set_unchanged"
STOPS = (SET_UNCHANGED,)

_COUNT = r"(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
#: Every set, by a phrasing that means the sets themselves rather than the items in one: "all three sets",
#: "each set", "both sets", "all of the discovery", "every one of the responses", "all three".
_EVERY_SET = re.compile(
    rf"(?i)\b(?:all|every|each|both)\s+(?:one\s+)?(?:of\s+)?(?:the\s+|our\s+|these\s+|those\s+|its\s+)?"
    rf"(?:(?:{_COUNT})\s+)?(?:sets?|discovery|papers|documents)\b"
    rf"|\b(?:all|both)\s+(?:of\s+)?(?:the\s+|these\s+|those\s+)?{_COUNT}\b"
    rf"(?!\s*(?:\.\d|items?|requests?|interrogator|objections?|responses?|answers?|pages?|nos?\b|numbers?|days?))"
    rf"|\bevery\s+one\s+of\s+(?:the\s+|these\s+|those\s+)?(?:responses|sets|discovery)\b"
)
#: Words before a set's name that make it a reference to where something already is, never a set to change.
_AS_REFERENCE = re.compile(
    r"(?i)\b(?:match(?:es|ing)?|consistent\s+with|same\s+as|as\s+(?:in|with)|like|per|according\s+to|see|"
    r"refer(?:s|ring)?\s+to|cited\s+in|identified\s+in|listed\s+in|referenced\s+in|in\s+line\s+with)"
    r"(?:\s+(?:the|our|its|their|that|those|these))?\s*$"
)


def _sets(docs: dict[str, Any]) -> dict[str, Any]:
    return {f: u for f, u in docs.items() if u.items()}


def _without_references(request: str) -> str:
    """The request with each set name blanked that stands as a reference ("to match SROG 5")."""
    text = request or ""
    for m in reversed(set_names.mentions(text)):
        if _AS_REFERENCE.search(text[max(0, m.start - 40) : m.start]):
            text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    return text


def _by_title(request: str, sets: dict[str, Any]) -> set[str]:
    """The sets whose file name's words (two or more) stand in order in the request."""
    out = set()
    for f in sets:
        stem = re.sub(r"\(filed copy \d+ of \d+\)", " ", Path(f).stem)
        if len(re.findall(r"\w+", stem)) >= 2 and named.spans(stem, request):
            out.add(f)
    return out


def named_sets(request: str, docs: dict[str, Any]) -> list[str]:
    """The delivered sets the request names, by set type, by title or by an every-set phrasing."""
    sets = _sets(docs)
    if not sets:
        return []
    text = _without_references(request)
    out: set[str] = set(_by_title(request, sets))
    types = named.named_set_types(text)
    if types:
        typed = {f: u for f, u in sets.items() if named.set_type_of(f, u) in types}
        out |= set(named._for_party(text, typed))
    if _EVERY_SET.search(text):
        out |= set(named._for_party(text, sets))
    return sorted(out)


def unchanged(request: str, docs: dict[str, Any], changed: Iterable[str]) -> list[str]:
    """The named sets no admitted change touches (``changed``: the delivered file each change is to)."""
    touched = set(changed)
    return [f for f in named_sets(request, docs) if f not in touched]


def why(missing: list[str], named_count: int) -> str:
    """The hold's words: which named sets the reply left unchanged."""
    return f"the request names {named_count} delivered sets and the reply changes none of: {'; '.join(missing)}"


__all__ = ["SET_UNCHANGED", "STOPS", "named_sets", "unchanged", "why"]
