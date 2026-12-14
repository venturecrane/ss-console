"""What a reply in the thread of filed discovery asks for, decided by two blind reads that must agree (2026-12-13).

Why. An attorney's reply in the thread of sets we filed may change them ("Fix RFA 5"), ask for new ones ("Also
prepare FROGs for him"), both, or neither ("FYI the defense served their FROGs on us", "Hold off on the RFPs for
now"). Code used to judge that meaning from cue words and negation rules, and each new phrasing was a new rule.
Now the broker's narrow first cut (workspace_broker/drafting_new_ask.py ``asks_new``) only lets a reply that MAY
ask for something new through to a discovery job of its own (``reply_of``: the delivered job), and this module,
that job's first paid step (``reply``, before library, order_index and order), decides what it asks.

Who decides what. Meaning comes from two text-only reads of the reply, blind to each other (``reply:b`` on the
cheaper model, ``reply:a`` on Opus, the same brief: work_order/briefs/reply_v1.txt), each given only the reply and
code's facts (the thread's delivered sets: file name, set type, party; the matter's defendants). Code checks only
what code checks reliably, on each read:

* every quote verbatim in the reply (records_contract.set_names ``norm``), every change's target a delivered file;
* the cell table by the order's own checks a to f (documents/sets_decided.py ``table``), over the reply with the
  others' quotes blanked (sets named for someone outside the table) and each change's quote carried on the cells
  of the sets it names (a set named there is the change's, never a new one); with one party in the table, a made
  cell whose read gave no ref is that party's;
* a made cell whose only quote names an item ("RFA 5") is no made cell; a made cell for a party and set the
  thread already filed is struck (it is a change, never a duplicate set); one for a set the thread filed to a
  party code cannot tell is unsure, so it can never be made on the reads alone.

The two checked reads must agree on every cell's outcome and on whether there are changes and others (discovery
asked for someone outside the party table). Disagreeing, one third blind read (``reply:c``, Opus) settles only by
matching A's or B's WHOLE answer, never by mixing cells. Then the route:

* ``new``: an agreed made cell (or others); the job goes on to its library, order and drafting steps, and the
  agreed cells are the order's cells (``cells``; None when someone outside the table is asked for, so the order
  reads the whole request with the matter's papers).
* ``revision``: changes and no new cell. The job ends Done, nothing drafted or sent, and the work runner's driver
  hands the reply back to the revision of that delivery (workspace_broker/drafting_hand_back.py).
* ``new_and_revision``: both ("Fix RFA 5. Also prepare FROGs for him."); the job makes the new sets and the driver
  hands only the change quotes back to the revision.
* ``not_a_request``: neither. Done, nothing sent, nothing held.
* ``set_unclear``: the reads cannot agree and some read holds a made cell: the kind's one question to the firm.
  Disagreeing with no made cell anywhere: back as a revision. Never a hold for SMD.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from packs.law_ca.chronology import common
from packs.law_ca.documents import models, propounded, sets_decided
from records_contract import matters, set_names

NEW, REVISION, BOTH, NOTHING, UNCLEAR = "new", "revision", "new_and_revision", "not_a_request", "set_unclear"
ROUTES = (NEW, REVISION, BOTH, NOTHING, UNCLEAR)
#: The routes after which the driver hands the reply (or its change quotes) back to the revision.
HANDED_BACK = (REVISION, BOTH)
#: The routes after which the job drafts nothing.
ENDS = (REVISION, NOTHING)
#: The Doorway read of code's facts (the thread's delivered sets and the defendants), and the run's file.
FACTS, OUT = "reply_facts", "reply_read.json"
BRIEF = Path(__file__).resolve().parents[1] / "work_order" / "briefs" / "reply_v1.txt"
#: The reads: (call key, ceiling in micro-dollars); each key's model is documents/models.toml's. B first.
READ_B, READ_A, READ_C = ("reply:b", 250_000), ("reply:a", 500_000), ("reply:c", 500_000)
RUN_TIMEOUT_S = 900
MADE, NOT_MADE, UNSURE = sets_decided.MADE, sets_decided.NOT_MADE, sets_decided.UNSURE


@dataclass(frozen=True)
class Facts:
    """Code's facts: each delivered set (file name, set type, party id or None) and the eligible defendants."""

    delivered: tuple[dict[str, Any], ...]
    parties: tuple[dict[str, Any], ...]

    def names(self) -> list[str]:
        return [str(p["name_as_printed"]) for p in self.parties]

    def filed_cells(self) -> set[tuple[str, str]]:
        return {(str(d["party"]), str(d["set_type"])) for d in self.delivered if d.get("party")}

    def unknown(self) -> set[str]:
        """The set types the thread filed to a party code could not tell."""
        return {str(d["set_type"]) for d in self.delivered if not d.get("party")}


