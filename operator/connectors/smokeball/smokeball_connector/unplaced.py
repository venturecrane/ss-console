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

A SEARCH THAT STOPPED EARLY PROVES NOTHING IS MISSING. Each search reads one
page. When a page came back full, a common name's client may be past its end, so
the sentence says what was found and that the search stopped, never that the
firm's record lacks it, and ``facts_contradict`` is kept for two things that
were both read and differ.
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

#: A fact whose search did not read everything there is -> the clause saying why.
Partial = dict[str, str]
CUT = "the search for {fact} stopped at its limit, so more may be on file"
WORDS_LEFT = "not every word of {fact} was looked up, so more may be on file"
UNSEARCHABLE = "the search for {fact} could not be run, because it is written in characters the search cannot take"
#: The birth-date search's answer when it had no first name to run on.
NO_FIRST_NAME = "the name gives no first name that can be searched for"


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
    partial: Partial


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


def _cut(e: Evidence) -> str:
    return "; ".join(why.format(fact=_words([fact])) for fact, why in e.partial.items())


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


def _differs(e: Evidence, facts: list[str]) -> str:
    """The facts read back with another value, each against what was read: a
    birth date against the contacts the name found, the rest against the matter."""
    from .matter_resolution import FACT_BIRTH

    matters, said = [f for f in facts if f != FACT_BIRTH], []
    if matters:
        recorded = "the one it records" if len(e.survivors) == 1 else "the one any of them records"
        said.append(f"{_words(matters)} on the paper {_be(matters)} not {recorded}")
    if FACT_BIRTH in facts:
        found = {str(c.get("id")) for mid in e.survivors for c in e.parties.get(mid, [])}
        who = "the contact found" if len(found) == 1 else "any contact found"
        said.append(f"the date of birth on the paper is not the one on {who}")
    return " and ".join(said)


def nothing_fits(e: Evidence) -> dict[str, str]:
    """No matter survived the facts that can be searched on. The number and the
    name contradict each other only when both were found and every contact of
    that name, and every matter of theirs, was read."""
    from .matter_resolution import FACT_NAME, FACT_NUMBER

    numbered, named = e.generated.get(FACT_NUMBER), e.generated.get(FACT_NAME)
    tail = (_cut(e), _unread(e.ignored))
    if numbered and named and not e.partial:
        return _why(CONTRADICT, "the matter number and the client name on the paper are on different matters", *tail)
    if numbered and named is not None:
        by_name = "that matter was not among those found" if named else "no matter was found"
        return _why(NONE_FIT, f"a matter has the matter number on the paper, but {by_name} for the client name", *tail)
    if numbered is not None and named:
        found = "no matter was found for the matter number on the paper, though the client name was found"
        return _why(NONE_FIT, found, *tail)
    looked_for = [f for f in (FACT_NUMBER, FACT_NAME) if f in e.generated]
    if not looked_for:
        return _why(NONE_FIT, "no matter was found for the person it names", *tail)
    return _why(NONE_FIT, f"no matter was found for {_words(looked_for)} on the paper", *tail)


def several_fit(e: Evidence) -> dict[str, str]:
    facts = _sorted_facts(e)
    shared = [f for f in e.supplied if f in facts["all"] or set(e.survivors) <= e.generated.get(f, set())]
    fits = _words(shared) if shared else "what the paper says"
    clauses = [f"{len(e.survivors)} matters fit {fits}"]
    if facts["some"]:
        clauses.append(f"{_words(facts['some'])} {_was(facts['some'])} found on only some of them")
    if facts["differs"]:
        clauses.append(_differs(e, facts["differs"]))
    if facts["silent"]:
        clauses.append(f"{_words(facts['silent'])} {_was(facts['silent'])} not found on any of them")
    if facts["unchecked"]:
        clauses.append(f"{_words(facts['unchecked'])} could not be checked against them")
    return _why(SEVERAL_FIT, *clauses, _cut(e), _unread(e.ignored))


def one_fact(e: Evidence, matched_on: list[str]) -> dict[str, str]:
    """One matter, on one fact. A fact it records with another value is a
    contradiction, not a missing confirmation."""
    facts = _sorted_facts(e)
    on = _words(matched_on) if matched_on else "nothing"
    rest = [
        f"{_words(facts['silent'])} {_was(facts['silent'])} not found on it" if facts["silent"] else "",
        f"{_words(facts['unchecked'])} could not be checked against it" if facts["unchecked"] else "",
        _cut(e),
        _unread(e.ignored),
    ]
    if facts["differs"]:
        return _why(CONTRADICT, f"one matter fits {on}, but {_differs(e, facts['differs'])}", *rest)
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
    own name found, with what the second search added, if it could be run."""
    again = "" if second["reason"] == NO_FIRST_NAME else "searched again by first name and date of birth, "
    reason = f"{first['reason']}; {again}{second['reason']}"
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
    "CUT",
    "Evidence",
    "LOOKUP_FAILED",
    "NONE_FIT",
    "NO_FIRST_NAME",
    "NOTHING_TO_SEARCH",
    "ONE_FACT",
    "Partial",
    "SEVERAL_FIT",
    "UNSEARCHABLE",
    "WORDS_LEFT",
    "after_fallback",
    "lookup_failed",
    "nothing_fits",
    "nothing_to_search",
    "one_fact",
    "several_fit",
    "unread_fact",
]
