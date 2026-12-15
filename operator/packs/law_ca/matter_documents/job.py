"""Documents from one matter's file, named by a firm colleague: the law pack's ``matter_documents`` kind.

The agent runs only NAME: one run splits the request into its items, in the request's own words; two
independent runs (a third only for the items they differ on) name, per item, the listed files it is in.
Every rule, limit and outcome is code (records_contract.picks); every word of a reply is code too, written on
the seat (records_contract.replies), never here. Nothing here sends: the one effect stages ids, hashes and
outcome tokens for the seat's writer, which reads the pages from the words, fetches every file again and
checks it.

Steps (kind.toml declares them):

1. ``index`` (code, unpaid): the matter's listing (id, name, folder, type, size; no hash, no page count) and
   the request's own words (its subject and the new text of its body, quoted history cut off), kept for the
   runs.
2. ``split`` (agent): one run writes items.json; code holds each item to the request's own words
   (picks.check_items). An unusable file is run once more; a second is the stop ``work_failed``.
3. ``find`` (agent): reads ``find:1`` and ``find:2`` on the same brief and inputs, neither seeing the other;
   ``find:3`` only when they differ on an item. Each run may open at most :data:`MAX_OPEN` of the matter's
   files, chosen by code (those whose name or folder relates to an item's words); it sees every name.
4. ``stage`` (code, unpaid): the sha256 and page count of only the files an item could be
   (picks.facts_needed), each item settled (picks.settle), and the staged record.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from records_contract import internal, matters, picks, relate
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: The brief version a job is planned with (recorded in the ``index`` result).
BRIEFS = "v1"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
WORK_FAILED = "work_failed"
#: The kind's one effect: the record the seat's writer checks and sends from (PR 2).
STAGE = "stage_record"
ITEMS, PICKS = "items.json", "picks.json"
#: Each run's keys: its first, and the one more run a run that left no usable file gets.
SPLIT_RUNS = ("split", "split:again")
FIND_RUNS = tuple(f"find:{r}{again}" for r in (1, 2, 3) for again in ("", ":again"))
#: The most of the matter's files one find run may open; it sees every file's name in the index.
MAX_OPEN = 12
SPLIT_CEILING_MICROS = 1_000_000
FIND_CEILING_MICROS = 2_500_000
RUN_TIMEOUT_S = 1800


def _inputs(ctx: Ctx) -> dict[str, Any]:
    return ctx.inputs()


def _row(raw: dict[str, Any]) -> dict[str, Any]:
    name = str(raw.get("name") or "")
    kind = str(raw.get("type") or raw.get("fileExtension") or (name.rsplit(".", 1)[-1] if "." in name else ""))
    size = raw.get("size", raw.get("sizeBytes"))
    return {
        "id": str(raw["id"]), "name": name, "folder": str(raw.get("folder") or ""),
        "type": kind.lower().lstrip("."), "size": size if type(size) is int else 0,
    }  # fmt: skip


def index_step(ctx: Ctx) -> Outcome:
    """The listing and the request's own words, kept for the runs."""
    given = _inputs(ctx)
    listed = Path(str(ctx.read("listing", {"matter": str(given["matter"])})["path"]))
    rows = [_row(r) for r in json.loads(listed.read_text(encoding="utf-8")) if isinstance(r, dict) and r.get("id")]
    request = f"{given.get('subject') or ''}\n{matters.new_text(str(given['ask']))}".strip()
    return Done(
        {
            "briefs": BRIEFS, "index": rows, "request": request,
            "index_ref": common.keep_json(ctx, "index.json", rows),
            "request_ref": dict(ctx.keep("request.txt", request.encode("utf-8"))),
        }
    )  # fmt: skip


def _run(ctx: Ctx, key: str, brief: str, reads: list[Any], ceiling: int) -> tuple[dict[str, Any], int]:
    reply = ctx.work(key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=ceiling)
    return reply, common.usage(reply)


def _usable(ctx: Ctx, keys: tuple[str, ...], brief: str, reads: list[Any], ceiling: int, take: Any) -> tuple[Any, int]:
    """A run's file as ``take`` reads it, run once more when it is unusable; the stop's tried line otherwise."""
    spent = 0
    for key in keys:
        reply, cost = _run(ctx, key, brief, reads, ceiling)
        spent += cost
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return f"{key}: {reply.get('error_code') or 'failed'}", spent
        try:
            return take(reply), spent
        except picks.Unusable:
            continue
    return f"{keys[0]}: no usable file after one more run", spent


def split_step(ctx: Ctx) -> Outcome:
    """The request's items, each held to its own words."""
    planned = ctx.result_of("index")
    brief = common.brief("split", planned["briefs"], BRIEF_DIR, BRIEFS)
    reads = [common.ref(planned["request_ref"], "request.txt")]
    got, spent = _usable(
        ctx, SPLIT_RUNS, brief, reads, SPLIT_CEILING_MICROS,
        lambda reply: picks.check_items(common.json_out(ctx, reply, ITEMS), planned["request"]),
    )  # fmt: skip
    if isinstance(got, str):
        return NeedHelp(WORK_FAILED, tried=got)
    return Done({"items": got, "usage_micros": spent})