def _served(raw: Any) -> Any:
    """The Doorway's answer: the facts laid out beside the job's inputs (``{"path"}``, workrunner_adapters/
    seat_reply.py), or the facts themselves."""
    if isinstance(raw, dict) and set(raw) == {"path"}:
        return json.loads(Path(str(raw["path"])).read_text(encoding="utf-8"))
    return raw


def facts_of(raw: Any) -> Facts:
    """The Doorway's ``reply_facts`` answer, or ValueError: a reply step never reads on facts it could not get."""
    if not isinstance(raw, dict):
        raise ValueError("reply facts: not an object")
    delivered = raw.get("delivered")
    parties = raw.get("parties")
    if not isinstance(delivered, list) or not isinstance(parties, list) or not delivered:
        raise ValueError("reply facts: delivered (at least one) and parties must be lists")
    for d in delivered:
        if not (isinstance(d, dict) and d.get("name") and d.get("set_type") in propounded.SETS):
            raise ValueError("reply facts: each delivered set has a name and a set type")
    for p in parties:
        if not (isinstance(p, dict) and p.get("id") and p.get("name_as_printed")):
            raise ValueError("reply facts: each party has an id and a name as printed")
    return Facts(tuple(delivered), tuple(parties))


@dataclass(frozen=True)
class Read:
    """One read that passed every check: its cells (after code's strikes), its change quotes and its others."""

    table: sets_decided.Table
    changes: tuple[dict[str, str], ...]
    others: tuple[dict[str, str], ...]

    def outcomes(self) -> dict[tuple[str, str], str]:
        return self.table.outcomes()

    def answer(self) -> tuple[Any, ...]:
        """What two reads must agree on: every cell's outcome, whether there are changes, whether there are others."""
        return (tuple(sorted(self.outcomes().items())), bool(self.changes), bool(self.others))

    def made(self) -> list[sets_decided.Cell]:
        return [c for c in self.table.cells.values() if c.state == MADE]

    def unsure(self) -> bool:
        return any(c.state == UNSURE for c in self.table.cells.values())


def _has(words: str, quote: Any) -> bool:
    q = set_names.norm(str(quote or "")).strip()
    return bool(q) and q in set_names.norm(words)


def names_item(quote: str, names: list[str]) -> bool:
    """Whether a quote names an item of a filed set ("Fix RFA 5", records_contract.set_names ``items``): it can only
    ever back a change."""
    return bool(set_names.items(str(quote), names))


def _blank(words: str, spans: list[tuple[int, int]]) -> str:
    out = list(words)
    for a, b in spans:
        out[a:b] = " " * (b - a)
    return "".join(out)


def _quote_spans(words: str, quotes: list[str]) -> list[tuple[int, int]]:
    """Where each quote stands in the words as given: the quote's ``norm`` words, any run of spaces between them,
    matched without case on the words with quotes and dashes made plain (one character for one)."""
    plain = set_names.plain(str(words))
    out = []
    for q in quotes:
        parts = set_names.norm(q).split()
        if parts:
            out += [m.span() for m in re.finditer(r"\s+".join(map(re.escape, parts)), plain, re.I)]
    return out


def _cells_without_items(cells: list[Any], names: list[str]) -> list[Any]:
    """Each made cell with its item-number quotes dropped; one left with no other quote is no made cell."""
    out = []
    for c in cells:
        if isinstance(c, dict) and c.get("state") == MADE:
            kept = [q for q in c.get("quotes") or [] if not names_item(str(q), names)]
            # Its quotes stay, so the checks still find the words: only it is no new set.
            c = {**c, "quotes": kept} if kept else {**c, "state": NOT_MADE, "basis": "not_asked"}
        out.append(c)
    return out


def _with_changes(cells: list[Any], changes: list[dict[str, str]], facts: Facts) -> list[Any]:
    """Each change's quote on the cell of every set it names, for the delivery's party (every party when code
    cannot tell whose the file is), when that cell is not made: what the change says is of filed papers."""
    names = facts.names()
    by_file = {set_names.norm(str(d["name"])).strip(): d.get("party") for d in facts.delivered}
    ids = {str(p["id"]): str(p["name_as_printed"]) for p in facts.parties}
    out = [dict(c) if isinstance(c, dict) else c for c in cells]
    for ch in changes:
        owner = by_file.get(set_names.norm(ch["target"]).strip())
        who = {ids[str(owner)]} if owner and str(owner) in ids else set(ids.values())
        sets = set(set_names.types(ch["quote"], names))
        for c in out:
            if isinstance(c, dict) and c.get("party") in who and c.get("set") in sets and c.get("state") != MADE:
                c["quotes"] = [*(c.get("quotes") or []), ch["quote"]]
    return out


