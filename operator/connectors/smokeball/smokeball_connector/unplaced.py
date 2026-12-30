"""Why one paper was not placed on a matter: a closed code and one sentence.

WHY (2026-12-29). A colleague emailed a batch of receipts and sixteen came back
with one shared reason, because every answer that was not a match said the same
generic thing. Some fitted several matters, some fitted none, and at least one
carried a claim number that is not the one on the matter its client's name
found, which was reported as "matched on the client name alone": the
disagreement, the one thing a person would want to know, was never said.

    several_matters_fit   more than one matter fits what the paper says
    no_matter_fits        nothing on file fits it
    facts_contradict      what the paper says does not agree with itself or with
                          the matter it points at
    one_fact_only         one matter fits on a single fact, never enough to file
    nothing_to_search_on  the paper gives neither a matter number nor a name
    lookup_failed         the firm's matters could not be read, which says
                          nothing about where the paper belongs

THE SENTENCE states facts and asks nothing. It names a fact by its kind and
never prints the value: a claim number or a date of birth must not reach a reply
from here. A fact the paper gave that settled nothing is named with why (not
found, not checked, not readable), so it is never silently dropped.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SEVERAL_FIT = "several_matters_fit"
NONE_FIT = "no_matter_fits"
CONTRADICT = "facts_contradict"
ONE_FACT = "one_fact_only"
NOTHING_TO_SEARCH = "nothing_to_search_on"
LOOKUP_FAILED = "lookup_failed"
CODES = frozenset({SEVERAL_FIT, NONE_FIT, CONTRADICT, ONE_FACT, NOTHING_TO_SEARCH, LOOKUP_FAILED})


@dataclass(frozen=True)
class Evidence:
    """What one resolution read, as ``matter_resolution`` holds it."""

    survivors: list[str]
    supplied: list[str]
    ignored: list[str]
    generated: dict[str, set[str]]
    records: dict[str, dict[str, Any]]
    parties: dict[str, list[dict[str, Any]]]
    values: dict[str, str]
    layouts: dict[str, dict[str, list[str]]]


def _words(facts: list[str]) -> str:
    names = [f"the {fact.replace('_', ' ')}" for fact in facts]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _be(facts: list[str]) -> str:
    return "is" if len(facts) == 1 else "are"


def _was(facts: list[str]) -> str:
    return "was" if len(facts) == 1 else "were"


def _why(code: str, *clauses: str) -> dict[str, str]:
    return {"reason_code": code, "reason": "; ".join(c for c in clauses if c)}


def _unread(ignored: list[str]) -> str:
    return f"{_words(ignored)} on the paper could not be read as one and {_be(ignored)} not used" if ignored else ""


def _standing(e: Evidence, matter_id: str, fact: str) -> str:
    """How one matter stands to one narrowing fact: ``carries``, ``differs``
    (it records another value), ``silent`` or ``unchecked``."""
    from . import matter_resolution as mr

    if mr._carries(matter_id, fact, e.records, e.parties, e.values, e.layouts):
        return "carries"
    if fact == mr.FACT_BIRTH:
        people = e.parties.get(matter_id, [])
        if not people:
            return "unchecked"
        return "differs" if all(mr._birth_date(c) for c in people) else "silent"
    if matter_id not in e.layouts:
        return "unchecked"
    return "differs" if mr._layout_says(matter_id, fact, e.layouts, e.values) is False else "silent"


def _sorted_facts(e: Evidence) -> dict[str, list[str]]:
    """The narrowing facts by how the surviving matters stand to each: carried
    by ``all`` or ``some`` of them, or by none and how that failed."""
    out: dict[str, list[str]] = {"all": [], "some": [], "differs": [], "silent": [], "unchecked": []}
    for fact in e.supplied:
        if fact in e.generated:
            continue
        found = {_standing(e, mid, fact) for mid in e.survivors}
        if "carries" in found:
            out["all" if found == {"carries"} else "some"].append(fact)
        else:
            out["unchecked" if "unchecked" in found else "silent" if "silent" in found else "differs"].append(fact)
    return out


def nothing_fits(e: Evidence) -> dict[str, str]:
    """No matter survived the facts that can be searched on."""
    from .matter_resolution import FACT_NAME, FACT_NUMBER

    numbered, named = e.generated.get(FACT_NUMBER), e.generated.get(FACT_NAME)
    tail = _unread(e.ignored)
    if numbered and named is not None:
        return _why(CONTRADICT, "the matter number on the paper is a matter that does not carry the client name", tail)
    if numbered is not None and named:
        return _why(NONE_FIT, "no matter has the matter number on the paper, though the client name was found", tail)
    looked_for = [f for f in (FACT_NUMBER, FACT_NAME) if f in e.generated]
    if not looked_for:
        return _why(NONE_FIT, "the person it names has no matter", tail)
    return _why(NONE_FIT, f"no matter was found for {_words(looked_for)} on the paper", tail)


def several_fit(e: Evidence) -> dict[str, str]:
    facts = _sorted_facts(e)
    shared = [f for f in e.supplied if f in facts["all"] or set(e.survivors) <= e.generated.get(f, set())]
    fits = _words(shared) if shared else "what the paper says"
    clauses = [f"{len(e.survivors)} matters fit {fits}"]
    if facts["some"]:
        clauses.append(f"{_words(facts['some'])} {_be(facts['some'])} recorded on only some of them")
    if facts["differs"]:
        clauses.append(f"each of them records a different value for {_words(facts['differs'])}")
    if facts["silent"]:
        clauses.append(f"{_words(facts['silent'])} {_was(facts['silent'])} not found on any of them")
    if facts["unchecked"]:
        clauses.append(f"{_words(facts['unchecked'])} could not be checked against them")
    return _why(SEVERAL_FIT, *clauses, _unread(e.ignored))


def one_fact(e: Evidence, matched_on: list[str]) -> dict[str, str]:
    """One matter, on one fact. A fact it records with another value is a
    contradiction, not a missing confirmation."""
    facts = _sorted_facts(e)
    on = _words(matched_on) if matched_on else "nothing"
    rest = [
        f"{_words(facts['silent'])} {_was(facts['silent'])} not found on it" if facts["silent"] else "",
        f"{_words(facts['unchecked'])} could not be checked against it" if facts["unchecked"] else "",
        _unread(e.ignored),
    ]
    if facts["differs"]:
        differs = f"{_words(facts['differs'])} on the paper {_be(facts['differs'])} not the one it records"
        return _why(CONTRADICT, f"one matter fits {on}, but {differs}", *rest)
    return _why(ONE_FACT, f"one matter fits, on {on} alone, and one fact is not enough to file on", *rest)


def nothing_to_search(supplied: list[str], ignored: list[str]) -> dict[str, str]:
    gave = f"{_words(supplied)} alone cannot be searched for" if supplied else ""
    return _why(
        NOTHING_TO_SEARCH,
        "the paper gives neither a matter number nor a client name, so there was nothing to search on",
        gave,
        _unread(ignored),
    )


def lookup_failed(exc: Exception) -> dict[str, str]:
    """``lookup_error`` keeps the failed read for SMD; the sentence does not."""
    said = _why(LOOKUP_FAILED, "the firm's matters could not be searched, so where the paper belongs is not known")
    return {**said, "lookup_error": str(exc)}


def after_fallback(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """The birth-date search (``birth_date_fallback``) also placed nothing: its
    answer stands, under the first search's code, which says what the paper's
    own name found, with what the second search added."""
    reason = f"{first['reason']}; searched again by first name and date of birth, {second['reason']}"
    return {**second, "reason_code": first["reason_code"], "reason": reason}


def unread_fact(out: dict[str, Any], fact: str) -> None:
    """A fact the caller found unreadable before the search, named like one the
    search found unreadable: in ``ignored`` and, when there is one, the reason."""
    if not isinstance(out.get("ignored"), list) or fact in out["ignored"]:
        return
    out["ignored"].append(fact)
    if out.get("reason_code"):
        out["reason"] = f"{out['reason']}; {_unread([fact])}"


__all__ = [
    "CODES",
    "CONTRADICT",
    "Evidence",
    "LOOKUP_FAILED",
    "NONE_FIT",
    "NOTHING_TO_SEARCH",
    "ONE_FACT",
    "SEVERAL_FIT",
    "after_fallback",
    "lookup_failed",
    "nothing_fits",
    "nothing_to_search",
    "one_fact",
    "several_fit",
    "unread_fact",
]
