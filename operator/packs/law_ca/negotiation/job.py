"""The negotiation watch as a kind of work: three independent reads only NAME each event's making message
and its sentence. The pack never decides what is entered: the seat's own code does, on bytes it fetches
again (runners/jobs/jobs/negotiation/decide.py, run inside the seat writer ``enter_by_workspace``).

Steps (kind.toml declares them):

1. ``documents`` (code, unpaid): the slot's new documents as the seat planned them (at most 20, oldest
   first), each split into its numbered messages by the seat's code (the doorway's ``documents`` read,
   laid out by workrunner_adapters/negotiation_sitting.py), kept for the readers in batches with an index,
   and the job's route recorded (``calls``, chronology/direct.py ``planned``).
2. ``read`` (paid): three runs on the same documents and the same brief, keys ``read:<r>:<batch>``,
   none seeing another's answer. On a job planned on direct calls each run is ONE direct model call
   (chronology/direct.py ``work``): the brief the cached system prompt, the index and the documents' text
   in the message and cached too, so the second and third reads pay the cache rate for them; the answer is
   the reply. A job planned before this, or on a workspace that cannot make direct calls, runs each read as
   an agent session under its own ceiling, as before. A run that left no usable events.json is run once
   more (``read:<r>:<batch>:again``); a second one, or a run that failed, is the declared stop
   ``work_failed``: the job ends failed and the next slot reads the same documents again.
3. ``stage`` (code, unpaid): the kind's one effect, the staged record: per document its file id, the
   sha256 of the bytes that were read, and the three reads' namings. The lane's delivery sends it through
   the seat writer (dry run, then the digest confirmed), where code admits a row only when its four checks
   pass on a message at least two of the three reads name; anything else is surfaced, never entered.

No read's verdict alone enters or vetoes a row.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, direct
from packs.law_ca.negotiation import reads
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: The brief version a job is planned with (recorded in the ``documents`` result).
BRIEFS = "v1"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
#: How many independent reads every document gets; a row needs two of them (decide.py ``VOTES``).
READS = 3
#: The keys a read's runs go under, per read and batch: its first, and the one more run a run that left no
#: result gets.
READ_KEYS = ("read:{r}:{b}", "read:{r}:{b}:again")
#: Documents per read run. A slot plans at most twenty (one batch); a hold-and-check over a given file set
#: (a dry sitting) has more, read in batches of this many, each batch by all three reads.
BATCH = 20
#: One read run's own ceiling. A slot's three reads of its one batch fit under the job's ten dollars.
READ_CEILING_MICROS = 3_000_000
READ_TIMEOUT_S = 3600
WORK_FAILED = "work_failed"
#: The kind's one effect: the record the lane's delivery sends to the seat writer.
STAGE = "stage_record"
EVENTS = "events.json"


def _job(ctx: Ctx) -> str:
    return str(ctx.inputs()["job"])


def documents_step(ctx: Ctx) -> Outcome:
    """The planned documents kept for the readers, in batches of ``BATCH``: each one's numbered text, and each
    batch's index naming them."""
    folder = Path(str(ctx.read("documents", {"job": _job(ctx)})["path"]))
    planned = json.loads((folder / "documents.json").read_text(encoding="utf-8"))["documents"]
    batches: list[dict[str, Any]] = []
    for b in range(0, len(planned), BATCH):
        index, texts = [], []
        for n, doc in enumerate(planned[b : b + BATCH], start=b + 1):
            name = f"doc-{n}.txt"
            texts.append(dict(ctx.keep(name, str(doc["text"]).encode("utf-8"))))
            index.append(
                {
                    "doc": n, "file": name, "file_id": str(doc["file_id"]), "name": str(doc["name"]),
                    "matter": str(doc.get("matter") or ""), "messages": int(doc["messages"]),
                    "sha256": str(doc.get("sha256") or ""), "plaintiffs": list(doc.get("plaintiffs") or []),
                }
            )  # fmt: skip
        ref = common.keep_json(ctx, f"index-{len(batches) + 1}.json", index)
        batches.append({"index": index, "index_ref": ref, "texts": texts})
    return Done({"briefs": BRIEFS, "batches": batches, "documents": len(planned), "calls": direct.planned(ctx)})


def _usable(ctx: Ctx, reply: dict[str, Any], index: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]] | None:
    try:
        return reads.parse(common.json_out(ctx, reply, EVENTS), index)
    except reads.ReadUnusable:
        return None


def read_batch(ctx: Ctx, r: int, b: int, brief: str, batch: dict[str, Any], calls: bool = False) -> tuple[Any, int]:
    """Read ``r`` of batch ``b``: its events (file_id -> namings), or the stop's ``tried`` text; and what its
    runs cost. ``calls``: each run is one direct model call (else an agent session). A run that left no usable
    events.json is run once more under a key of its own."""
    spent = 0
    work_reads = [common.ref(batch["index_ref"], "index.json"), *(common.ref(t) for t in batch["texts"])]
    for key in READ_KEYS:
        reply = direct.work(
            ctx, key.format(r=r, b=b), brief, reads=work_reads, answer=EVENTS, timeout_s=READ_TIMEOUT_S,
            max_cost_micros=READ_CEILING_MICROS, direct=calls, cache_inputs=True,
        )  # fmt: skip
        spent += common.usage(reply)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return f"read {r} of batch {b}: {reply.get('error_code') or 'failed'}", spent
        got = _usable(ctx, reply, batch["index"])
        if got is not None:
            return got, spent
    return f"read {r} of batch {b}: no usable {EVENTS} after one more run", spent


def read_step(ctx: Ctx) -> Outcome:
    """Three independent reads of every batch; a pause between runs is not an attempt (settled runs replay)."""
    planned = ctx.result_of("documents")
    brief = common.brief("read", planned["briefs"], BRIEF_DIR, BRIEFS)
    by_doc: dict[str, list[list[dict[str, Any]]]] = {
        str(d["file_id"]): [] for batch in planned["batches"] for d in batch["index"]
    }
    spent, calls = 0, direct.on(ctx, planned)
    for r in range(1, READS + 1):
        for b, batch in enumerate(planned["batches"], start=1):
            if ctx.should_pause():
                return Retry()
            got, cost = read_batch(ctx, r, b, brief, batch, calls)
            spent += cost
            if isinstance(got, str):
                return NeedHelp(WORK_FAILED, tried=got)
            for file_id, named in got.items():
                by_doc[file_id].append(named)
    return Done({"reads": by_doc, "usage_micros": spent})


def stage_step(ctx: Ctx) -> Outcome:
    """The staged record, every planned document in order (one with no event too: the seat moves its cursor
    past what the slot read): its file id, the sha256 read, and the three reads' namings."""
    planned = ctx.result_of("documents")
    read = ctx.result_of("read")["reads"]
    documents = [
        {"file_id": d["file_id"], "sha256": d["sha256"], "reads": read[d["file_id"]]}
        for batch in planned["batches"]
        for d in batch["index"]
    ]
    ctx.effect(STAGE, "seat", {"job": _job(ctx), "documents": documents})
    return Done({"documents": len(documents)})


STEPS = {"documents": documents_step, "read": read_step, "stage": stage_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing a read found: the seat's four checks on two of three reads are the check."""
    return CheckVerdict(ok=True)


__all__ = [
    "BATCH",
    "BRIEFS",
    "READS",
    "READ_KEYS",
    "STAGE",
    "check_step",
    "documents_step",
    "read_step",
    "run_step",
    "stage_step",
]
