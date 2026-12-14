"""The request planner's work order: an agent reads the request; code checks the read and keeps the safety lines.

Captain's decision (2026-12-09): no more enumerating cases. Judgment goes to an agent and code keeps only
the safety lines. One agent read (packs/law_ca/work_order/job.py) returns a structured answer
(``ANSWER_KEYS``): the operative complaint and its caption's defendant block as printed, the defendants
each with a quote, our client, the request's scope (which parties, a stated number of parties) with the
request's own words, the parties it leaves out with a reason, the dismissals and Doe amendments it saw, and
anything it is unsure of. Code decides nothing a person would read the papers for; it checks the answer and
builds the order:

(a) every quote is found as printed (whitespace aside) on the cited page of the cited file, or running from it
    across one page break, whose text code read itself and pinned by sha256; every request quote is in the
    request;
(b) no party is dropped in silence: every defendant the read lists, every name it says the caption prints,
    every Doe amendment's name, every name code itself saw after "Defendant" in the complaint, and every
    party on the other side of the matter's own records is planned, left out with a reason the reply says,
    or (a name that is not a party) in ``not_a_party`` with a reason;
(c) our own client, from the matter's client record, is never planned;
(d) a number of parties the request states, with its quote, equals the planned count;
(e) set types from a closed list; the reply's words are fixed; the number of lines is capped.

A failed check is ``order_check_failed`` (the runner's second agent may send the read back once, then the
request holds); a doubt about who the parties are, or more lines than the cap, holds. Stdlib only.

THE PARTY RULES (2026-12-13, PR #4611 design D: records_contract/order_rules.py, each a grammar of the law's
vocabulary). A Doe defendant ("DOES 1 through 50") is never planned, never needs an exclusion, never a reply
line and never counted (``order["does"]``, one note line). Each defendant's roles are a list, each kept only
when its quote holds a word of that role sitting with that party's name; any other is dropped and counted
(``order["roles_dropped"]``), never a failed check. A dismissal leaves a party out as ``dismissed`` only from a
paper with a court's filed mark; with none it is ``dismissal_unfiled``; a party a signed, unfiled dismissal
shows is planned, with a note, when the request names it. The read's doubts are typed (``order["unsure"]``);
only a doubt about the parties, or one it could not type, holds.

TWO OPTIONAL READS, CHECKED AND NEVER FAILED (records_contract/order_facts.py): ``case`` (the caption's county,
case number, first plaintiff and kind of case, each kept ``verified`` or not) and a defendant's ``kind``.

WHICH SETS EACH PARTY GETS, READ v4 (records_contract/order_read.py). The read declares one entry per set type
the firm's words mention, a general ask and an answer's mode; code checks the shape and the set types and
carries it as ``order["read"]``; the kind that makes the sets decides the lines from it
(packs/law_ca/documents/sets_decided.py), so a v4 order leaves ``lines`` empty. ``only`` is the one rule for a
name; a scope name two defendants share is kept in ``order["ambiguous"]``, and the kind asks.

READ v5 (design of #4611, two reads): the read gives a cell table (``refs``, ``cells``, ``passing``), carried as
``order["read"]`` for the kind to verify against a second, independent read. For a v4 or v5 read (``whole``) the
scope trims nobody: every eligible defendant is planned and the kind's decision keeps or drops each; the stated
count is kept (``order["stated_count"]``) for the kind to check against its lines. A claimed dismissal is
judged with its second read (``seconds``, the dismissal:b read of the cited page); one the rule does not
confirm is dropped, the party planned and counted (``order["dismissals_dropped"]``), never asked of the firm.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from records_contract import order_rules
from records_contract.order_facts import (
    CASE_CLASSES,
    CASE_FIELDS,
    KINDS,
    Facts,
    case_of,
    kind_of,
    on_page,
    only,
    quoted,
    same,
    spellings,
)
from records_contract.order_facts import cite as _cite
from records_contract.order_facts import named as _named
from records_contract.order_facts import on_page_of as _on_page
from records_contract.order_read import ANSWER_MODES, READ_KEYS, SET_KEYS, is_v4, read_of

#: 3 (2026-12-13): a v4 read is carried as ``read`` with no lines; scope names two parties share are
#: ``ambiguous``; Does, dropped roles, typed doubts and notes are carried.
SCHEMA = 3
PLANNED, NOT_PLANNED = "planned", "not_planned"
#: A check failed: the read goes back to the agent once, then the request holds.
CHECK_FAILED = "order_check_failed"
#: The agent said it is unsure of who the parties are: the request holds.
AGENT_UNSURE = "agent_unsure"
#: More lines than the cap: the request holds.
TOO_MANY_LINES = "too_many_lines"
HELD = (CHECK_FAILED, AGENT_UNSURE, TOO_MANY_LINES)

# The checks' codes, each named in the tried line of a failed check.
SHAPE = "answer_shape"
QUOTE_NOT_FOUND = "quote_not_found"
PARTY_DROPPED = "party_dropped"
CLIENT_PLANNED = "client_planned"
COUNT_DIFFERS = "stated_count_differs"
SET_TYPE_UNKNOWN = "set_type_unknown"
#: Kept for orders made before roles were dropped rather than failed (2026-12-13): no check gives it now.
ROLE_UNKNOWN = "role_unknown"
NO_PARTY = "no_party_planned"
PROBLEMS = (SHAPE, QUOTE_NOT_FOUND, PARTY_DROPPED, CLIENT_PLANNED, COUNT_DIFFERS, SET_TYPE_UNKNOWN, ROLE_UNKNOWN,
            NO_PARTY)  # fmt: skip

#: Why a party is left out, and the fixed words the reply says for it.
REASONS = {
    "dismissed": "the court file shows a dismissal for them",
    "dismissal_unfiled": "a dismissal of them has been signed and is not yet filed",
    "dismissal_filing_unknown": "a request for dismissal of them appears in the file",
    "our_client": "they are our client",
    "not_requested": "your request does not ask for them",
    "not_a_defendant": "they are not a defendant in the complaint",
}
#: A reason that must carry a quote from the matter's papers (a filed paper, the correspondence that shows a
#: dismissal signed and not yet filed, or a request for dismissal whose filing the file does not show).
QUOTED_REASONS = ("dismissed", "dismissal_unfiled", "dismissal_filing_unknown")
#: A v5 read's cell table (``table_of``).
TABLE_KEYS = ("refs", "cells", "passing")
#: Why a party is left out when the request does not ask for it.
NOT_REQUESTED = "not_requested"
ANSWER_KEYS = (
    "complaint", "caption_names", "defendants", "our_client", "scope", "excluded", "dismissals",
    "doe_amendments", "unsure",
)  # fmt: skip


# -- the checks --------------------------------------------------------------------------------------------


def _shape(answer: Any) -> bool:
    if not isinstance(answer, dict) or any(k not in answer for k in ANSWER_KEYS):
        return False
    lists = ("caption_names", "defendants", "our_client", "excluded", "dismissals", "doe_amendments", "unsure")
    scope = answer["scope"]
    return (
        isinstance(answer["complaint"], dict)
        and all(isinstance(answer[k], list) for k in lists)
        and all(isinstance(d, dict) and isinstance(d.get("name"), str) for d in answer["defendants"])
        and all(isinstance(e, dict) and isinstance(e.get("name"), str) for e in answer["excluded"])
        and all(isinstance(e, dict) and isinstance(e.get("name"), str) for e in _not_a_party(answer))
        and isinstance(scope, dict)
        and (scope.get("parties") == "all" or isinstance(scope.get("parties"), list))
        and (
            isinstance(answer.get("cells"), list) if is_v5(answer)
            else read_of(answer) is not None if is_v4(answer) else isinstance(scope.get("set_types"), list)
        )
    )  # fmt: skip


def _not_a_party(answer: dict[str, Any]) -> list[Any]:
    """The read's names that are not parties, each with a reason (optional; [] when not given)."""
    got = answer.get("not_a_party")
    return got if isinstance(got, list) else [] if got is None else [got]


