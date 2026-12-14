"""The independent reads behind the planner's two decisions (design of #4611, "two reads that must agree").

Code stops judging meaning. Which sets each party gets, and whether a cited paper dismisses a party, come from
AI reads that each quote the words they rest on; code verifies only what code verifies reliably
(packs/law_ca/documents/sets_decided.py, records_contract/order_rules.py ``dismissal``).

WHICH SETS (``decide``). Read A is the papers read itself (brief read_v5's cell table, Opus 5.5, no added cost).
Read B is a separate, cheaper run with its own brief (briefs/sets_v1.txt) and no sight of A: text only, the
request (and the firm's answer, when there is one) and the party table code verified, no pages. When the two
disagree, or one fails a check, a third read (``C``, the same brief on Opus 5.5, blind to both) settles only
when its whole table equals A's or B's (sets_decided ``settle``). A job indexed on brief v4 or older has no table
in its papers read: ``STAND_IN`` (the text brief on Opus) stands in for A. The answer to the kind's one
question is read by two more text reads of request and answer (``ANSWER_A``, ``ANSWER_B``); round one's agreed
cells are frozen (``settled.json``), only its open cells are taken from the answer.

A DISMISSAL (``dismissal_reads``). Only when read A claims one: a second read (``DISMISSAL``, B's model, brief
dismissal_v1.txt) gets the cited page and the next one and the party's name, never A's quote, and quotes the
sentence that dismisses the party as an act done, if any, with the signing and filed marks.

Ceilings (design, section 1; not measured): B $0.25 always; C $0.50 on disagreement; $0.25 per claimed
dismissal; $0.75 for the answer's two reads. No rule here names a party, a matter or a document.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import models
from records_contract import order, order_rules
from workrunner.api import Ctx

STAND_IN, B, C = "sets:a", "sets:b", "sets:c"
ANSWER_A, ANSWER_B, ANSWER_C = "sets:answer:a", "sets:answer:b", "sets:answer:c"
DISMISSAL = "dismissal:b"
#: Each run's ceiling (micros), by its call key; its model is the law pack's one table (documents/models.toml).
CEILINGS: dict[str, int] = {STAND_IN: 500_000, B: 250_000, C: 500_000, ANSWER_A: 500_000, ANSWER_B: 250_000,
                            ANSWER_C: 500_000, DISMISSAL: 250_000}  # fmt: skip
#: Read B's model, and the tiebreak's (the planner's own), as the table names them.
B_MODEL, OPUS = models.of(B), models.of(C)
OUT, DISMISSAL_OUT = "sets_read.json", "dismissal_read.json"
#: The most claimed dismissals one job reads a second time; a claim past it has no second read.
MAX_DISMISSALS = 6
RUN_TIMEOUT_S = 900
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
#: How the firm's answer to a kind's question is set beside the request the reads are given.
ANSWER_HEAD = "The firm's answer to the question it was asked:"
#: Brief versions this code holds (work_order/job.py ``BRIEFS``).
LATEST = "v5"


def _listed(values: Any) -> str:
    return " | ".join(json.dumps(str(v)) for v in values) or "none"


def number(briefs: Any) -> int:
    """A brief version's number ("v5" is 5); 0 for none."""
    digits = str(briefs or "").lstrip("v")
    return int(digits) if digits.isdigit() else 0


