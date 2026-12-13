"""The request planner's work order: an agent reads the request; code checks the read and keeps the safety lines.

Captain's decision (2026-12-09): no more enumerating cases. Judgment goes to an agent and code keeps only
the safety lines. One agent read (packs/law_ca/work_order/job.py) returns a structured answer
(``ANSWER_KEYS``): the operative complaint and its caption's defendant block as printed, the defendants
each with a quote, our client, the request's scope (which parties, which set types, a stated number of
parties) with the request's own words, the parties it leaves out with a reason, the dismissals and Doe
amendments it saw, and anything it is unsure of. Code decides nothing a person would read the papers for;
it checks the answer and builds the order:

(a) every quote is found as printed (whitespace aside) on the cited page of the cited file, whose text code
    read itself and pinned by sha256 (a filed paper, or correspondence the listing holds: a dismissal signed
    and not yet filed is known only from an email); every request quote is in the request; a party's role,
    when the read gives one, is from the kind's closed list and its quote is on its page;
(b) no party is dropped in silence: every defendant the read lists, every name it says the caption prints
    (each on the caption's page as printed), every Doe amendment's name, and every party on the other side of the
    matter's own records is a line of the order or left out with a reason the reply says;
(c) our own client, from the matter's client record, is never planned;
(d) a number of parties the request states, with its quote, equals the planned count;
(e) one line per party and set type, from a closed list of set types; the reply's words are fixed; the
    number of lines is capped.

A failed check is ``order_check_failed`` (the runner's second agent may send the read back once, then the
request holds); an answer that is unsure of anything, or more lines than the cap, holds. Stdlib only.

TWO OPTIONAL READS, CHECKED AND NEVER FAILED (2026-12-13, form interrogatories on the court's form). Outside
``ANSWER_KEYS``, so an answer without them (a plan of briefs v2) passes as before:

* ``case``: the caption's county, case number and first plaintiff, and the kind of case (motor vehicle or
  other), each ``{"value", "file_id", "page", "quote"}``. Code keeps each with ``verified``: its quote is on
  its cited page and holds its value (``case_of``). An unverified value is kept unverified, never a failed
  check: only the court form that would print it holds on it (jobs/drafting/forms/caption.py).
* a defendant's ``kind`` (``KINDS``: a person or a company), with a quote, checked like a role; a kind not on
  the list or not on its page is dropped (None), never a failed check.

WHICH SETS EACH PARTY GETS, READ v4 (2026-12-13, PR #4611: one home for the sets). The read declares, in place
of ``scope.set_types`` and ``form_interrogatories``, one entry per set type the firm's words mention, a general
ask with no set named, and how an answer to the firm's question changes the request (``read_of`` is the shape,
each value normalised). Code here checks only the shape and the set types, and carries the read as given in
the order as ``order["read"]``: the order's lines are decided by the kind that makes the sets
(packs/law_ca/documents/sets_decided.py), which checks every quote against the firm's words. A v4 order leaves
``lines`` empty for that step to fill. ``only`` is the one rule for a name: it counts only when it picks exactly
one planned party; a scope name two defendants share is kept in ``order["ambiguous"]``, and the kind asks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from records_contract import set_names

#: 3 (2026-12-13): a v4 read is carried as ``read`` with no lines; scope names two parties share are
#: ``ambiguous``.
SCHEMA = 3
PLANNED, NOT_PLANNED = "planned", "not_planned"
#: A check failed: the read goes back to the agent once, then the request holds.
CHECK_FAILED = "order_check_failed"
#: The agent said it is unsure of something: the request holds.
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
ROLE_UNKNOWN = "role_unknown"
NO_PARTY = "no_party_planned"
PROBLEMS = (SHAPE, QUOTE_NOT_FOUND, PARTY_DROPPED, CLIENT_PLANNED, COUNT_DIFFERS, SET_TYPE_UNKNOWN, ROLE_UNKNOWN,
            NO_PARTY)  # fmt: skip

#: Why a party is left out, and the fixed words the reply says for it.
REASONS = {
    "dismissed": "the court file shows a dismissal for them",
    "dismissal_unfiled": "a dismissal of them has been signed and is not yet filed",
    "our_client": "they are our client",
    "not_requested": "your request does not ask for them",
    "not_a_defendant": "they are not a defendant in the complaint",
}
#: A reason that must carry a quote from the matter's papers (a filed paper, or the correspondence that shows a
#: dismissal signed and not yet filed).
QUOTED_REASONS = ("dismissed", "dismissal_unfiled")
ANSWER_KEYS = (
    "complaint", "caption_names", "defendants", "our_client", "scope", "excluded", "dismissals",
    "doe_amendments", "unsure",
)  # fmt: skip
#: The optional caption read (module doc): each field's value with its quote, checked on its page.
CASE_FIELDS = ("county", "case_number", "plaintiff_first", "case_class")
#: The kinds of case a court form's boxes differ by (the library ledger's court_form ``case_class``).
CASE_CLASSES = ("motor_vehicle", "other")
#: The kinds of party a defendant may be read as (the ledger's ``answering_kind``).
KINDS = ("person", "company")
#: The v4 read's keys (module doc): one entry per set type mentioned, a general ask, how an answer changes it.
READ_KEYS = ("sets", "general", "answer_mode")
#: Each v4 set entry's keys.
SET_KEYS = ("set_type", "for", "for_quote", "not_for", "not_for_quote")
#: How an answer to the firm's question changes the request's sets: adds to them, or replaces them.
ANSWER_MODES = ("adds", "replaces")

# -- names ------------------------------------------------------------------------------------------------

#: Words that never tell two names apart ("Inc", "the", a comma's order).
_FILLER = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())


def _words(name: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[a-z0-9]+", str(name).lower()) if w not in _FILLER)


def same(a: str, b: str) -> bool:
    """One party in two spellings: every distinctive word of one is in the other ("DOE, JANE" and "Jane
    Doe"; a surname alone as a record names its person)."""
    x, y = _words(a), _words(b)
    return bool(x and y) and (x <= y or y <= x)


def _flat(text: str) -> str:
    return set_names.norm(text)


def only(name: Any, parties: list[str] | tuple[str, ...]) -> str | None:
    """The one planned party a written or declared name picks, or None when it picks none or more than one.
    Every distinctive word of one spelling is in the other (``same``); where two parties both fit, the one
    whose words are exactly the name's settles it ("John Smith" of JOHN SMITH and JOHN SMITH TRUCKING), and a
    name two parties share with nothing to tell them apart ("Smith") picks none: the firm is asked, never
    guessed."""
    if not isinstance(name, str) or not _words(name):
        return None
    fits = [p for p in parties if same(name, p)]
    if len(fits) == 1:
        return fits[0]
    exact = [p for p in fits if _words(p) == _words(name)]
    return exact[0] if len(exact) == 1 else None


def spellings(name: str) -> list[str]:
    """A name as printed, and a "SURNAME, GIVEN" name given name first."""
    parts = [p.strip() for p in str(name).split(",")]
    return [name, f"{parts[1]} {parts[0]}"] if len(parts) == 2 and all(parts) else [name]


# -- the facts code read itself ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """What code holds to check an answer against: the request's text, each opened file's pages (its text
    as code read it, split at form feeds) and sha256, the matter's other-side and client records, the set
    types the kind makes, the cap on lines, and the roles a planned party may carry (the kind's closed list;
    none declared, no role passes)."""

    request: str
    pages: dict[str, list[str]]
    sha256: dict[str, str]
    record: tuple[str, ...]
    clients: tuple[str, ...]
    set_types: tuple[str, ...]
    max_lines: int
    roles: tuple[str, ...] = ()


def on_page(pages: list[str] | None, page: Any, quote: Any) -> bool:
    """Whether ``quote`` is printed (whitespace and case aside) on page ``page`` (from 1) of a file whose text
    code read itself, ``pages`` split at form feeds. The one quote check: the work order's, and the law pack's
    cited values (packs/law_ca/documents/cited.py)."""
    if pages is None or type(page) is not int or not 1 <= page <= len(pages) or not isinstance(quote, str):
        return False
    return bool(_flat(quote)) and _flat(quote) in _flat(pages[page - 1])


def _on_page(facts: Facts, cite: Any) -> bool:
    if not isinstance(cite, dict):
        return False
    return on_page(facts.pages.get(str(cite.get("file_id"))), cite.get("page"), cite.get("quote"))


def _in_request(facts: Facts, quote: Any) -> bool:
    return quoted(quote, facts.request)


def _named(name: str, quote: str) -> bool:
    return any(_flat(s) in _flat(quote) for s in spellings(name))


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
        and isinstance(scope, dict)
        and (scope.get("parties") == "all" or isinstance(scope.get("parties"), list))
        and (read_of(answer) is not None if is_v4(answer) else isinstance(scope.get("set_types"), list))
    )


# -- the v4 read ---------------------------------------------------------------------------------------------


def is_v4(answer: Any) -> bool:
    """A read of brief v4: it declares ``sets`` (module doc) in place of ``scope.set_types``."""
    return isinstance(answer, dict) and "sets" in answer


_BAD = object()


def _quote(value: Any) -> Any:
    """A quote: a string kept as given ("" is none), None, or a wrong shape."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return value if isinstance(value, str) else _BAD


