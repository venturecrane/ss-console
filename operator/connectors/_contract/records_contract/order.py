"""The request planner's work order: who and what a request covers, decided by code (design v2, 2026-12-09).

A request ("discovery to each defendant still in the action", "all four", one name) becomes an order: one
line per party the work covers, or one of three endings before any line runs. Code decides every field; a
model only points at the complaint's defendant block, and code admits that block before any name is cut
from it (packs/law_ca/work_order/block.py). This module is the shared half: the endings, the differences
code can see, the order's shape and every word of the reply's covered-party list. Stdlib only.

Endings:

* ``planned``: an order with at least one line, one per party.
* ``not_planned``: only when code's own read shows exactly one party and the one kind. The kind runs as
  it does today.
* held ``scope_without_parties``: the request's scope is many parties (an every, defense or only
  pattern, a stated number above one, or more than one name) and no party list was admitted. Nothing is
  drafted on a guess.
* held ``party_unknown``: a list was admitted, but the shared party rules (records_contract.parties) stop
  on the request against it (a near miss, one phrase naming two parties, none of several named).
* held ``parties_unread``: no list was admitted, the scope is not many, and the matter's records do not
  show exactly one party: code cannot show one party, so it does not say one.

Differences code can see (each a fixed reply line, never a change to the order):

* ``party_not_in_records`` / ``record_party_not_in_caption``: the admitted names against the matter's own
  party records, by the shared ``same`` rule. Neither adds or removes a party.
* ``stated_count_differs``: the number the request states ("all four", "both") against the admitted count.

There is no question to the firm here: until the firm's answer can be read back, every difference is a
reply line and the order covers every admitted party.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import parties
from .party_words import Undecided

SCHEMA = 1
PLANNED, NOT_PLANNED = "planned", "not_planned"
SCOPE_WITHOUT_PARTIES = "scope_without_parties"
PARTY_UNKNOWN = "party_unknown"
PARTIES_UNREAD = "parties_unread"
#: The endings that hold the request: nothing runs.
HELD = (SCOPE_WITHOUT_PARTIES, PARTY_UNKNOWN, PARTIES_UNREAD)
ENDINGS = (PLANNED, NOT_PLANNED, *HELD)

PARTY_NOT_IN_RECORDS = "party_not_in_records"
RECORD_PARTY_NOT_IN_CAPTION = "record_party_not_in_caption"
STATED_COUNT_DIFFERS = "stated_count_differs"
DIFFERENCES = (PARTY_NOT_IN_RECORDS, RECORD_PARTY_NOT_IN_CAPTION, STATED_COUNT_DIFFERS)

# -- a stated number of parties ----------------------------------------------------------------------------

_NUMBER_WORDS = "one two three four five six seven eight nine ten".split()
_NUMBER = r"(?P<n>\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_PARTY_NOUN = r"(?:named\s+)?(?:defendants|responding\s+parties|parties)\b"
#: "both defendants", "both of the defendants", "both of them".
_BOTH = re.compile(r"(?i)\bboth\s+(?:of\s+(?:the\s+)?)?(?:" + _PARTY_NOUN + r"|them\b)")
#: "the three defendants", "all four defendants", "4 named defendants".
_COUNTED = re.compile(r"(?i)\b" + _NUMBER + r"\s+" + _PARTY_NOUN)
#: "all four" closing a clause, or "all four of them": never "all three sets".
_ALL_N = re.compile(r"(?i)\ball\s+" + _NUMBER + r"(?=\s*(?:[.,;:!?\n]|$)|\s+of\s+them\b)")


def _value(word: str) -> int:
    w = word.lower()
    return _NUMBER_WORDS.index(w) + 1 if w in _NUMBER_WORDS else int(w)


def stated_counts(text: str) -> list[int]:
    """Every number of parties the request states, in its order ("both" is two); [] when it states none."""
    found: list[tuple[int, int]] = [(m.start(), 2) for m in _BOTH.finditer(text or "")]
    found += [(m.start(), _value(m.group("n"))) for p in (_COUNTED, _ALL_N) for m in p.finditer(text or "")]
    return [n for _at, n in sorted(found)]


def _words_of(n: int) -> str:
    return _NUMBER_WORDS[n - 1] if 1 <= n <= len(_NUMBER_WORDS) else str(n)


# -- the request's scope -----------------------------------------------------------------------------------


def scope_many(request: str, record: tuple[str, ...]) -> bool:
    """Whether the request's own words cover many parties: an every, defense or only pattern, a stated number
    above one, or more than one of the matter's record parties named (one phrase that could be two counts as
    many). Read over the request without its signature or quoted reply."""
    body = parties.request_body(request)
    if parties._EVERY.search(body) or parties._DEFENSE.search(body) or parties._ONLY.search(body):
        return True
    if any(n > 1 for n in stated_counts(body)):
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


def block_parties(admitted: Admitted, record: tuple[str, ...], fallback: list[str]) -> list[str]:
    """Every party the admitted block names, cut the old way (``split``: DOES and descriptions dropped, the
    record deciding a value code cannot split); ``fallback`` when the block does not split cleanly."""
    try:
        return parties.split(admitted.block, record)
    except Undecided:
        return list(fallback)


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
    """The first number the request states that is not the admitted count, as a difference."""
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


def _every(block: str, record: tuple[str, ...]) -> list[str]:
    """Every party the block names, by the shared every-defendant rule and its backstop (never fewer parties
    than the block names; a block that does not split stops)."""
    every = parties._whole([block], record)
    if len(every) < parties._caption_count([block], record):
        raise parties.PartyUnknown("the request serves every defendant, but the block's parties could not all be cut")
    return every


def _parties_of(req: Request, admitted: Admitted, body: str, stated: list[int]) -> list[str]:
    """The parties the request covers on the admitted block. A stated number above one ("all four
    defendants", "the three defendants") with no party named is every defendant, the number then checked
    against the count (``count_check``); any other request is read by the shared ``resolve``, unchanged."""
    named = parties.named_in(body, parties.candidates([admitted.block]))
    if not named and any(n > 1 for n in stated):
        return _every(admitted.block, req.record)
    got = parties.resolve(req.text, [admitted.block], req.ours_defend, req.record)
    return got.planned or got.known


def plan(req: Request, admitted: Admitted | None) -> dict[str, Any]:
    """The order for one request (module docstring, the endings in order)."""
    body = parties.request_body(req.text)
    stated = stated_counts(body)
    many = scope_many(req.text, req.record)
    if not req.takes_party:
        return _order(req, NOT_PLANNED, [], None, stated=stated or None)
    if admitted is None:
        if many:
            return _order(req, SCOPE_WITHOUT_PARTIES, [], None, stated=stated or None)
        if len(req.record) == 1:
            return _order(req, NOT_PLANNED, list(req.record), None, stated=stated or None)
        return _order(req, PARTIES_UNREAD, [], None, stated=stated or None)
    try:
        names = _parties_of(req, admitted, body, stated)
    except parties.PartyUnknown as exc:
        return _order(req, PARTY_UNKNOWN, [], admitted, stated=stated or None, why=str(exc))
    if not names:
        return _order(req, PARTY_UNKNOWN, [], admitted, stated=stated or None, why="the block names no party")
    differences = count_check(stated, len(names)) + cross_check(block_parties(admitted, req.record, names), req.record)
    ending = NOT_PLANNED if len(names) == 1 and not many else PLANNED
    return _order(req, ending, names, admitted, stated=stated or None, differences=differences)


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
    raise ValueError(f"no sentence for {d['code']!r}")


def reply_lines(order: dict[str, Any]) -> list[str]:
    """The reply's lines about the order: the covered-party list, then one line per difference."""
    first = covered(order)
    return ([first] if first else []) + [difference_line(d) for d in order["differences"]]


__all__ = [
    "DIFFERENCES",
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
    "plan",
    "reply_lines",
    "scope_many",
    "stated_counts",
]