def _ruled(
    answer: dict[str, Any], facts: Facts, seconds: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[str]]:
    """The read with the party rules applied (module doc), and the note lines they give: Doe designations out
    of the defendants and the exclusions; each quoted dismissal as the rule reads it with the second read of it
    (``seconds``: by party name, the dismissal:b read of the cited page, or absent; order_rules ``dismissal``);
    a claim the rule does not confirm leaves the party planned (a read whose sets the kind decides) or is kept
    for ``_quotes`` to fail; a party a signed, unfiled dismissal shows planned with a note when the request
    names it."""
    defendants = [d for d in answer["defendants"] if not order_rules.doe(d["name"])]
    # Every party the read names, a defendant or a party it left out: a name the request gives is resolved among
    # all of them, so a party read A lists only as left out is still the one the request picks.
    names: list[str] = []
    for n in [d["name"] for d in defendants] + [e["name"] for e in answer["excluded"]]:
        if not order_rules.doe(n) and n not in names:
            names.append(n)
    excluded, notes, dropped, kept = [], [], [], []
    for e in answer["excluded"]:
        if order_rules.doe(e["name"]):
            continue
        if e.get("reason") in QUOTED_REASONS:
            second = (seconds or {}).get(e["name"])
            verdict = order_rules.dismissal(e, facts.pages, e["name"], second, facts.emails)
            if verdict is None and _found_none(second):
                dropped.append(e["name"])  # the second read found no dismissing sentence: the claim is dropped
                continue
            # A dismissal not confirmed (FILED_UNKNOWN: no second read, the reads naming different acts, no mark)
            # never leaves a party out (addendum B1): planned, with the "could not be confirmed" note. One shown
            # signed and not filed is planned with its note only when the request names that party.
            if verdict == order_rules.FILED_UNKNOWN or (
                verdict in order_rules.NOTES
                and order_rules.unfiled_planned(e["name"], answer["scope"]["parties"], names)
            ):
                notes.append(order_rules.NOTES[verdict].format(name=e["name"]))
                kept.append(e["name"])
                continue
            e = {**e, "reason": verdict or e["reason"], "shows": verdict}
        excluded.append(e)
    known = {d["name"] for d in defendants}
    defendants += [_defendant_of(answer, n) for n in dropped + kept if n not in known]
    return {**answer, "defendants": defendants, "excluded": excluded, "dismissals_dropped": dropped}, notes


