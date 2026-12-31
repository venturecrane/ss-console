"""The paper kind: a report built from the client's records and a library example, filed as one note.

Every step calls should_pause() first, so a drain or a stop is seen before any
work (scenario table, D19).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from document_deliverables.runs.api import Ask, CheckVerdict, Ctx, Done, Outcome, Retry

DOCUMENT_KIND = "report"


def _survey(ctx: Ctx) -> Outcome:
    return Done({"records": ctx.read("records", {})})


def _find_example(ctx: Ctx) -> Outcome:
    found = ctx.library.examples(DOCUMENT_KIND)
    if found:
        return Done({"example": found[0]["id"]})
    answer = ctx.answer("example_needed")
    if answer is None:
        return Ask("example_needed")
    return Done({"example": answer})


def _gather(ctx: Ctx) -> Outcome:
    request = {"topic": ctx.inputs()["topic"], "records": ctx.result_of("survey")["records"]}
    return Done({"notes": ctx.model("gather", request).content})


def _write(ctx: Ctx) -> Outcome:
    request = {
        "length": ctx.inputs()["length"],
        "notes": ctx.result_of("gather")["notes"],
        "example": ctx.result_of("find_example")["example"],
    }
    return Done({"text": ctx.model("write", request).content})


def _file(ctx: Ctx) -> Outcome:
    text = json.dumps(ctx.result_of("write")["text"], sort_keys=True)
    # The note's identity, never its words: the runner's tables hold no document text.
    ctx.effect("file_note", "notes", {"document_sha256": hashlib.sha256(text.encode()).hexdigest()})
    return Done({"filed": True})


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {
    "survey": _survey,
    "find_example": _find_example,
    "gather": _gather,
    "write": _write,
    "file": _file,
}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    key = {"gather": "notes", "write": "text"}.get(step_id)
    if key is None:
        return CheckVerdict(ok=True)
    return CheckVerdict(ok=isinstance(result, dict) and bool(result.get(key)), detail=f"{step_id} gave no {key}")