def _who(value: Any) -> Any:
    """A list of parties: "all" in any case or spacing, a list of names trimmed (blank names dropped), None for
    "", [] and null; a wrong shape otherwise."""
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        return "all" if value.strip().lower() == "all" else _BAD
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        return _BAD
    names = [" ".join(v.split()) for v in value if v.strip()]
    if any(n.lower() == "all" for n in names):
        return "all" if len(names) == 1 else _BAD
    return names or None


def _entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("set_type"), str):
        return None
    out = {"set_type": raw["set_type"].strip(), "for": _who(raw.get("for")), "for_quote": _quote(raw.get("for_quote")),
           "not_for": _who(raw.get("not_for")), "not_for_quote": _quote(raw.get("not_for_quote"))}  # fmt: skip
    return None if any(v is _BAD for v in out.values()) else out


def read_of(answer: Any) -> dict[str, Any] | None:
    """The v4 read (``READ_KEYS``) with every value normalised, or None when its shape is wrong (the planner's
    run then goes once more, never a question to the firm):

    * ``sets``: a list (possibly empty) of ``{"set_type", "for", "for_quote", "not_for", "not_for_quote"}``;
      "for" and "not_for" are "all" (any case, any spacing), a list of names trimmed, or None for "", [] and
      null; a quote is a string or None ("" is None). Quotes are kept as given: compare them with ``quoted``
      (``set_names.norm``).
    * ``general``: None, or ``{"for": "all" | [names] | None, "quote": str | None}``: the firm asked for
      discovery without naming sets.
    * ``answer_mode``: None, "adds" or "replaces" (any case)."""
    if not isinstance(answer, dict) or not isinstance(answer.get("sets"), list):
        return None
    sets = [_entry(e) for e in answer["sets"]]
    if any(e is None for e in sets):
        return None
    general_raw, general = answer.get("general"), None
    if isinstance(general_raw, dict):
        general = {"for": _who(general_raw.get("for")), "quote": _quote(general_raw.get("quote"))}
        if any(v is _BAD for v in general.values()):
            return None
    elif general_raw not in (None, "", False):
        return None
    mode = answer.get("answer_mode")
    mode = mode.strip().lower() if isinstance(mode, str) else mode
    if mode in ("", None):
        mode = None
    elif mode not in ANSWER_MODES:
        return None
    return {"sets": sets, "general": general, "answer_mode": mode}