def _found_none(second: Any) -> bool:
    """A second read that found no sentence dismissing the party (``act`` none, or no quote): the claim is dropped.
    A rule verdict of none for any other reason (read A's own quote not on its page) is read A's error, which the
    quote check fails."""
    return isinstance(second, dict) and (second.get("act") == "none" or not str(second.get("quote") or "").strip())


def _defendant_of(answer: dict[str, Any], name: str) -> dict[str, Any]:
    """A party whose dismissal claim was dropped, as a defendant: the read's own entry for it when it listed
    one, else its caption name on the complaint's caption page."""
    for d in answer["defendants"]:
        if same(d["name"], name):
            return d
    return {"name": name, **{k: answer["complaint"].get(k) for k in ("file_id", "page")}, "quote": name}


def _quotes(answer: dict[str, Any], facts: Facts) -> list[str]:
    """(a) Every quote on its cited page; every name inside its own quote; every request quote in the request;
    every quoted exclusion showing a dismissal of that party (order_rules ``dismissal``)."""
    cap = answer["complaint"]
    bad = not _on_page(facts, cap)
    bad |= any(not isinstance(n, str) or not _on_page(facts, {**cap, "quote": n}) for n in answer["caption_names"])
    for d in answer["defendants"]:
        bad |= not _on_page(facts, d) or not _named(d["name"], str(d.get("quote")))
    for e in answer["excluded"]:
        if e.get("reason") in QUOTED_REASONS:
            bad |= e.get("shows") is None
        elif e.get("quote") is not None:
            bad |= not _on_page(facts, e)
    for x in answer["dismissals"] + answer["doe_amendments"]:
        bad |= not _on_page(facts, x)
    scope = answer["scope"]
    bad |= not quoted(scope.get("quote"), facts.request)
    stated = scope.get("stated_count")
    if stated is not None:
        bad |= not (
            isinstance(stated, dict) and type(stated.get("n")) is int and quoted(stated.get("quote"), facts.request)
        )
    return [QUOTE_NOT_FOUND] if bad else []


def ambiguous(answer: dict[str, Any]) -> list[str]:
    """The scope's party names that fit more than one defendant and pick none (``only``): "Smith" of two Smiths.
    The order keeps them (``order["ambiguous"]``) and the kind asks the firm. None for a read whose sets the
    kind decides (``whole``): its scope covers every eligible defendant."""
    scope = answer["scope"]["parties"]
    if scope == "all" or whole(answer):
        return []
    names = order_rules.named(d["name"] for d in answer["defendants"])
    return [s for s in scope if isinstance(s, str) and only(s, names) is None
            and sum(same(s, n) for n in names) > 1]  # fmt: skip


