"""The negotiation watch as a kind of work: three independent reads each NAME an event's making message and
its sentence and judge what it is. The pack never decides what is entered: the seat's own code does, on bytes it fetches
again (runners/jobs/jobs/negotiation/decide.py, run inside the seat writer ``enter_by_workspace``).

Steps (kind.toml declares them):

1. ``documents`` (code, unpaid): the slot's new documents as the seat planned them (at most 20, oldest
   first), each split into its numbered messages by the seat's code (the doorway's ``documents`` read,
   laid out by workrunner_adapters/negotiation_sitting.py), kept for the readers in batches with an index,
   and the job's route recorded (``calls``, chronology/direct.py ``planned``). A batch holds at most
   ``BATCH`` documents and at most what one read call can carry (batches.py ``budget``); a document longer
   than that is read in parts cut where its messages begin, each part its own index entry with the same file
   id and the message numbers it holds. A slot whose reads are expected to cost more than the job may still
   spend is the declared stop ``over_cap`` before anything is read.
2. ``read`` (paid): three runs on the same documents and the same brief, keys ``read:<r>:<batch>``,
   none seeing another's answer, a batch's three reads one after another so the second and third find its
   inputs still cached. On a job planned on direct calls each run is ONE direct model call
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
from packs.law_ca.negotiation import batches, reads
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: The brief version a job is planned with (recorded in the ``documents`` result).
BRIEFS = "v3"
#: The brief of a job whose seat asks for no judging (a seat on an earlier release): the reads only name.
NAMES_ONLY = "v2"
#: What the seat knows of the firm and each matter, beside the documents, for the readers to judge by.
ABOUT = "about.json"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
#: How many independent reads every document gets; a row needs two of them (decide.py ``VOTES``).
READS = 3
#: The keys a read's runs go under, per read and batch: its first, and the one more run a run that left no
#: result gets.
READ_KEYS = ("read:{r}:{b}", "read:{r}:{b}:again")
#: Documents (or parts of one) per read run at most. A slot plans at most twenty; a hold-and-check over a given
#: file set (a dry sitting) has more, read in batches of this many, each batch by all three reads.
BATCH = 20
#: One read run's own ceiling. A slot's three reads of one full batch fit under the job's ten dollars.
READ_CEILING_MICROS = 3_000_000
#: The characters one batch may carry, its index included: what the read ceiling buys (batches.py ``budget``).
BATCH_CHARS = batches.budget(READ_CEILING_MICROS)
#: The job's own cap (kind.toml ``[cost]``), where the sitting passes no ``cap_left_micros``.
JOB_CAP_MICROS = 10_000_000
OVER_CAP = "over_cap"
READ_TIMEOUT_S = 3600
WORK_FAILED = "work_failed"
#: The kind's one effect: the record the lane's delivery sends to the seat writer.
STAGE = "stage_record"
EVENTS = "events.json"


def _job(ctx: Ctx) -> str:
    return str(ctx.inputs()["job"])


def _cap_left(ctx: Ctx) -> int:
    left = ctx.inputs().get("cap_left_micros")
    return left if type(left) is int and left > 0 else JOB_CAP_MICROS


def batched(laid: dict[str, Any]) -> tuple[str, list[list[tuple[dict[str, Any], str]]]]:
    """The brief's version and the batches the documents laid out for a slot are read in: what every read of
    them is given (the free trial, workrunner_adapters/negotiation_check.py, writes out the same)."""
    # The seat names the instructions its deciding code rests on (jobs/negotiation/named.py ``ASKS``); a seat on
    # an earlier release names none and takes the reads that only name.
    about = laid.get("about")
    room = BATCH_CHARS - (len(json.dumps(about, ensure_ascii=False)) + batches.ENTRY_ROOM if about else 0)
    packed = batches.pack(batches.entries(laid["documents"], room), BATCH, room)
    return BRIEFS if laid.get("asks") else NAMES_ONLY, packed


def documents_step(ctx: Ctx) -> Outcome:
    """The planned documents kept for the readers, in batches of at most ``BATCH`` entries and ``BATCH_CHARS``
    characters: each entry's numbered text (a whole document, or a part of a long one), and each batch's index
    naming them. A slot whose reads would cost more than the job may spend stops here, before any is paid."""
    folder = Path(str(ctx.read("documents", {"job": _job(ctx)})["path"]))
    laid = json.loads((folder / "documents.json").read_text(encoding="utf-8"))
    planned, about = laid["documents"], laid.get("about")
    briefs, packed = batched(laid)
    sizes = [sum(batches.weight(e, t) for e, t in batch) for batch in packed]
    expected, left = batches.estimate_micros(sizes, READS), _cap_left(ctx)
    if expected > left:
        return NeedHelp(
            OVER_CAP,
            tried=f"{len(planned)} documents in {len(packed)} batches of {sum(sizes)} characters: their {READS} reads "
            f"are expected to cost ${expected / 1e6:.2f}, over the ${left / 1e6:.2f} the job may spend",
        )
    kept: list[dict[str, Any]] = []
    told = {"about": common.keep_json(ctx, ABOUT, about)} if about else {}
    for batch in packed:
        index = [e for e, _t in batch]
        texts = [dict(ctx.keep(e["file"], t.encode("utf-8"))) for e, t in batch]
        ref = common.keep_json(ctx, f"index-{len(kept) + 1}.json", index)
        kept.append({"index": index, "index_ref": ref, "texts": texts})
    return Done({"briefs": briefs, "batches": kept, "documents": len(planned), "calls": direct.planned(ctx), **told})


def _usable(
    ctx: Ctx, reply: dict[str, Any], index: list[dict[str, Any]], judges: bool
) -> dict[str, list[dict[str, Any]]] | None:
    try:
        return reads.parse(common.json_out(ctx, reply, EVENTS), index, judges)
    except reads.ReadUnusable:
        return None


def read_batch(
    ctx: Ctx, r: int, b: int, brief: str, batch: dict[str, Any], calls: bool = False, about: Any = None
) -> tuple[Any, int]:
    """Read ``r`` of batch ``b``: its events (file_id -> namings), or the stop's ``tried`` text; and what its
    runs cost. ``calls``: each run is one direct model call (else an agent session). A run that left no usable
    events.json is run once more under a key of its own. ``about``: what the seat knows of the matters, kept
    beside the index when the brief asks the reads to judge."""
    spent = 0
    work_reads = [
        common.ref(batch["index_ref"], "index.json"),
        *([common.ref(about, ABOUT)] if about else []),
        *(common.ref(t) for t in batch["texts"]),
    ]
    for key in READ_KEYS:
        reply = direct.work(
            ctx, key.format(r=r, b=b), brief, reads=work_reads, answer=EVENTS, timeout_s=READ_TIMEOUT_S,
            max_cost_micros=READ_CEILING_MICROS, direct=calls, cache_inputs=True,
        )  # fmt: skip
        spent += common.usage(reply)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return f"read {r} of batch {b}: {reply.get('error_code') or 'failed'}", spent
        got = _usable(ctx, reply, batch["index"], about is not None)
        if got is not None:
            return got, spent
    return f"read {r} of batch {b}: no usable {EVENTS} after one more run", spent


def _file_ids(planned: dict[str, Any]) -> list[str]:
    """Every planned document's file id once, in plan order (a document read in parts has an entry per part)."""
    return list(dict.fromkeys(str(d["file_id"]) for batch in planned["batches"] for d in batch["index"]))


