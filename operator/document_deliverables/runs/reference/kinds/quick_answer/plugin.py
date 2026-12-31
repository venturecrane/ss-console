"""The quick_answer kind: one code step that answers from the question alone."""

from __future__ import annotations

from typing import Any

from document_deliverables.runs.api import CheckVerdict, Ctx, Done, Outcome, Retry


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if step_id != "answer":
        raise ValueError(f"quick_answer has no step {step_id!r}")
    if ctx.should_pause():
        return Retry()
    question = ctx.inputs()["question"]
    return Done({"answer": f"the answer to: {question}"})


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    return CheckVerdict(ok=isinstance(result, dict) and bool(result.get("answer")))