def opened(items: list[dict[str, Any]], index: list[dict[str, Any]]) -> list[str]:
    """The files a find run may open: those whose name or folder relates to an item's words, the best scored
    first, at most :data:`MAX_OPEN`."""
    scored = []
    for r in index:
        best = max((relate.score(f"{r['name']} {r['folder']}", {"asked": i["asked"]}) for i in items), default=0)
        if best > 0:
            scored.append((-best, r["name"], r["id"]))
    return [fid for _s, _n, fid in sorted(scored)[:MAX_OPEN]]


def _find_reads(ctx: Ctx, planned: dict[str, Any], items: list[dict[str, Any]]) -> list[Any]:
    reads: list[Any] = [
        common.ref(planned["index_ref"], "index.json"),
        common.ref(planned["request_ref"], "request.txt"),
        common.ref(common.keep_json(ctx, ITEMS, {"items": items}), ITEMS),
    ]
    files = opened(items, planned["index"])
    if files:
        query = {"matter": str(_inputs(ctx)["matter"]), "files": files}
        reads.append({"source": "matter_files", "query": query, "as": "files"})
    return reads


def find_step(ctx: Ctx) -> Outcome:
    """Two independent reads, a third only where they differ; a pause between runs is not an attempt."""
    planned, items = ctx.result_of("index"), ctx.result_of("split")["items"]
    if not items:
        return Done({"runs": [], "usage_micros": 0})
    brief = common.brief("find", planned["briefs"], BRIEF_DIR, BRIEFS)
    reads = _find_reads(ctx, planned, items)

    def take(reply: dict[str, Any]) -> dict[int, list[str]]:
        return picks.parse_picks(common.json_out(ctx, reply, PICKS), items, planned["index"])

    runs: list[dict[int, list[str]]] = []
    spent = 0
    for r in (1, 2, 3):
        if r == 3 and not picks.disagreed(runs[0], runs[1]):
            break
        if ctx.should_pause():
            return Retry()
        got, cost = _usable(ctx, FIND_RUNS[2 * r - 2 : 2 * r], brief, reads, FIND_CEILING_MICROS, take)
        spent += cost
        if isinstance(got, str):
            return NeedHelp(WORK_FAILED, tried=got)
        runs.append(got)
    return Done({"runs": [{str(n): f for n, f in run.items()} for run in runs], "usage_micros": spent})


def _marks(given: dict[str, Any]) -> internal.Marks:
    words = tuple(str(w) for w in given.get("internal_words") or [])
    return internal.Marks(words=words, folders=tuple(str(f) for f in given.get("internal_folders") or []))


def _staged(item: dict[str, Any]) -> dict[str, Any]:
    """An item as the seat's writer takes it: ids, hashes and outcome tokens, and the asked words it holds to
    the request again. No name, no sentence and no page range: the seat reads the pages from the asked words
    itself (``jobs.records.send_plan.pages_of``, review item 2, 2026-12-09)."""
    out = {k: item[k] for k in ("n", "asked", "outcome", "agree") if k in item}
    out["files"] = [{"id": f["id"], "sha256": f.get("sha256")} for f in item["files"]]
    out["refused"] = [{"id": f["id"], "why": f["why"]} for f in item["refused"]]
    for key in ("candidates", "related", "also"):
        out[key] = [f["id"] for f in item.get(key) or []]
    out.update({k: item[k] for k in ("count", "over") if k in item})
    return out


def stage_step(ctx: Ctx) -> Outcome:
    """Each item settled by code on the facts of only the files it could be, and the record staged."""
    given, planned = _inputs(ctx), ctx.result_of("index")
    items = ctx.result_of("split")["items"]
    runs = [{int(n): list(f) for n, f in run.items()} for run in ctx.result_of("find")["runs"]]
    index = [dict(r) for r in planned["index"]]
    if items:
        need = picks.facts_needed(items, runs, index)
        facts = ctx.read("file_facts", {"matter": str(given["matter"]), "files": need})["facts"] if need else {}
        for r in index:
            r.update({k: facts[r["id"]].get(k) for k in ("sha256", "page_count")} if r["id"] in facts else {})
        settled = picks.settle(planned["request"], items, index, runs, _marks(given))
    else:
        settled = {"items": [], "attach": [], "whole": "not_told"}
    record = {"matter": str(given["matter"]), "items": [_staged(i) for i in settled["items"]]}
    record["attach"] = [{"id": f["id"], "sha256": f.get("sha256")} for f in settled["attach"]]
    if "whole" in settled:
        record["whole"] = settled["whole"]
    ctx.effect(STAGE, "seat", record)
    return Done(settled)


STEPS = {"index": index_step, "split": split_step, "find": find_step, "stage": stage_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing a run named: code settled every item (records_contract.picks)."""
    return CheckVerdict(ok=True)


__all__ = [
    "BRIEFS",
    "FIND_RUNS",
    "MAX_OPEN",
    "SPLIT_RUNS",
    "STAGE",
    "check_step",
    "find_step",
    "index_step",
    "opened",
    "run_step",
    "split_step",
    "stage_step",
]