def quoted(quote: Any, words: str) -> bool:
    """Whether a planner's quote is in the firm's words, compared after ``set_names.norm`` (line breaks, curly
    quotes and dashes, spacing and case aside)."""
    return isinstance(quote, str) and bool(set_names.norm(quote)) and set_names.norm(quote) in set_names.norm(words)


def ambiguous(answer: dict[str, Any]) -> list[str]:
    """The scope's party names that fit more than one defendant and pick none (``only``): "Smith" of two Smiths.
    The order keeps them (``order["ambiguous"]``) and the kind asks the firm."""
    scope = answer["scope"]["parties"]
    if scope == "all":
        return []
    names = [d["name"] for d in answer["defendants"]]
    return [s for s in scope if isinstance(s, str) and only(s, names) is None
            and sum(same(s, n) for n in names) > 1]  # fmt: skip


def _quotes(answer: dict[str, Any], facts: Facts) -> list[str]:
    """(a) Every quote on its cited page; every name inside its own quote; every request quote in the request."""
    cap = answer["complaint"]
    bad = not _on_page(facts, cap)
    bad |= any(not isinstance(n, str) or not _on_page(facts, {**cap, "quote": n}) for n in answer["caption_names"])
    for d in answer["defendants"]:
        bad |= not _on_page(facts, d) or not _named(d["name"], str(d.get("quote")))
    for e in answer["excluded"]:
        if e.get("reason") in QUOTED_REASONS or e.get("quote") is not None:
            bad |= not _on_page(facts, e)
    for x in answer["dismissals"] + answer["doe_amendments"]:
        bad |= not _on_page(facts, x)
    scope = answer["scope"]
    bad |= not _in_request(facts, scope.get("quote"))
    stated = scope.get("stated_count")
    if stated is not None:
        bad |= not (
            isinstance(stated, dict) and type(stated.get("n")) is int and _in_request(facts, stated.get("quote"))
        )
    return [QUOTE_NOT_FOUND] if bad else []


