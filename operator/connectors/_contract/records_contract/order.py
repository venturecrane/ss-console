"""The request planner's work order: who and what a request covers, decided by code (design v2, 2026-12-09).

A request becomes an order: one line per party the work covers, or a held ending before any line runs. Code
decides every field; a model only points at the complaint's defendant block, and code admits that block
before any name is cut from it (packs/law_ca/work_order/block.py). This module is the shared half: the
endings, the differences code can see, the order's shape and every word of the reply's covered-party list.
Stdlib only.

Endings:

* ``planned``: an order with at least one line, one per party.
* ``not_planned``: only when code's own read shows exactly one party and the one kind. The kind runs as
  it does today.
* held ``scope_without_parties``: the request's scope is many parties (an every, defense or only
  pattern, a number of defendants above one, or two or more party names in its sending words) and no party
  list was admitted. Nothing is drafted on a guess.
* held ``party_unknown``: a list was admitted, but the shared party rules (records_contract.parties) stop
  on the request against it (a near miss, one phrase naming two parties, none of several named), a name
  cut from it still carries a stray number, or our client defends and is not found on it.
* held ``stated_count_differs``: the request states a number of defendants ("all four defendants", "both
  defendants") that is not the count the order would cover.
* held ``parties_unread``: no list was admitted, the scope is not many, and the matter's records do not
  show exactly one party: code cannot show one party, so it does not say one.
* held ``doe_amendment_unread``: a Doe amendment is on file and code could not read the true name it gives.

The order never covers our own client: a name the matter's client record names is removed by code.

Differences code can see (each a fixed reply line, never a change to the order):

* ``party_not_in_records`` / ``record_party_not_in_caption``: the admitted names against the matter's own
  party records, by the shared ``same`` rule, only when the block split cleanly into whole parties.
* ``dismissal_on_file``: a dismissal paper is on file. Until code reads dismissals the order still covers
  every admitted defendant, and the reply names the paper; a party is never dropped on it.

There is no question to the firm here: until the firm's answer can be read back, every difference is a
reply line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import parties, party_phrase
from .party_words import Undecided

SCHEMA = 1
PLANNED, NOT_PLANNED = "planned", "not_planned"
SCOPE_WITHOUT_PARTIES = "scope_without_parties"
PARTY_UNKNOWN = "party_unknown"
PARTIES_UNREAD = "parties_unread"
STATED_COUNT_DIFFERS = "stated_count_differs"
DOE_AMENDMENT_UNREAD = "doe_amendment_unread"
#: The endings that hold the request: nothing runs.
HELD = (SCOPE_WITHOUT_PARTIES, PARTY_UNKNOWN, STATED_COUNT_DIFFERS, PARTIES_UNREAD, DOE_AMENDMENT_UNREAD)
ENDINGS = (PLANNED, NOT_PLANNED, *HELD)

PARTY_NOT_IN_RECORDS = "party_not_in_records"
RECORD_PARTY_NOT_IN_CAPTION = "record_party_not_in_caption"
DISMISSAL_ON_FILE = "dismissal_on_file"
DIFFERENCES = (PARTY_NOT_IN_RECORDS, RECORD_PARTY_NOT_IN_CAPTION, STATED_COUNT_DIFFERS, DISMISSAL_ON_FILE)

# -- a stated number of parties ----------------------------------------------------------------------------

_NUMBER_WORDS = "one two three four five six seven eight nine ten".split()
_NUMBER = r"(?P<n>\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
#: A number of parties counts only tied to "defendants": never "parties", "them" or a count of sets.
_BOTH = re.compile(r"(?i)\bboth\s+(?:of\s+the\s+)?(?:named\s+)?defendants\b")
#: "the three defendants", "all four defendants", "4 named defendants".
_COUNTED = re.compile(r"(?i)\b" + _NUMBER + r"\s+(?:named\s+)?defendants\b")
#: An every-pattern the shared rules match on "parties" alone ("Both parties stipulated"): no defendant.
_PARTIES_ONLY = re.compile(r"(?i)\b(?:both|all|each|every)\s+(?:of\s+the\s+)?(?:named\s+)?parties\b")


def _value(word: str) -> int:
    w = word.lower()
    return _NUMBER_WORDS.index(w) + 1 if w in _NUMBER_WORDS else int(w)


def stated_counts(text: str) -> list[int]:
    """Every number of defendants the request states, in its order ("both defendants" is two); []
    when it states none."""
    found: list[tuple[int, int]] = [(m.start(), 2) for m in _BOTH.finditer(text or "")]
    found += [(m.start(), _value(m.group("n"))) for m in _COUNTED.finditer(text or "")]
    return [n for _at, n in sorted(found)]


def _words_of(n: int) -> str:
    return _NUMBER_WORDS[n - 1] if 1 <= n <= len(_NUMBER_WORDS) else str(n)


# -- the request's scope -----------------------------------------------------------------------------------


def for_rules(text: str) -> str:
    """The request as the shared rules read it here: without its signature or quoted reply, and with an
    every-pattern on "parties" alone blanked ("Both parties stipulated" serves no defendant)."""
    return _PARTIES_ONLY.sub(lambda m: " " * len(m.group(0)), parties.request_body(text))


def _reads_as_party(text: str, item: list[tuple[str, int, int]]) -> bool:
    bare = party_phrase._bare(item)
    words = [w for w, _a, _b in bare]
    if not words or any(w in party_phrase.NOT_PARTY for w in words):
        return False
    printed = text[bare[0][1] : bare[-1][2]].split()
    capitals = len(printed) >= 2 and all(p[:1].isupper() for p in printed if p.lower() not in parties._STOP)
    return words[-1] in party_phrase.ENDS or words[0] in party_phrase.TITLES or capitals


def names_in_words(text: str) -> int:
    """How many items of the request's sending words ("to A and B") read as a party: an entity word or a
    suffix last, a title first, or two capitalized words or more. Capitals alone in other words count
    nothing."""
    return sum(1 for items in party_phrase._lists(text) for it in items if _reads_as_party(text, it))


def scope_many(request: str, record: tuple[str, ...]) -> bool:
    """Whether the request's own words cover many parties: an every, defense or only pattern, a number of
    defendants above one, two or more party names in its sending words, or more than one of the matter's
    record parties named (one phrase that could be two counts as many)."""
    body = for_rules(request)
    if parties._EVERY.search(body) or parties._DEFENSE.search(body) or parties._ONLY.search(body):
        return True
    if any(n > 1 for n in stated_counts(body)) or names_in_words(body) > 1:
        return True
    if not record:
        return False
    try:
        return len(parties.named_in(body, parties.candidates(list(record)))) > 1
    except parties.PartyUnknown:
        return True


# -- the admitted block, and the order ---------------------------------------------------------------------


@dataclass(frozen=True)
class Admitted:
    """The complaint's defendant block as code admitted it: the names' text between the "v." mark and the
    role word, the role word, and where it is printed (file, its text's sha256, page)."""

    block: str
    role: str
    file_id: str
    sha256: str
    page: int
    quote: str


def _given_first(name: str) -> str:
    got = parties._surname_first(name)
    return name if got is None else f"{got[0]} {got[1]}"


def _record_match(name: str, record: tuple[str, ...]) -> str | None:
    return next((r for r in record if parties.same(name, r)), None)


def block_parties(admitted: Admitted, record: tuple[str, ...], doe_names: tuple[str, ...] = ()) -> list[str] | None:
    """Every party the admitted block names, cut the old way (``split``: DOES and descriptions dropped, the
    record deciding a value code cannot split); None when the block does not split cleanly into whole
    parties, so nothing is said about which of them the records lack."""
    try:
        return [n for v in (admitted.block, *doe_names) for n in parties.split(v, record)]
    except Undecided:
        return None


def cross_check(names: list[str], record: tuple[str, ...]) -> list[dict[str, Any]]:
    """The admitted names against the matter's party records: a name in one and not the other is a
    difference. Never a change to the order. No records: nothing to compare, no difference."""
    if not record:
        return []
    out = [{"code": PARTY_NOT_IN_RECORDS, "party": n} for n in names if _record_match(n, record) is None]
    out += [
        {"code": RECORD_PARTY_NOT_IN_CAPTION, "record": r} for r in record if not any(parties.same(r, n) for n in names)
    ]
    return out


def count_check(stated: list[int], admitted: int) -> list[dict[str, Any]]:
    """The first number of defendants the request states that is not the order's count."""
    off = next((n for n in stated if n != admitted), None)
    return [] if off is None else [{"code": STATED_COUNT_DIFFERS, "stated": off, "admitted": admitted}]


@dataclass(frozen=True)
class Request:
    """What the order is planned from: the request's text, the kind the seat job is, the matter, the sets the
    request asks for (read by the kind's own code) and the matter's other-side party records."""

    ref: str
    text: str
    text_sha256: str
    kind: str
    matter: str
    takes_party: bool
    sets: tuple[str, ...] = ()
    record: tuple[str, ...] = ()
    ours_defend: bool = False
    clients: tuple[str, ...] = ()  # the matter's client record: never a party the order covers
    doe_names: tuple[str, ...] = ()  # true names Doe amendments on file give, read by code
    doe_unread: bool = False  # a Doe amendment on file whose true name code could not read
    dismissals: tuple[str, ...] = ()  # the names of dismissal papers on file


def _party(i: int, name: str, admitted: Admitted | None, record: tuple[str, ...]) -> dict[str, Any]:
    source = (
        {"file_id": admitted.file_id, "sha256": admitted.sha256, "page": admitted.page, "quote": admitted.quote}
        if admitted is not None
        else {"record": True}
    )
    return {
        "id": f"p{i}",
        "name_as_printed": name,
        "short_name": _given_first(name),
        "role": admitted.role if admitted is not None else "",
        "source": source,
        "record_match": _record_match(name, record),
        "notes": [],
    }


def _order(req: Request, ending: str, names: list[str], admitted: Admitted | None, **more: Any) -> dict[str, Any]:
    plan = [_party(i, n, admitted, req.record) for i, n in enumerate(names, 1)]
    lines = []
    if ending == PLANNED:
        evidence = "caption_block" if admitted is not None else "record"
        lines = [
            {"n": i, "kind": req.kind, "matter": req.matter, "to_party": p["id"], "sets": list(req.sets),
             "evidence": {"party": evidence, "sets": "request_words"}}
            for i, p in enumerate(plan, 1)
        ]  # fmt: skip
    return {
        "v": SCHEMA,
        "request": {"ref": req.ref, "text_sha256": req.text_sha256},
        "ending": ending,
        "lines": lines,
        "parties": plan,
        "stated_count": more.get("stated"),
        "rules_applied": [],
        "differences": more.get("differences", []),
        "why": more.get("why", ""),
    }


#: How the shared rules say a request names none of several defendants.
_NAMES_NONE = "the request names none of the caption's defendants"
#: A number left in a name cut from the block: a line number or a column mark, never a party's.
_STRAY_NUMBER = re.compile(r"(?<![\w-])\d{1,3}(?![\w-])")


def _values(req: Request, admitted: Admitted) -> list[str]:
    """The caption values the shared rules read: the admitted block, and each true name a Doe amendment on
    file gives (a defendant added to the action after the complaint)."""
    return [admitted.block, *req.doe_names]


def _parties_of(req: Request, admitted: Admitted, body: str, stated: list[int]) -> list[str]:
    """The parties the request covers on the admitted block, by the shared ``resolve`` and every stop it
    makes. Only where it stops because the request names none of several defendants and the request states
    a number of defendants above one ("all four defendants") is that every defendant; the number is then
    held to the count (``plan``)."""
    try:
        got = parties.resolve(body, _values(req, admitted), req.ours_defend, req.record)
    except parties.PartyUnknown as exc:
        if not (str(exc).startswith(_NAMES_NONE) and any(n > 1 for n in stated)):
            raise
        return parties._whole(_values(req, admitted), req.record)
    return got.planned or got.known


def _ours(name: str, clients: tuple[str, ...]) -> bool:
    return any(parties.same(name, c) for c in clients)


def _covered(req: Request, admitted: Admitted, names: list[str]) -> list[str] | str:
    """The order's parties: the request's with our own client removed. A held ending's code when a name keeps
    a stray number or our client defends and is not on the block."""
    whole = block_parties(admitted, req.record, req.doe_names) or names
    if req.ours_defend and not any(_ours(n, req.clients) for n in whole):
        return PARTY_UNKNOWN
    names = [n for n in names if not _ours(n, req.clients)]
    if any(_STRAY_NUMBER.search(n) for n in names):
        return PARTY_UNKNOWN
    return names


def _differences(req: Request, admitted: Admitted) -> list[dict[str, Any]]:
    whole = block_parties(admitted, req.record, req.doe_names)
    out = [] if whole is None else cross_check([n for n in whole if not _ours(n, req.clients)], req.record)
    return out + [{"code": DISMISSAL_ON_FILE, "file": f} for f in req.dismissals]


def plan(req: Request, admitted: Admitted | None) -> dict[str, Any]:
    """The order for one request (module docstring, the endings in order)."""
    body = for_rules(req.text)
    stated = stated_counts(body)
    many = scope_many(req.text, req.record)
    held = {"stated": stated or None}
    if not req.takes_party:
        return _order(req, NOT_PLANNED, [], None, **held)
    if admitted is None:
        if many:
            return _order(req, SCOPE_WITHOUT_PARTIES, [], None, **held)
        if len(req.record) == 1:
            return _order(req, NOT_PLANNED, list(req.record), None, **held)
        return _order(req, PARTIES_UNREAD, [], None, **held)
    if req.doe_unread:
        return _order(req, DOE_AMENDMENT_UNREAD, [], admitted, **held)
    try:
        names = _parties_of(req, admitted, body, stated)
    except parties.PartyUnknown as exc:
        return _order(req, PARTY_UNKNOWN, [], admitted, why=str(exc), **held)
    got = _covered(req, admitted, names)
    if isinstance(got, str) or not got:
        return _order(req, PARTY_UNKNOWN, [], admitted, why="no party code can admit", **held)
    count = count_check(stated, len(got))
    if count:
        return _order(req, STATED_COUNT_DIFFERS, [], admitted, differences=count, **held)
    ending = NOT_PLANNED if len(got) == 1 and not many else PLANNED
    return _order(req, ending, got, admitted, differences=_differences(req, admitted), **held)


# -- the reply's words: fixed, filled only with admitted names ----------------------------------------------


def _name_of(order: dict[str, Any], party_id: str) -> str:
    return next(str(p["name_as_printed"]) for p in order["parties"] if p["id"] == party_id)


def covered(order: dict[str, Any]) -> str:
    """ "This covers: 1. <name>; 2. <name>." from the order's lines; "" when it has none."""
    names = [_name_of(order, str(ln["to_party"])) for ln in order["lines"]]
    return "This covers: " + "; ".join(f"{i}. {n}" for i, n in enumerate(names, 1)) + "." if names else ""


def difference_line(d: dict[str, Any]) -> str:
    """One difference's fixed sentence."""
    if d["code"] == STATED_COUNT_DIFFERS:
        return (
            f"Your request says {_words_of(int(d['stated']))} defendants; "
            f"the complaint's first page names {_words_of(int(d['admitted']))}."
        )
    if d["code"] == PARTY_NOT_IN_RECORDS:
        return f"The complaint's first page names {d['party']}, who is not among the parties in the matter's records; this covers them."
    if d["code"] == RECORD_PARTY_NOT_IN_CAPTION:
        return f"The matter's records list {d['record']} as a party, and the complaint's first page does not name them; this does not cover them."
    if d["code"] == DISMISSAL_ON_FILE:
        return (
            f"The matter's file holds {d['file']}, a dismissal paper; this covers every defendant the complaint names."
        )
    raise ValueError(f"no sentence for {d['code']!r}")


def reply_lines(order: dict[str, Any]) -> list[str]:
    """The reply's lines about the order: the covered-party list, then one line per difference."""
    first = covered(order)
    return ([first] if first else []) + [difference_line(d) for d in order["differences"]]


__all__ = [
    "DIFFERENCES",
    "DISMISSAL_ON_FILE",
    "DOE_AMENDMENT_UNREAD",
    "ENDINGS",
    "HELD",
    "NOT_PLANNED",
    "PARTIES_UNREAD",
    "PARTY_NOT_IN_RECORDS",
    "PARTY_UNKNOWN",
    "PLANNED",
    "RECORD_PARTY_NOT_IN_CAPTION",
    "SCHEMA",
    "SCOPE_WITHOUT_PARTIES",
    "STATED_COUNT_DIFFERS",
    "Admitted",
    "Request",
    "block_parties",
    "count_check",
    "covered",
    "cross_check",
    "difference_line",
    "for_rules",
    "names_in_words",
    "plan",
    "reply_lines",
    "scope_many",
    "stated_counts",
]