def _one_party_refs(cells: list[Any], refs: list[Any]) -> tuple[list[Any], list[Any]]:
    """With one party in the table, a made cell whose read named no ref is for that party: its own words become its
    ref, pointing at everyone (that one party). A code fact, never a reading."""
    out, refs = [dict(c) if isinstance(c, dict) else c for c in cells], list(refs)
    for c in out:
        if isinstance(c, dict) and c.get("state") == MADE and c.get("ref") is None and c.get("quotes"):
            refs.append({"quote": str(c["quotes"][0]), "parties": "all"})
            c["ref"] = len(refs) - 1
    return out, refs


def checked(raw: Any, reply: str, facts: Facts, defaults: tuple[str, ...]) -> Read | sets_decided.Fault:
    """One read checked by code, or the first fault (``shape``: run it again; any other: that read erred)."""
    if not isinstance(raw, dict) or not all(isinstance(raw.get(k, []), list) for k in ("cells", "changes", "others")):
        return sets_decided.Fault("shape", "reply_read.json is not the declared shape")
    targets = {set_names.norm(str(d["name"])).strip() for d in facts.delivered}
    changes = []
    for ch in raw.get("changes") or []:
        if not isinstance(ch, dict) or not _has(reply, ch.get("quote")):
            return sets_decided.Fault("a", "a change's quote is not in the reply")
        if set_names.norm(str(ch.get("target") or "")).strip() not in targets:
            return sets_decided.Fault("target", "a change's target is not a delivered file")
        changes.append({"quote": str(ch["quote"]), "target": str(ch["target"])})
    others = []
    for o in raw.get("others") or []:
        if not isinstance(o, dict) or not _has(reply, o.get("quote")) or not str(o.get("name") or "").strip():
            return sets_decided.Fault("a", "an other's quote is not in the reply")
        others.append({"quote": str(o["quote"]), "name": str(o["name"])})
    names = facts.names()
    # An other's words name sets for someone outside the table: blanked, so no cell must quote them. A change's
    # words stay (a ref or a party's mention may stand inside them); each set they name is the change's, carried
    # as a quote on the target party's cell of that set, so the order's check f finds them quoted.
    words = _blank(reply, _quote_spans(reply, [o["quote"] for o in others]))
    cells = _with_changes(_cells_without_items(list(raw.get("cells") or []), names), changes, facts)
    refs = list(raw.get("refs") or [])
    if len(facts.parties) == 1:
        cells, refs = _one_party_refs(cells, refs)
    got = sets_decided.table({**raw, "cells": cells, "refs": refs}, words, list(facts.parties), defaults)
    if isinstance(got, sets_decided.Fault):
        return got
    return Read(_struck(got, facts), tuple(changes), tuple(others))


def _struck(table: sets_decided.Table, facts: Facts) -> sets_decided.Table:
    """A made cell for a party and set the thread filed is struck (it is a change); one for a set the thread filed
    to a party code cannot tell is unsure (never made on the reads alone)."""
    filed, unknown = facts.filed_cells(), facts.unknown()
    out = {}
    for key, cell in table.cells.items():
        if cell.state == MADE and key in filed:
            cell = replace(cell, state=NOT_MADE, basis="not_asked", quotes=(), ref=None)
        elif cell.state == MADE and key[1] in unknown:
            cell = replace(cell, state=UNSURE, basis=None)
        out[key] = cell
    return sets_decided.Table(out)


def _raw_made(raw: Any) -> bool:
    """Whether a read, checked or not, holds a made cell or asks for someone outside the table."""
    if not isinstance(raw, dict):
        return False
    cells = raw.get("cells")
    cells = cells if isinstance(cells, list) else []
    return any(isinstance(c, dict) and c.get("state") == MADE for c in cells) or bool(raw.get("others"))


