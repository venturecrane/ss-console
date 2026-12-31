"""The advised kind: one paid draft run whose failure the second agent may send back with a note (D44).

``draft`` makes one work run keyed "draft" under one ceiling; its brief carries the stand-in worker's knobs and,
while the step's newest clearance is the second agent's, its note. A run that fails ends the step NeedHelp:
``blocked`` (a stop the second agent never attends) when the worker says so, else ``work_failed`` (marked
``second = true``) with the worker's code as tried. ``deliver`` files one note.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from document_deliverables.runs.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome

# The draft run's ceiling: the scenario table's DRAFT_CEILING_MICROS.
CEILING_MICROS = 100_000


def _draft(ctx: Ctx) -> Outcome:
    inputs = ctx.inputs()
    second = ctx.second_note()
    note = second["note"] if second else None
    brief = json.dumps({"draft": inputs, "note": note}, sort_keys=True)
    reply = ctx.work("draft", brief, reads=[], timeout_s=30, max_cost_micros=CEILING_MICROS)
    if not reply["ok"]:
        code = str(reply["error_code"])
        return NeedHelp("blocked" if code == "blocked" else "work_failed", tried=code)
    return Done({"drafted": True, "note": note})


def _deliver(ctx: Ctx) -> Outcome:
    ctx.effect("file_note", "notes", {"drafted": bool(ctx.result_of("draft")["drafted"])})
    return Done({"filed": True})


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {"draft": _draft, "deliver": _deliver}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    return CheckVerdict(ok=True)