def read_step(ctx: Ctx) -> Outcome:
    """Three independent reads of every batch, a batch's three in a row (its inputs stay cached between them);
    each read's namings of one document gathered across its parts and batches into one list, so every document
    has exactly one list per read. A pause between runs is not an attempt (settled runs replay)."""
    planned = ctx.result_of("documents")
    brief = common.brief("read", planned["briefs"], BRIEF_DIR, BRIEFS)
    ids = _file_ids(planned)
    per_read: list[dict[str, list[dict[str, Any]]]] = [{f: [] for f in ids} for _r in range(READS)]
    spent, calls = 0, direct.on(ctx, planned)
    for b, batch in enumerate(planned["batches"], start=1):
        for r in range(1, READS + 1):
            if ctx.should_pause():
                return Retry()
            got, cost = read_batch(ctx, r, b, brief, batch, calls, planned.get("about"))
            spent += cost
            if isinstance(got, str):
                return NeedHelp(WORK_FAILED, tried=got)
            for file_id, named in got.items():
                per_read[r - 1][file_id].extend(named)
    by_doc = {f: [read[f][: reads.MAX_EVENTS] for read in per_read] for f in ids}
    return Done({"reads": by_doc, "usage_micros": spent})


def stage_step(ctx: Ctx) -> Outcome:
    """The staged record, every planned document in order (one with no event too: the seat moves its cursor
    past what the slot read): its file id, the sha256 read, and the three reads' namings; and, when the reads
    judged, the instructions they answered, which the seat checks against its own."""
    planned = ctx.result_of("documents")
    read = ctx.result_of("read")["reads"]
    sha = {str(d["file_id"]): d["sha256"] for batch in planned["batches"] for d in batch["index"]}
    documents = [{"file_id": f, "sha256": sha[f], "reads": read[f]} for f in _file_ids(planned)]
    asks = {"asks": planned["briefs"]} if planned["briefs"] != NAMES_ONLY else {}
    ctx.effect(STAGE, "seat", {"job": _job(ctx), **asks, "documents": documents})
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
    """The runner checks nothing a read found: the seat's own checks on two agreeing reads are the check."""
    return CheckVerdict(ok=True)


__all__ = [
    "BATCH",
    "BATCH_CHARS",
    "BRIEFS",
    "OVER_CAP",
    "READS",
    "READ_KEYS",
    "STAGE",
    "check_step",
    "documents_step",
    "read_step",
    "run_step",
    "stage_step",
]