def _accounted(name: str, names: list[str]) -> bool:
    return any(same(name, n) for n in names)


def whole(answer: dict[str, Any]) -> bool:
    """A read whose sets the kind that makes them decides (v4 or v5): the order plans every eligible defendant
    (not our client, not a Doe, not dismissed) and the kind's decision of which sets each gets keeps or drops
    them (packs/law_ca/documents/sets_decided.py). The scope's names and a "not requested" exclusion trim
    nothing: who gets a set is the decision's, made by two reads, never the scope's (design of #4611, section 7)."""
    return is_v4(answer) or is_v5(answer)


def planned(answer: dict[str, Any]) -> list[str]:
    """The parties the order covers: the read's defendants the scope covers ("all", or those it names, each
    name the one party it picks by ``only``; a name two defendants share keeps both, and is ``ambiguous``),
    less every party it leaves out and every Doe designation. A read whose sets the kind decides (``whole``):
    every defendant not left out for a reason other than "not requested"."""
    scope = "all" if whole(answer) else answer["scope"]["parties"]
    names = order_rules.named(d["name"] for d in answer["defendants"])
    left = [e["name"] for e in answer["excluded"] if not (whole(answer) and e.get("reason") == NOT_REQUESTED)]
    out: list[str] = []
    for name in names:
        if scope != "all" and not any(_picks(s, name, names) for s in scope):
            continue
        if _accounted(name, left) or _accounted(name, out):
            continue
        out.append(name)
    return out


def _picks(scope_name: Any, name: str, names: list[str]) -> bool:
    """A scope name covers a defendant: the one it picks, or every one it fits when it picks none."""
    if not isinstance(scope_name, str):
        return False
    one = only(scope_name, names)
    return one == name if one is not None else same(name, scope_name)


def _dropped(answer: dict[str, Any], facts: Facts, plan: list[str]) -> list[str]:
    """(b) Every defendant, caption name, Doe amendment's name, name code saw and record party is planned, left
    out with a reason, or not a party with a reason; Doe designations need neither."""
    left = [e["name"] for e in answer["excluded"] if e.get("reason") in REASONS]
    others = [e for e in _not_a_party(answer)]
    known = plan + left + [e["name"] for e in others if isinstance(e.get("reason"), str) and e["reason"].strip()]
    names = [d["name"] for d in answer["defendants"]] + [n for n in answer["caption_names"] if isinstance(n, str)]
    names += [str(x.get("name")) for x in answer["doe_amendments"] if x.get("name")]
    names += list(facts.record) + list(facts.seen)
    loose = [n for n in order_rules.named(names) if not _accounted(n, known)]
    bad = bool(loose) or any(e.get("reason") not in REASONS for e in answer["excluded"])
    bad |= any(not (isinstance(e.get("reason"), str) and e["reason"].strip()) for e in others)
    return [PARTY_DROPPED] if bad else []


def check(answer: Any, facts: Facts, seconds: dict[str, Any] | None = None) -> tuple[list[str], list[str]]:
    """The answer's problems (``PROBLEMS``, in that order) and the planned parties."""
    if not _shape(answer):
        return [SHAPE], []
    answer, _notes = _ruled(answer, facts, seconds)
    plan = planned(answer)
    problems = _quotes(answer, facts) + _dropped(answer, facts, plan)
    if any(_accounted(p, list(facts.clients)) for p in plan):
        problems.append(CLIENT_PLANNED)  # (c)
    stated = answer["scope"].get("stated_count")
    if isinstance(stated, dict) and stated.get("n") != len(plan) and not whole(answer):
        problems.append(COUNT_DIFFERS)  # (d); a whole read's count is the kind's to check against its lines
    if is_v5(answer):
        sets = [c.get("set") for c in answer["cells"] if isinstance(c, dict)]
        if any(s not in facts.set_types for s in sets):
            problems.append(SET_TYPE_UNKNOWN)
    elif is_v4(answer):
        sets = [e["set_type"] for e in (read_of(answer) or {"sets": []})["sets"]]
        if any(s not in facts.set_types for s in sets) or len(set(sets)) != len(sets):
            problems.append(SET_TYPE_UNKNOWN)
    else:
        sets = answer["scope"]["set_types"]
        if not sets or any(s not in facts.set_types for s in sets) or len(set(sets)) != len(sets):
            problems.append(SET_TYPE_UNKNOWN)
    if not plan:
        problems.append(NO_PARTY)
    return [p for p in PROBLEMS if p in problems], plan


