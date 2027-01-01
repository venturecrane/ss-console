"""The scripted kind: its work step does what its inputs tell it to, so the runner can be pushed into every corner.

block_times: NeedHelp on the first N runs in the task's life. ask: ask that
question until an answer is held. plant_wrong: every result fails the check.
hang: never return. vary_calls and plant_wrong: the model request names the
run, so a second attempt is a different (paid) call. retry_times: Retry on the
first N runs, before any call. hold: run until the runner pauses it.

The run count is kept with ctx.save(), so it survives attempts, help and a kill.
"""

from __future__ import annotations

import time
from typing import Any

from document_deliverables.runs.api import Ask, CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

_HOLD_POLL_S = 0.05


def _count_run(ctx: Ctx) -> int:
    runs = int((ctx.saved() or {}).get("runs", 0)) + 1
    ctx.save({"runs": runs})
    return runs


def _work(ctx: Ctx) -> Outcome:
    inputs = ctx.inputs()
    runs = _count_run(ctx)
    if runs <= int(inputs.get("retry_times", 0)):
        return Retry()
    if runs <= int(inputs.get("block_times", 0)):
        return NeedHelp("scripted_block", tried=f"run {runs}")
    code = inputs.get("ask")
    if code and ctx.answer(code) is None:
        return Ask(code)
    if inputs.get("hang"):
        while True:
            time.sleep(1)
    if inputs.get("hold"):
        while not ctx.should_pause():
            time.sleep(_HOLD_POLL_S)
        return Retry()
    request: dict[str, Any] = {"label": inputs["label"], "note": inputs.get("note")}
    if inputs.get("vary_calls") or inputs.get("plant_wrong"):
        request["run"] = runs
    result: dict[str, Any] = {"label": inputs["label"], "reply": ctx.model("work", request).content}
    if inputs.get("plant_wrong"):
        result["wrong"] = True
    return Done(result)


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    if step_id == "prepare":
        return Done({"label": ctx.inputs()["label"]})
    if step_id == "work":
        return _work(ctx)
    if step_id == "send":
        ctx.effect("send_message", "outbox", {"work": ctx.result_of("work")})
        return Done({"sent": True})
    raise ValueError(f"scripted has no step {step_id!r}")


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    if step_id != "work":
        return CheckVerdict(ok=True)
    wrong = isinstance(result, dict) and bool(result.get("wrong"))
    return CheckVerdict(ok=not wrong, detail="a planted wrong result" if wrong else "")
