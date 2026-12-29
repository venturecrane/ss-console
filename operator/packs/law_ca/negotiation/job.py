"""The negotiation watch as a kind of work: readers, each working alone, return the finished list of every offer,
demand and acceptance of each matter that has a new document. The pack never decides what is entered: the seat's
own code holds each entry to the papers and counts the votes, on bytes it fetches again
(runners/jobs/jobs/negotiation/votes.py, run inside the seat writer ``enter_by_workspace``).

Steps (kind.toml declares them):

1. ``documents`` (code, unpaid): the slot's new documents as the seat planned them, each matter's earlier letters
   about offers and its tabs as they stand (the doorway's ``documents`` read, laid out by
   workrunner_adapters/negotiation_sitting.py), kept for the readers in batches of whole matters, each with its
   index and what the seat knows of its matters (batches.py says what goes in and what is cut), and the job's route
   recorded (``calls``, chronology/direct.py ``planned``). Reads expected to cost more than the job may still spend
   leave earlier documents out, then leave matters for the next sitting (``later``); when not one matter fits, the
   declared stop ``over_cap``, before anything is read.
2. ``read`` (paid): as many readers as the seat asks for (its plan's ``readers``) on the same documents and the
   same brief, keys ``read:<r>:<batch>``, none seeing another's answer, a batch's reads one after another so the
   later ones find its inputs still cached. On a job planned on direct calls each is ONE direct model call
   (chronology/direct.py ``work``): the brief the cached system prompt, the inputs in the message and cached too; the
   answer is the reply. On a workspace that cannot make direct calls each read is an agent session under its own
   ceiling. A run that left no usable lists.json is run once more (``read:<r>:<batch>:again``); a second one, or a
   run that failed, is the declared stop ``work_failed``: the job ends failed and the next slot reads the same
   documents again.
3. ``stage`` (code, unpaid): the kind's one effect, the staged record: each new document's file id and the sha256
   of the bytes read (or that it is left for later), and each matter's lists, reader by reader. The lane's delivery
   sends it through the seat writer (dry run, then the digest confirmed).

A job laid out for other instructions than this release's (a seat, or a job planned, on another release) is stopped
``work_failed`` before it is read or staged: the next slot reads the same documents.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, direct
from packs.law_ca.negotiation import batches, reads
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: The instructions the readers are given, which the seat names in its plan (jobs/negotiation/votes.py ``ASKS``).
BRIEFS = "v4"
#: What the seat knows of the firm and of each matter, its tabs among it, for the readers to read by.
ABOUT = "about.json"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
#: The keys a read's runs go under, per read and batch: its first, and the one more run a run that left no
#: result gets.
READ_KEYS = ("read:{r}:{b}", "read:{r}:{b}:again")
#: One read run's own ceiling.
READ_CEILING_MICROS = 3_000_000
#: The characters one batch may carry, its index and what is known of its matters included: what the read
#: ceiling buys (batches.py ``budget``).
BATCH_CHARS = batches.budget(READ_CEILING_MICROS)
#: The job's own cap (kind.toml ``[cost]``), where the sitting passes no ``cap_left_micros``.
JOB_CAP_MICROS = 10_000_000
OVER_CAP = "over_cap"
READ_TIMEOUT_S = 3600
WORK_FAILED = "work_failed"
#: The kind's one effect: the record the lane's delivery sends to the seat writer.
STAGE = "stage_record"
ANSWER = "lists.json"
OTHER_RELEASE = f"laid out for other instructions than {BRIEFS}: the seat or this job is on another release"


def _job(ctx: Ctx) -> str:
    return str(ctx.inputs()["job"])


def _cap_left(ctx: Ctx) -> int:
    left = ctx.inputs().get("cap_left_micros")
    return left if type(left) is int and left > 0 else JOB_CAP_MICROS


def _about(about: dict[str, Any], index: list[dict[str, Any]]) -> dict[str, Any]:
    """What the seat knows, of the batch's own matters."""
    mids = {e["matter"] for e in index}
    return {"firm": about["firm"], "matters": {m: v for m, v in about["matters"].items() if m in mids}}


