"""The posting kind: prepare an entry, then post it. Whether it goes out at once is the level's call, not this file's."""

from __future__ import annotations

from typing import Any

from document_deliverables.runs.api import CheckVerdict, Ctx, Done, Outcome, Retry


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    if step_id == "prepare_entry":
        return Done({"entry": ctx.inputs()["entry"]})
    if step_id == "post":
        ctx.effect("post_entry", "board", {"entry": ctx.result_of("prepare_entry")["entry"]})
        return Done({"posted": True})
    raise ValueError(f"posting has no step {step_id!r}")


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    return CheckVerdict(ok=True)
