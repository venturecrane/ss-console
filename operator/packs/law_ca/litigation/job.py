"""The firm's litigation status list as a kind of work: reads that only NAME each matter's dated events. The pack
never decides a date: the seat's own code admits every one (runners/jobs/jobs/litigation/decide.py), on the
page text it holds, and builds the list (PR 2).

Steps (kind.toml declares them):

1. ``plan`` (code, unpaid): the matters as the seat planned them (the doorway's ``plan`` read: a folder with
   ``plan.json`` and each file's text, its pages marked ``=== PAGE <n> ===``, and the original of a file with
   pages that have no text layer), kept for the readers in batches of whole matters with an index. A matter is
   never split across runs, so each read is handed every file of it.
2. ``read`` (agent): two runs on every batch, keys ``read:<r>:<b>``, neither seeing the other's answer; a third
   (``read:3:<b>``) only on the matters the two differ on. A run's matters it left no entry for are run once
   more (``:again``). A matter both first reads did not reach is not read again this run: the list prints it
   as of its last good read (decide.py ``not_reread``). No matter read at all is the stop ``work_failed``.
3. ``stage`` (code, unpaid): the kind's one effect, the staged record: per matter its inventory, whether it was
   read, each read's namings, and the sha256 of every file each read was handed (the every-file proof).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.litigation import reads as reads_mod
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: The brief version a job is planned with (recorded in the ``plan`` result).
BRIEFS = "v1"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
WORK_FAILED = "work_failed"
TOO_MANY = "too_many_matters"
#: The kind's one effect: the record the seat's writer decides and builds the list from (PR 2).
STAGE = "stage_record"
EVENTS = "events.json"
#: The most matters one job reads (the firm's list was about 230 matters in 2026-12).
MAX_MATTERS = 300
#: A batch closes at this many matters or pages, whichever comes first; one matter is never split.
BATCH_MATTERS = 8
BATCH_PAGES = 300
#: A run's key, and the key of its one more run for the matters it left no entry for.
AGAIN = ":again"
#: The most runs one batch can take: two reads and a third, each with one more run.
RUNS_PER_BATCH = 6
READ_CEILING_MICROS = 3_000_000
RUN_TIMEOUT_S = 2400


def _job(ctx: Ctx) -> str:
    return str(ctx.inputs()["job"])


def _batches(matters: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    pages = 0
    for m in matters:
        size = sum(int(f.get("pages") or 0) for f in m["files"])
        if not out or len(out[-1]) >= BATCH_MATTERS or (out[-1] and pages + size > BATCH_PAGES):
            out.append([])
            pages = 0
        out[-1].append(m)
        pages += size
    return out


def _keep_docs(ctx: Ctx, folder: Path, matter: dict[str, Any], start: int) -> list[dict[str, Any]]:
    """The matter's files kept for the readers, numbered from ``start``: its text, and its original when some
    page of it has no text layer (the reader looks at those pages)."""
    docs = []
    for n, f in enumerate(matter["files"], start=start):
        text = dict(ctx.keep(f"doc-{n}.txt", (folder / str(f["text"])).read_bytes()))
        original = None
        if f.get("scan_pages") and f.get("original"):
            src = folder / str(f["original"])
            original = dict(ctx.keep(f"doc-{n}{src.suffix.lower()}", src.read_bytes()))
        docs.append(
            {
                "doc": n, "file_id": str(f["file_id"]), "name": str(f["name"]), "sha256": str(f["sha256"]),
                "pages": int(f.get("pages") or 0), "scan_pages": [int(p) for p in f.get("scan_pages") or []],
                "text": text, "original": original,
            }
        )  # fmt: skip
    return docs


def plan_step(ctx: Ctx) -> Outcome:
    """The planned matters kept for the readers, in batches of whole matters."""
    folder = Path(str(ctx.read("plan", {"job": _job(ctx)})["path"]))
    planned = json.loads((folder / "plan.json").read_text(encoding="utf-8"))["matters"]
    if len(planned) > MAX_MATTERS:
        return NeedHelp(TOO_MANY, tried=f"{len(planned)} matters planned; one job reads at most {MAX_MATTERS}")
    matters, batches, n = [], [], 1
    for group in _batches(planned):
        held = []
        for m in group:
            docs = _keep_docs(ctx, folder, m, n)
            n += len(docs)
            inventory = {str(i["file_id"]): str(i["sha256"]) for i in m["inventory"]}
            entry = {"matter_id": str(m["matter_id"]), "number": str(m["number"]), "full": bool(m.get("full"))}
            matters.append({**entry, "inventory": inventory})
            held.append({**entry, "docs": docs})
        batches.append({"matters": held})
    return Done({"briefs": BRIEFS, "matters": matters, "batches": batches})


def _index(held: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The batch's index as a run reads it: each matter and its documents, each naming its file under inputs/."""
    return [
        {
            "matter": m["matter_id"], "number": m["number"],
            "docs": [
                {"doc": d["doc"], "file": d["text"]["name"], "file_id": d["file_id"], "name": d["name"],
                 "pages": d["pages"], "scan_pages": d["scan_pages"],
                 "original": d["original"]["name"] if d["original"] else None}
                for d in m["docs"]
            ],
        }
        for m in held
    ]  # fmt: skip


