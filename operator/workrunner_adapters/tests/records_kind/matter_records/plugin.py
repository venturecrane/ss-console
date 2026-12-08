"""The stand-in records kind: the listing and marks read, one paid selecting run over the matter's files, one
staged send whose items are the test's plan, given as the request's words (``ask``: {"items": [...]} in the
real kind's payload shape, or {"stop": "<code>"})."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

CEILING_MICROS = 100_000


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


def _plan(ctx: Ctx) -> dict[str, Any]:
    return json.loads(str(ctx.inputs()["ask"]))


def _inventory(ctx: Ctx) -> Outcome:
    listed = json.loads(Path(str(ctx.read("listing", {"matter": _matter(ctx)})["path"])).read_text())
    marks = ctx.read("firm_marks", {"matter": _matter(ctx)})
    counts = {f["file_id"]: f["page_count"] for f in listed["files"]}
    return Done({"files": len(listed["files"]), "counts": counts, "marks": marks})


def _select(ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    reads = [{"source": "matter_files", "query": {"matter": _matter(ctx)}, "as": "files"}]
    reply = ctx.work("select", "choose", reads=reads, timeout_s=30, max_cost_micros=CEILING_MICROS)
    if not reply["ok"]:
        return Retry()
    plan = _plan(ctx)
    if plan.get("stop"):
        return NeedHelp(str(plan["stop"]), tried="the test's plan")
    counts = {}
    for f in [f for i in plan["items"] for f in i.get("files") or [] if f.get("pages")]:
        # A range is judged against the file's page count, asked for as the kind asks (the listing has none).
        counts[f["file_id"]] = ctx.read("page_count", {"matter": _matter(ctx), "file": f["file_id"]})["page_count"]
    if any(c is None for c in counts.values()):
        return NeedHelp("selection_unusable", tried="a range of a file with no page count")
    return Done({"items": plan["items"], "counts": counts})


def _send(ctx: Ctx) -> Outcome:
    matter = _matter(ctx)
    items = ctx.result_of("select")["items"]
    attach = [f for i in items for f in i.get("files") or []]
    ctx.effect("send_records:0", matter, {"matter": matter, "items": items, "attach": attach, "advice": []})
    return Done({"outcomes": [i["outcome"] for i in items]})


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    return {"inventory": _inventory, "select": _select, "send": _send}[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    return CheckVerdict(ok=True)