def is_v5(answer: Any) -> bool:
    """A read of brief v5: it gives the cell table of which sets each party gets (``refs``, ``cells``,
    ``passing``) in place of the v4 entries."""
    return isinstance(answer, dict) and "cells" in answer


def table_of(answer: dict[str, Any]) -> dict[str, Any]:
    """A v5 read's cell table as given: the kind verifies it (packs/law_ca/documents/sets_decided.py ``table``)."""
    return {k: answer.get(k) if isinstance(answer.get(k), list) else [] for k in TABLE_KEYS}


# -- the order and its reply ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Request:
    ref: str
    text_sha256: str
    kind: str
    matter: str


def _sourced(d: dict[str, Any], facts: Facts, names: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A planned party's source, its verified roles (order_rules ``roles``, each on the kind's closed list) with
    each role's own source, its first role as ``role`` (None for none), and its kind when the read gave one its
    page holds; and the roles dropped, each ``{"value", "why"}``."""
    kept, dropped = order_rules.roles(d, facts.pages, names)
    dropped += [{"value": r["value"], "why": "not_a_role"} for r in kept if r["value"] not in facts.roles]
    roles = [{"value": r["value"], **_cite(r, facts)} for r in kept if r["value"] in facts.roles]
    return {"source": _cite(d, facts), "role": roles[0] if roles else None, "roles": roles,
            "kind": kind_of(d, facts)}, dropped  # fmt: skip


def build(req: Request, answer: dict[str, Any], facts: Facts, seconds: dict[str, Any] | None = None) -> dict[str, Any]:
    """The order: its ending, one line per party and set type (none for a v4 or v5 read: the kind decides them),
    the parties with their sources, and the problems code found (none when planned). ``seconds``: the second
    read of each claimed dismissal, by party name (``_ruled``)."""
    problems, plan = check(answer, facts, seconds)
    order: dict[str, Any] = {"v": SCHEMA, "request": {"ref": req.ref, "text_sha256": req.text_sha256},
                             "problems": problems, "lines": [], "parties": [], "excluded": []}  # fmt: skip
    if problems:
        return {**order, "ending": CHECK_FAILED}
    order["unsure"] = order_rules.unsure_of(answer["unsure"])
    if order_rules.holds(answer["unsure"]):
        return {**order, "ending": AGENT_UNSURE}
    raw_names = [d["name"] for d in answer["defendants"]] + [n for n in answer["caption_names"] if isinstance(n, str)]
    raw_names += [e["name"] for e in answer["excluded"]]
    ruled, notes = _ruled(answer, facts, seconds)
    read = read_of(ruled) if is_v4(ruled) and not is_v5(ruled) else None
    # A v4 order's lines are the kind's decision (module doc): the cap is checked on the sets the read names,
    # or every set the kind makes when it names none.
    # A v5 order's cap is checked on every set the kind makes: its cells decide.
    sets = list(ruled["scope"]["set_types"]) if not whole(ruled) else []
    widest = len(sets) or (len({e["set_type"] for e in read["sets"]}) if read else 0) or len(facts.set_types)
    if len(plan) * widest > facts.max_lines:
        return {**order, "ending": TOO_MANY_LINES}
    cited = {d["name"]: d for d in ruled["defendants"]}
    every = list(cited)
    order["parties"], order["roles_dropped"] = [], []
    for i, n in enumerate(plan, 1):
        sourced, dropped = _sourced(cited[n], facts, every)
        order["parties"].append({"id": f"p{i}", "name_as_printed": n, **sourced})
        order["roles_dropped"] += [{"party": n, **x} for x in dropped]
    order["lines"] = [
        {"n": i, "kind": req.kind, "matter": req.matter, "to_party": p["id"], "set_type": s}
        for i, (p, s) in enumerate(((p, s) for p in order["parties"] for s in sets), 1)
    ]
    # A whole read's party with no set is moved here by the kind's decision (sets_decided ``with_lines``).
    order["excluded"] = [
        {"name": e["name"], "reason": e["reason"]} for e in ruled["excluded"]
        if not (whole(ruled) and e["reason"] == NOT_REQUESTED)
    ]  # fmt: skip
    order["not_a_party"] = [{"name": e["name"], "reason": e["reason"]} for e in _not_a_party(ruled)]
    order["does"] = order_rules.does(raw_names)
    order["notes"] = ([order_rules.DOE_NOTE] if order["does"] else []) + notes
    order["scope_quote"] = ruled["scope"]["quote"]
    # The caption as a court form prints it: checked, kept verified or not, never a failure; and the caption's
    # first named defendant as printed (each caption name is on the caption's page: ``_quotes``).
    order["case"] = case_of(ruled.get("case"), facts)
    names = order_rules.named(n for n in ruled["caption_names"] if isinstance(n, str) and n.strip())
    order["caption"] = {"first_defendant": names[0] if names else "", "names": len(names)}
    form_read = ruled.get("form_interrogatories")
    order["form_read"] = dict(form_read) if isinstance(form_read, dict) else None
    # The v4 read as given, each value normalised (``read_of``): the kind decides the lines from it.
    order["read"] = table_of(ruled) if is_v5(ruled) else read
    order["ambiguous"] = ambiguous(ruled)
    stated = ruled["scope"].get("stated_count")
    order["stated_count"] = stated["n"] if isinstance(stated, dict) and type(stated.get("n")) is int else None
    order["dismissals_dropped"] = len(ruled.get("dismissals_dropped") or [])
    order["ending"] = NOT_PLANNED if len(plan) == 1 else PLANNED
    return order


def reply_lines(order: dict[str, Any]) -> list[str]:
    """The reply's fixed words: each party covered, then each party left out with its reason. A name that
    ends in its own period ("ROE HAULING, INC.") ends the sentence once."""
    if order["ending"] not in (PLANNED, NOT_PLANNED):
        return []
    names = [p["name_as_printed"] for p in order["parties"]]
    covers = "This covers: " + "; ".join(f"{i}. {n}" for i, n in enumerate(names, 1))
    out = [covers if covers.endswith(".") else covers + "."]
    out += [f"Not covered: {e['name']}, because {REASONS[e['reason']]}." for e in order["excluded"]]
    return out


#: The reply's two fixed lines, as a delivery record carries them to the seat (``reply_lines``' words).
_COVERS = re.compile(r"This covers: \d+\. [^;\n]+(?:; \d+\. [^;\n]+)*\.")
_NOT_COVERED = re.compile(r"Not covered: [^\n]+, because (?P<why>[^\n]+)\.")
#: The most reply lines one delivery record may carry: the covered line and every party left out.
MAX_REPLY_LINES = 40
#: The longest one reply line may be.
MAX_REPLY_LINE = 600


def checked_reply_lines(lines: Any) -> list[str]:
    """Reply lines a delivery record carries, each one ``reply_lines`` can write: one "This covers" line first,
    then "Not covered" lines whose reason is one of ``REASONS``' fixed words. ValueError on anything else, so
    a seat never relays words code did not write."""
    if not isinstance(lines, list) or not lines or len(lines) > MAX_REPLY_LINES:
        raise ValueError("reply lines: a list of 1 to 40 lines")
    if any(not isinstance(x, str) or len(x) > MAX_REPLY_LINE for x in lines):
        raise ValueError("reply lines: each a line of at most 600 characters")
    if not _COVERS.fullmatch(lines[0]):
        raise ValueError("reply lines: the first says what the work covers")
    for line in lines[1:]:
        m = _NOT_COVERED.fullmatch(line)
        if m is None or m.group("why") not in REASONS.values():
            raise ValueError("reply lines: each after the first names a party left out, with a fixed reason")
    return list(lines)


__all__ = [
    "AGENT_UNSURE",
    "ANSWER_KEYS",
    "ANSWER_MODES",
    "CASE_CLASSES",
    "CASE_FIELDS",
    "CHECK_FAILED",
    "HELD",
    "KINDS",
    "NOT_PLANNED",
    "PLANNED",
    "PROBLEMS",
    "READ_KEYS",
    "REASONS",
    "ROLE_UNKNOWN",
    "SCHEMA",
    "SET_KEYS",
    "TOO_MANY_LINES",
    "Facts",
    "Request",
    "ambiguous",
    "build",
    "case_of",
    "check",
    "checked_reply_lines",
    "is_v4",
    "is_v5",
    "table_of",
    "whole",
    "kind_of",
    "on_page",
    "only",
    "planned",
    "quoted",
    "read_of",
    "reply_lines",
    "same",
    "spellings",
]