def _run(ctx: Ctx, key: str, brief: str, held: list[dict[str, Any]]) -> tuple[dict[str, list[Any]], int]:
    """One run over ``held``: the matters it gave an entry for, and what it cost."""
    index = _index(held)
    kept = common.keep_json(ctx, f"index-{key.replace(':', '-')}.json", {"matters": index})
    refs = [common.ref(kept, "index.json")]
    for m in held:
        for d in m["docs"]:
            refs.append(common.ref(d["text"]))
            if d["original"]:
                refs.append(common.ref(d["original"]))
    reply = ctx.work(key, brief, reads=refs, timeout_s=RUN_TIMEOUT_S, max_cost_micros=READ_CEILING_MICROS)
    try:
        got = reads_mod.parse(common.json_out(ctx, reply, EVENTS), index)
    except reads_mod.ReadUnusable:
        got = {}
    return got, common.usage(reply)


def read_one(ctx: Ctx, key: str, brief: str, held: list[dict[str, Any]]) -> tuple[dict[str, list[Any]], int]:
    """One read of ``held``: its run, and one more run for the matters the first left no entry for."""
    got, spent = _run(ctx, key, brief, held)
    left = [m for m in held if m["matter_id"] not in got]
    if left:
        more, cost = _run(ctx, key + AGAIN, brief, left)
        got, spent = {**got, **more}, spent + cost
    return got, spent


def _handed(m: dict[str, Any]) -> list[str]:
    return sorted(d["sha256"] for d in m["docs"])


def read_batch(ctx: Ctx, b: int, brief: str, held: list[dict[str, Any]]) -> tuple[Any, int]:
    """Two reads of batch ``b`` and a third on the matters they differ on: matter -> its reads and the files
    each was handed; or Retry when the runner is releasing between runs."""
    got, spent = [], 0
    for r in (1, 2):
        if ctx.should_pause():
            return Retry(), spent
        named, cost = read_one(ctx, f"read:{r}:{b}", brief, held)
        got.append(named)
        spent += cost
    both = [m for m in held if m["matter_id"] in got[0] and m["matter_id"] in got[1]]
    differ = [m for m in both if reads_mod.disagreed(got[0][m["matter_id"]], got[1][m["matter_id"]])]
    third: dict[str, list[Any]] = {}
    if differ:
        if ctx.should_pause():
            return Retry(), spent
        third, cost = read_one(ctx, f"read:3:{b}", brief, differ)
        spent += cost
    out = {}
    for m in both:
        mid = m["matter_id"]
        named = [got[0][mid], got[1][mid], *([third[mid]] if mid in third else [])]
        out[mid] = {"reads": named, "handed": [_handed(m)] * len(named)}
    return out, spent


def read_step(ctx: Ctx) -> Outcome:
    """Every batch read twice, a third only where two differ; a pause between runs is not an attempt."""
    planned = ctx.result_of("plan")
    brief = common.brief("read", planned["briefs"], BRIEF_DIR, BRIEFS)
    out: dict[str, Any] = {}
    spent = 0
    for b, batch in enumerate(planned["batches"], start=1):
        got, cost = read_batch(ctx, b, brief, batch["matters"])
        spent += cost
        if isinstance(got, Retry):
            return got
        out.update(got)
    if planned["matters"] and not out:
        return NeedHelp(WORK_FAILED, tried=f"no matter of {len(planned['matters'])} was read by both first reads")
    return Done({"matters": out, "usage_micros": spent})


def stage_step(ctx: Ctx) -> Outcome:
    """The staged record, every planned matter in order: its inventory, and, when read, its reads and the
    sha256 of each file each read was handed. A matter not read is staged as not read, never dropped."""
    planned = ctx.result_of("plan")
    read = ctx.result_of("read")["matters"]
    matters = []
    for m in planned["matters"]:
        got = read.get(m["matter_id"])
        matters.append({**m, "read": got is not None, **(got or {"reads": [], "handed": []})})
    ctx.effect(STAGE, "seat", {"job": _job(ctx), "matters": matters})
    return Done({"matters": len(matters), "read": sum(1 for m in matters if m["read"])})


STEPS = {"plan": plan_step, "read": read_step, "stage": stage_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing a read named: the seat's code admits every date (decide.py)."""
    return CheckVerdict(ok=True)


__all__ = [
    "BATCH_MATTERS",
    "BATCH_PAGES",
    "BRIEFS",
    "MAX_MATTERS",
    "RUNS_PER_BATCH",
    "RUN_TIMEOUT_S",
    "STAGE",
    "TOO_MANY",
    "WORK_FAILED",
    "check_step",
    "plan_step",
    "read_one",
    "read_step",
    "run_step",
    "stage_step",
]