def documents_step(ctx: Ctx) -> Outcome:
    """The matters with a new document kept for the readers, a batch at a time: each document's numbered text, the
    batch's index naming them, and what the seat knows of its matters."""
    folder = Path(str(ctx.read("documents", {"job": _job(ctx)})["path"]))
    laid = json.loads((folder / "documents.json").read_text(encoding="utf-8"))
    readers = laid.get("readers")
    if laid.get("asks") != BRIEFS or type(readers) is not int or readers < 1:
        return NeedHelp(WORK_FAILED, tried=OTHER_RELEASE)
    about, matters = laid["about"], batches.matters_of(laid["documents"])
    room = BATCH_CHARS - len(json.dumps(about, ensure_ascii=False))
    left = _cap_left(ctx)
    read, later = batches.fit(matters, room, readers, left)
    if matters and not read:
        sizes = [batches.size_of(b) for b in batches.pack(matters[:1], room)]
        return NeedHelp(
            OVER_CAP,
            tried=f"{len(matters)} matters, the first of {sum(sizes)} characters: its {readers} reads alone are "
            f"expected to cost ${batches.estimate_micros(sizes, readers) / 1e6:.2f}, over the ${left / 1e6:.2f} the "
            "job may spend, and no other fits",
        )
    kept: list[dict[str, Any]] = []
    for b, batch in enumerate(batches.pack(read, room), start=1):
        index = [e for e, _t in batch]
        kept.append(
            {
                "index": index,
                "index_ref": common.keep_json(ctx, f"index-{b}.json", index),
                "about_ref": common.keep_json(ctx, f"about-{b}.json", _about(about, index)),
                "texts": [dict(ctx.keep(e["file"], t.encode("utf-8"))) for e, t in batch],
            }
        )
    new = [
        {"file_id": str(d["file_id"]), **({"later": OVER_CAP} if m.id in later else {"sha256": str(d["sha256"])})}
        for m in matters
        for d in m.new
    ]
    return Done({"briefs": BRIEFS, "readers": readers, "batches": kept, "documents": new, "calls": direct.planned(ctx)})


def _usable(ctx: Ctx, reply: dict[str, Any], index: list[dict[str, Any]]) -> Any:
    try:
        return reads.parse(common.json_out(ctx, reply, ANSWER), index)
    except reads.ReadUnusable:
        return None


def read_batch(ctx: Ctx, r: int, b: int, brief: str, batch: dict[str, Any], calls: bool = False) -> tuple[Any, int]:
    """Read ``r`` of batch ``b``: its lists (matter id -> lists), or the stop's ``tried`` text; and what its runs
    cost. ``calls``: each run is one direct model call (else an agent session)."""
    spent = 0
    inputs = [
        common.ref(batch["index_ref"], "index.json"),
        common.ref(batch["about_ref"], ABOUT),
        *(common.ref(t) for t in batch["texts"]),
    ]
    for key in READ_KEYS:
        reply = direct.work(
            ctx, key.format(r=r, b=b), brief, reads=inputs, answer=ANSWER, timeout_s=READ_TIMEOUT_S,
            max_cost_micros=READ_CEILING_MICROS, direct=calls, cache_inputs=True,
        )  # fmt: skip
        spent += common.usage(reply)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return f"read {r} of batch {b}: {reply.get('error_code') or 'failed'}", spent
        got = _usable(ctx, reply, batch["index"])
        if got is not None:
            return got, spent
    return f"read {r} of batch {b}: no usable {ANSWER} after one more run", spent


def read_step(ctx: Ctx) -> Outcome:
    """Each reader's list of each matter, every batch by every reader in a row (its inputs stay cached between
    them); a matter read over several batches has each reader's lists of them joined. A pause between runs is
    not an attempt (settled runs replay)."""
    planned = ctx.result_of("documents")
    try:
        brief = common.brief("read", planned["briefs"], BRIEF_DIR, BRIEFS)
    except FileNotFoundError:  # an earlier release's instructions, which this one no longer carries
        return NeedHelp(WORK_FAILED, tried=OTHER_RELEASE)
    lists: dict[str, list[dict[str, list[Any]]]] = {}
    spent, calls = 0, direct.on(ctx, planned)
    for b, batch in enumerate(planned["batches"], start=1):
        for r in range(1, planned["readers"] + 1):
            if ctx.should_pause():
                return Retry()
            got, cost = read_batch(ctx, r, b, brief, batch, calls)
            spent += cost
            if isinstance(got, str):
                return NeedHelp(WORK_FAILED, tried=got)
            for mid, said in got.items():
                mine = lists.setdefault(mid, [{k: [] for k in reads.LISTS} for _ in range(planned["readers"])])[r - 1]
                for k in reads.LISTS:
                    mine[k] += said[k]
    if any(len(one[k]) > reads.MAX_ENTRIES for each in lists.values() for one in each for k in reads.LISTS):
        return NeedHelp(WORK_FAILED, tried=f"a reader lists more than {reads.MAX_ENTRIES} entries for one matter")
    return Done({"lists": lists, "usage_micros": spent})


def stage_step(ctx: Ctx) -> Outcome:
    """The staged record: every new document, read or left for later, and each matter's lists."""
    planned = ctx.result_of("documents")
    if planned["briefs"] != BRIEFS:
        return NeedHelp(WORK_FAILED, tried=OTHER_RELEASE)
    matters = [{"matter": mid, "reads": each} for mid, each in ctx.result_of("read")["lists"].items()]
    record = {"job": _job(ctx), "asks": BRIEFS, "documents": planned["documents"], "matters": matters}
    ctx.effect(STAGE, "seat", record)
    return Done({"documents": len(planned["documents"])})


STEPS = {"documents": documents_step, "read": read_step, "stage": stage_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing a reader listed: the seat's own checks and count are the check."""
    return CheckVerdict(ok=True)


__all__ = [
    "ANSWER",
    "BATCH_CHARS",
    "BRIEFS",
    "OVER_CAP",
    "READ_KEYS",
    "STAGE",
    "check_step",
    "documents_step",
    "read_step",
    "run_step",
    "stage_step",
]