def parties_of(parties: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The party table a text read is given: each planned party's name as printed, its kind and its verified
    roles, nothing the papers read said beyond what code checked."""
    out = []
    for p in parties:
        kind = p.get("kind")
        kind = kind.get("value") if isinstance(kind, dict) else None
        roles = [str(r["value"]) for r in p.get("roles") or [] if isinstance(r, dict) and r.get("value")]
        out.append({"name": str(p["name_as_printed"]), "kind": kind, "roles": roles})
    return out


def with_answer(request: str, answer: str) -> str:
    """The request with the firm's answer set beside it, as a text read is given both."""
    return f"{request}\n\n{ANSWER_HEAD}\n{answer.strip()}"


class Reads:
    """One job's text reads of which sets each party gets: the kind's set types and usual sets, the brief
    version, the party table, each kept once."""

    def __init__(self, ctx: Ctx, briefs: str, parties: list[dict[str, Any]], set_types: Any,
                 defaults: Any) -> None:  # fmt: skip
        self.ctx, self.parties = ctx, parties
        self.brief = (
            common.brief("sets", briefs, BRIEF_DIR, LATEST)
            .replace("{set_types}", _listed(set_types))
            .replace("{default_sets}", _listed(defaults))
        )
        self.table = common.ref(common.keep_json(ctx, "parties.json", parties_of(parties)), "parties.json")

    def run(self, key: str, text: str, settled: list[dict[str, Any]] | None = None) -> Any:
        """One text read's table (a dict), or None when the run left no usable file."""
        base = key.removesuffix(":again")
        model, ceiling = models.of(base), CEILINGS[base]
        reads = [common.ref(dict(self.ctx.keep("request.txt", text.encode("utf-8"))), "request.txt"), self.table]
        if settled is not None:
            reads.append(common.ref(common.keep_json(self.ctx, "settled.json", settled), "settled.json"))
        reply = self.ctx.work(key, self.brief, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=ceiling,
                              model=model)  # fmt: skip
        value = common.json_out(self.ctx, reply, OUT)
        return value if isinstance(value, dict) else None

    def settled(self, frozen: dict[tuple[str, str], str]) -> list[dict[str, Any]]:
        """Round one's agreed cells as the answer reads are told them, each party by its printed name."""
        names = {str(p["id"]): str(p["name_as_printed"]) for p in self.parties}
        return [{"party": names[pid], "set": st, "outcome": out} for (pid, st), out in sorted(frozen.items())
                if pid in names]  # fmt: skip


def _round(sd: Any, reads: Reads, keys: tuple[str, str, str], first: Any, text: str, words: Any, defaults: Any,
           frozen: Any = None, opened: Any = None, settled: Any = None, stated: int | None = None) -> Any:  # fmt: skip
    """One round: two reads (``first`` given, or run under ``keys[0]``), each run once more when its shape is
    bad (``again``), then the tiebreak (``keys[2]``) on disagreement. ``stated``: round one's number of parties the
    request states (a count the reads' parties do not match leaves every cell open: sets_decided ``settle``)."""
    run_a, run_b, run_c = keys
    got = [first if run_a is None else reads.run(run_a, text, settled), reads.run(run_b, text, settled)]
    kw = {"frozen": frozen, "open": opened, **({"stated": stated} if stated is not None else {})}
    decided = sd.settle(got, words, reads.parties, defaults, **kw)
    redo = [i for i in decided.again if i < 2 and (i == 1 or run_a is not None)]
    if redo:
        for i in redo:
            got[i] = reads.run(f"{(run_a, run_b)[i]}:again", text, settled)
        decided = sd.settle(got, words, reads.parties, defaults, **kw)
    if decided.disagreed and sd.TIEBREAK:
        third = reads.run(run_c, text, settled)
        decided = sd.settle([*got, third], words, reads.parties, defaults, **kw)
    return decided


def decide(ctx: Ctx, *, briefs: str, read_a: Any, request: str, parties: list[dict[str, Any]], set_types: Any,
           defaults: Any, answer: str | None = None, fresh: bool = False, stated: int | None = None) -> Any:  # fmt: skip
    """The decision of which sets each party gets (sets_decided ``Decision``), from two reads that must agree.
    ``stated``: the number of parties the request states, checked in round one (sets_decided ``settle``).

    Round one (``answer`` None): read A is ``read_a`` (the papers read's table) on brief v5 or later, else the
    text stand-in. With the firm's answer: round one again (every run replays, nothing is paid twice) for its
    agreed cells, frozen, and its open cells, read from request and answer by two more reads. ``fresh``: no round
    one stands behind the question (a job of an earlier version that asked it, or a reply's own question): every
    cell is open."""
    from packs.law_ca.documents import sets_decided as sd  # the kind's decision

    reads = Reads(ctx, briefs, parties, set_types, defaults)
    first_a = read_a if number(briefs) >= 5 else None
    keys_a = None if first_a is not None else STAND_IN
    if answer is None:
        return _round(sd, reads, (keys_a, B, C), first_a, request, request, defaults, stated=stated)  # type: ignore[arg-type]
    if fresh or number(briefs) < 5:
        frozen, opened = sd.restored(None)
    else:
        one = _round(sd, reads, (keys_a, B, C), first_a, request, request, defaults, stated=stated)  # type: ignore[arg-type]
        frozen, opened = sd.restored(sd.stored(one))
    settled = reads.settled(frozen or {})
    return _round(sd, reads, (ANSWER_A, ANSWER_B, ANSWER_C), None, with_answer(request, answer), (request, answer),
                  defaults, frozen=frozen, opened=opened, settled=settled)  # fmt: skip


def dismissal_reads(ctx: Ctx, answer: Any, pages: dict[str, list[str]]) -> dict[str, Any]:
    """The second read of each dismissal read A claims (records_contract.order ``QUOTED_REASONS``), by party
    name: the read's file (a dict), or None when the cited page is not one code opened or the run left nothing
    usable. A Doe is never read; past ``MAX_DISMISSALS`` a claim has no second read."""
    excluded = answer.get("excluded") if isinstance(answer, dict) else None
    claims = [e for e in excluded or [] if isinstance(e, dict) and e.get("reason") in order.QUOTED_REASONS
              and isinstance(e.get("name"), str) and not order_rules.doe(e["name"])]  # fmt: skip
    if not claims:
        return {}
    model, ceiling = models.of(DISMISSAL), CEILINGS[DISMISSAL]
    brief = common.brief("dismissal", LATEST, BRIEF_DIR, LATEST)
    out: dict[str, Any] = {}
    for i, e in enumerate(claims[:MAX_DISMISSALS], 1):
        fid, n = str(e.get("file_id")), e.get("page")
        held = pages.get(fid)
        if not held or type(n) is not int or not 1 <= n <= len(held):
            out[e["name"]] = None
            continue
        shown = list(range(n, min(n + 1, len(held)) + 1))
        reads = [
            common.ref(dict(ctx.keep("pages.txt", "\f".join(held[p - 1] for p in shown).encode("utf-8"))), "pages.txt"),
            common.ref(common.keep_json(ctx, "pages.json", {"file_id": fid, "pages": shown}), "pages.json"),
            common.ref(dict(ctx.keep("party.txt", e["name"].encode("utf-8"))), "party.txt"),
        ]
        reply = ctx.work(f"{DISMISSAL}:{i}", brief, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=ceiling,
                         model=model)  # fmt: skip
        value = common.json_out(ctx, reply, DISMISSAL_OUT)
        out[e["name"]] = value if isinstance(value, dict) else None
    return out


__all__ = [
    "ANSWER_A",
    "ANSWER_B",
    "ANSWER_C",
    "ANSWER_HEAD",
    "B",
    "B_MODEL",
    "C",
    "DISMISSAL",
    "MAX_DISMISSALS",
    "OPUS",
    "CEILINGS",
    "STAND_IN",
    "Reads",
    "decide",
    "dismissal_reads",
    "number",
    "parties_of",
    "with_answer",
]