def _roles(answer: dict[str, Any], facts: Facts) -> list[str]:
    """A defendant's role, when the read gives one: a value from the kind's closed list (``Facts.roles``), with
    a quote on its cited page like any other. A role the papers do not settle is left out by the read, or said
    in ``unsure``; it is never guessed here."""
    out = []
    for d in answer["defendants"]:
        role = d.get("role")
        if role is None:
            continue
        if not isinstance(role, dict) or role.get("value") not in facts.roles:
            out.append(ROLE_UNKNOWN)
        elif not _on_page(facts, role):
            out.append(QUOTE_NOT_FOUND)
    return out


def _accounted(name: str, names: list[str]) -> bool:
    return any(same(name, n) for n in names)


def planned(answer: dict[str, Any]) -> list[str]:
    """The parties the order covers: the read's defendants the scope covers ("all", or those it names, each
    name the one party it picks by ``only``; a name two defendants share keeps both, and is ``ambiguous``),
    less every party it leaves out."""
    scope = answer["scope"]["parties"]
    names = [d["name"] for d in answer["defendants"]]
    out = []
    for d in answer["defendants"]:
        name = d["name"]
        if scope != "all" and not any(_picks(s, name, names) for s in scope):
            continue
        if _accounted(name, [e["name"] for e in answer["excluded"]]) or _accounted(name, out):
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
    """(b) Every defendant, caption name, Doe amendment's name and record party is planned or left out."""
    left = [e["name"] for e in answer["excluded"] if e.get("reason") in REASONS]
    known = plan + left
    names = [d["name"] for d in answer["defendants"]] + [n for n in answer["caption_names"] if isinstance(n, str)]
    names += [str(x.get("name")) for x in answer["doe_amendments"] if x.get("name")]
    names += list(facts.record)
    loose = [n for n in names if not _accounted(n, known)]
    bad = bool(loose) or any(e.get("reason") not in REASONS for e in answer["excluded"])
    return [PARTY_DROPPED] if bad else []


def check(answer: Any, facts: Facts) -> tuple[list[str], list[str]]:
    """The answer's problems (``PROBLEMS``, in that order) and the planned parties."""
    if not _shape(answer):
        return [SHAPE], []
    plan = planned(answer)
    problems = _quotes(answer, facts) + _dropped(answer, facts, plan) + _roles(answer, facts)
    if any(_accounted(p, list(facts.clients)) for p in plan):
        problems.append(CLIENT_PLANNED)  # (c)
    stated = answer["scope"].get("stated_count")
    if isinstance(stated, dict) and stated.get("n") != len(plan):
        problems.append(COUNT_DIFFERS)  # (d)
    if is_v4(answer):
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


# -- the order and its reply ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Request:
    ref: str
    text_sha256: str
    kind: str
    matter: str


def _cite(x: dict[str, Any], facts: Facts) -> dict[str, Any]:
    return {k: x[k] for k in ("file_id", "page", "quote")} | {"sha256": facts.sha256[str(x["file_id"])]}


def _sourced(d: dict[str, Any], facts: Facts) -> dict[str, Any]:
    """A planned party's source, its role with the role's own source (None when the read gave none), and its
    kind (person or company) when the read gave one its page holds (``kind_of``)."""
    role = d.get("role")
    return {
        "source": _cite(d, facts),
        "role": None if role is None else {"value": role["value"], **_cite(role, facts)},
        "kind": kind_of(d, facts),
    }


def _holds(cite: Any, facts: Facts) -> bool:
    """A value read with its quote: its quote on its cited page, and the value inside that quote."""
    if not isinstance(cite, dict) or not isinstance(cite.get("value"), str) or not _flat(cite["value"]):
        return False
    return _on_page(facts, cite) and _flat(cite["value"]) in _flat(str(cite.get("quote")))


def kind_of(d: dict[str, Any], facts: Facts) -> str | None:
    """A defendant's kind (``KINDS``) when the read gave one whose quote is on its page; None otherwise."""
    k = d.get("kind")
    if not isinstance(k, dict) or k.get("value") not in KINDS or not _on_page(facts, k):
        return None
    return str(k["value"])


