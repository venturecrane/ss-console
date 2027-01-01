"""The batches kind: plan, read in many work runs under one ceiling each, keep one exhibit, file one folder.

``read`` is the shape of a step that reads a large set of papers a batch at a
time: one work run per batch, keyed ``b1``, ``b2``... in order, each under its
own cost ceiling, asking whether to pause before every batch. A batch's request
carries no attempt number and no help round, so a retry, a resume or a restart
asks the same request and a settled batch replays at no cost (scenario table,
D37). ``exhibits`` writes its file in the attempt's scratch folder and keeps it
by name, so its bytes never cross the pipe.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

from document_deliverables.runs.api import CheckVerdict, Ctx, Done, Outcome, Retry

# One batch's ceiling: the scenario table's BATCH_CEILING_MICROS.
CEILING_MICROS = 100_000
EXHIBIT = "exhibit.pdf"


def _plan(ctx: Ctx) -> Outcome:
    return Done({"batches": int(ctx.inputs()["batches"])})


def _read(ctx: Ctx) -> Outcome:
    inputs = ctx.inputs()
    read = []
    for batch in range(1, int(ctx.result_of("plan")["batches"]) + 1):
        if ctx.should_pause():
            return Retry()  # the runner pauses the task; this outcome is not counted
        brief = json.dumps({"batch": batch, "fail": inputs["fail"]}, sort_keys=True)
        reply = ctx.work(f"b{batch}", brief, reads=[], timeout_s=30, max_cost_micros=CEILING_MICROS)
        if not reply["ok"]:
            return Retry()
        read.append(reply["result"])
    return Done({"read": read})


def _exhibits(ctx: Ctx) -> Outcome:
    size = int(ctx.inputs()["exhibit_bytes"])
    if not size:
        return Done({"exhibit": None})
    path = os.path.join(ctx.scratch(), EXHIBIT)
    with open(path, "wb") as fh:
        fh.truncate(size)  # sparse: the test writes no data it does not need
    return Done({"exhibit": ctx.keep_file(EXHIBIT, EXHIBIT)})


def _deliver(ctx: Ctx) -> Outcome:
    exhibit = ctx.result_of("exhibits")["exhibit"]
    # The folder's identity, never its contents: the runner's tables hold no document text.
    ctx.effect("file_folder", "folders", {"exhibit_sha256": exhibit and exhibit["sha256"]})
    return Done({"filed": True})


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {
    "plan": _plan,
    "read": _read,
    "exhibits": _exhibits,
    "deliver": _deliver,
}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    return CheckVerdict(ok=True)