def verdict(read: Read, parties: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """The route of one agreed answer, with its agreed new cells (each with the party's name as printed, which the
    order matches to its own parties) and change quotes."""
    made, changes = read.made(), [dict(c) for c in read.changes]
    new = bool(made or read.others)
    route = (BOTH if changes else NEW) if new else (REVISION if changes else NOTHING)
    outcomes = read.outcomes()
    names = {str(p["id"]): str(p["name_as_printed"]) for p in parties}
    cells = (
        None
        if read.others
        else [
            {
                "party": c.party,
                "name": names.get(c.party, ""),
                "set": c.set_type,
                "outcome": outcomes[(c.party, c.set_type)],
            }
            for c in made
        ]
    )
    return {"route": route, "cells": cells if new else [], "changes": changes}


def decide_reads(raws: list[Any], reply: str, facts: Facts, defaults: tuple[str, ...]) -> dict[str, Any]:
    """The decision from [B, A] or [B, A, C]. ``{"tiebreak": True}`` asks for C; ``{"again": [i]}`` for a read of
    bad shape to run again (each once: the caller passes ``again_done``)."""
    got = [checked(r, reply, facts, defaults) for r in raws]
    b, a = got[0], got[1]
    reads = {"b": _code(b), "a": _code(a)}
    if isinstance(a, Read) and isinstance(b, Read) and not a.unsure() and a.answer() == b.answer():
        return {**verdict(a, facts.parties), "reads": {**reads, "agreed": "ab"}}
    if len(got) == 2:
        if sets_decided.TIEBREAK:
            return {"tiebreak": True, "reads": reads}
    else:
        c = got[2]
        reads["c"] = _code(c)
        for name, other in (("a", a), ("b", b)):
            if isinstance(c, Read) and isinstance(other, Read) and not c.unsure() and c.answer() == other.answer():
                return {**verdict(c, facts.parties), "reads": {**reads, "agreed": f"c{name}"}}
    route = UNCLEAR if any(_raw_made(r) for r in raws) else REVISION
    return {"route": route, "cells": [], "changes": [], "reads": {**reads, "agreed": "none"}}


def _code(r: Read | sets_decided.Fault) -> str:
    return "ok" if isinstance(r, Read) else f"fault_{r.check}"


def brief(facts: Facts, defaults: tuple[str, ...], out_dir: str = "{out_dir}") -> str:
    text = BRIEF.read_text(encoding="utf-8")
    return (
        text.replace("{set_types}", ", ".join(f'"{s}"' for s in propounded.SETS))
        .replace("{default_sets}", ", ".join(propounded.NAMES[s] for s in defaults))
        .replace("{out_dir}", out_dir)
    )


def decide(ctx: Any, run: Callable[..., Any] | None = None) -> dict[str, Any]:
    """The ``reply`` step's decision (planned.reply_step wraps it: ``set_unclear`` asks, every other route is Done).
    Reads ``ask`` (the reply) and ``reply_of`` from the job's inputs and code's facts from the Doorway."""
    inputs = ctx.inputs()
    reply = matters.new_text(str(inputs.get("ask") or ""))
    facts = facts_of(_served(ctx.read(FACTS, {"matter": inputs.get("matter")})))
    defaults = propounded.default_sets(False)
    text = brief(facts, defaults)
    reads = [
        common.ref(dict(ctx.keep("reply.txt", reply.encode("utf-8"))), "reply.txt"),
        common.ref(
            common.keep_json(ctx, "facts.json", {"delivered": list(facts.delivered), "parties": list(facts.parties)}),
            "facts.json",
        ),
    ]
    one = run or (lambda spec, again=False: _one(ctx, spec, text, reads, again))
    raws = [one(READ_B), one(READ_A)]
    raws = [_again(one, spec, raw, reply, facts, defaults) for spec, raw in ((READ_B, raws[0]), (READ_A, raws[1]))]
    got = decide_reads(raws, reply, facts, defaults)
    if got.get("tiebreak"):
        got = decide_reads([*raws, _again(one, READ_C, one(READ_C), reply, facts, defaults)], reply, facts, defaults)
    return got


def _again(one: Callable[..., Any], spec: tuple[str, int], raw: Any, reply: str, facts: Facts,
           defaults: tuple[str, ...]) -> Any:  # fmt: skip
    """A read of bad shape runs once more under its ``:again`` key; still bad, it counts as a failed read."""
    first = checked(raw, reply, facts, defaults)
    return one(spec, again=True) if isinstance(first, sets_decided.Fault) and first.check == "shape" else raw


def _one(ctx: Any, spec: tuple[str, int], text: str, reads: list[Any], again: bool = False) -> Any:
    key, ceiling = spec
    reply = ctx.work(f"{key}:again" if again else key, text, reads=reads, timeout_s=RUN_TIMEOUT_S,
                     max_cost_micros=ceiling, model=models.of(key))  # fmt: skip
    return common.json_out(ctx, reply, OUT)


def loaded(value: Any) -> dict[str, Any] | None:
    """A saved ``reply`` step result as the driver reads it (its route among ROUTES), or None."""
    try:
        got = json.loads(value) if isinstance(value, (str, bytes)) else value
    except ValueError:
        return None
    return got if isinstance(got, dict) and got.get("route") in ROUTES else None


__all__ = [
    "BOTH", "ENDS", "FACTS", "HANDED_BACK", "NEW", "NOTHING", "REVISION", "ROUTES", "UNCLEAR",
    "Facts", "Read", "checked", "decide", "decide_reads", "facts_of", "loaded", "names_item", "verdict",
]  # fmt: skip