def case_of(raw: Any, facts: Facts) -> dict[str, Any]:
    """The caption read (module doc), each field ``{"value", "verified"}`` with its source when verified. A
    field the read did not give is left out; the kind of case is kept only from its list. Never a failure."""
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for field in CASE_FIELDS:
        cite = raw.get(field)
        if not isinstance(cite, dict) or not isinstance(cite.get("value"), str):
            continue
        value = " ".join(cite["value"].split())
        if field == "case_class":
            ok = value in CASE_CLASSES and _on_page(facts, cite)
        else:
            ok = _holds(cite, facts)
        out[field] = {"value": value, "verified": ok, **(_cite(cite, facts) if ok else {})}
    return out


def build(req: Request, answer: dict[str, Any], facts: Facts) -> dict[str, Any]:
    """The order: its ending, one line per party and set type, the parties with their sources, and the
    problems code found (none when planned)."""
    problems, plan = check(answer, facts)
    order: dict[str, Any] = {"v": SCHEMA, "request": {"ref": req.ref, "text_sha256": req.text_sha256},
                             "problems": problems, "lines": [], "parties": [], "excluded": []}  # fmt: skip
    if problems:
        return {**order, "ending": CHECK_FAILED}
    if answer["unsure"]:
        return {**order, "ending": AGENT_UNSURE}
    read = read_of(answer) if is_v4(answer) else None
    # A v4 order's lines are the kind's decision (module doc): the cap is checked on the sets the read names,
    # or every set the kind makes when it names none.
    sets = list(answer["scope"]["set_types"]) if read is None else []
    widest = len(sets) or len({e["set_type"] for e in read["sets"]} if read else ()) or len(facts.set_types)
    if len(plan) * widest > facts.max_lines:
        return {**order, "ending": TOO_MANY_LINES}
    cited = {d["name"]: d for d in answer["defendants"]}
    order["parties"] = [
        {"id": f"p{i}", "name_as_printed": n, **_sourced(cited[n], facts)} for i, n in enumerate(plan, 1)
    ]
    order["lines"] = [
        {"n": i, "kind": req.kind, "matter": req.matter, "to_party": p["id"], "set_type": s}
        for i, (p, s) in enumerate(((p, s) for p in order["parties"] for s in sets), 1)
    ]
    order["excluded"] = [{"name": e["name"], "reason": e["reason"]} for e in answer["excluded"]]
    order["scope_quote"] = answer["scope"]["quote"]
    # The caption as a court form prints it (module doc): checked, kept verified or not, never a failure; and
    # the caption's first defendant as printed (each caption name is on the caption's page: ``_quotes``).
    order["case"] = case_of(answer.get("case"), facts)
    names = [n for n in answer["caption_names"] if isinstance(n, str) and n.strip()]
    order["caption"] = {"first_defendant": names[0] if names else "", "names": len(names)}
    # Who the court's form interrogatories are wanted for, as the read declares it, carried as given: the kind
    # that makes them checks its quotes against the request (packs/law_ca/documents/planned.py ``form_wanted``).
    form_read = answer.get("form_interrogatories")
    order["form_read"] = dict(form_read) if isinstance(form_read, dict) else None
    # The v4 read as given, each value normalised (``read_of``): the kind decides the lines from it.
    order["read"] = read
    order["ambiguous"] = ambiguous(answer)
    order["ending"] = NOT_PLANNED if len(plan) == 1 else PLANNED
    return order


def reply_lines(order: dict[str, Any]) -> list[str]:
    """The reply's fixed words: each party covered, then each party left out with its reason."""
    if order["ending"] not in (PLANNED, NOT_PLANNED):
        return []
    names = [p["name_as_printed"] for p in order["parties"]]
    out = ["This covers: " + "; ".join(f"{i}. {n}" for i, n in enumerate(names, 1)) + "."]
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
    "READ_KEYS",
    "SCHEMA",
    "SET_KEYS",
    "ambiguous",
    "is_v4",
    "only",
    "quoted",
    "read_of",
    "CASE_CLASSES",
    "CASE_FIELDS",
    "KINDS",
    "CHECK_FAILED",
    "HELD",
    "NOT_PLANNED",
    "PLANNED",
    "PROBLEMS",
    "REASONS",
    "ROLE_UNKNOWN",
    "TOO_MANY_LINES",
    "Facts",
    "Request",
    "build",
    "case_of",
    "check",
    "checked_reply_lines",
    "kind_of",
    "on_page",
    "planned",
    "reply_lines",
    "same",
    "spellings",
]
