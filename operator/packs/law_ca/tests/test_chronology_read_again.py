"""A batch whose records run leaves no result is run once more before the job goes to a person.

On a firm's practice run (2026-12-07) one batch's agent finished without writing its answer, the job went
straight to help, and the same batch read cleanly when a person resumed it. Such a run is settled as its
key's answer, so the one more run goes under its own key (``records:<n>:again``): a new paid run inside the
job's cap, and settled in its turn. A second empty run goes to help as it always did."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import task
from packs.law_ca.tests.chron_support import Ctx, run
from document_deliverables.runs.api import NeedHelp

EMPTY = {"ok": False, "error_code": "no_output", "files": [], "usage_micros": 700}


class EmptyFirst(Ctx):
    """A stand-in whose agent leaves nothing on the named keys, and reads normally on every other."""

    def __init__(self, tmp: Path, empty: set[str]) -> None:
        super().__init__(tmp)
        self.empty = empty

    def work(self, call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
        if call_key in self.empty:
            self.calls.append((call_key, kw.get("max_cost_micros")))
            return dict(EMPTY)
        return super().work(call_key, brief, **kw)


def _read_keys(ctx: Ctx) -> list[str]:
    return [k for k, _ in ctx.calls if k.startswith("records:")]


def test_an_empty_batch_is_read_once_more_and_the_task_goes_on(tmp_path: Path) -> None:
    ctx = EmptyFirst(tmp_path, {"records:0"})
    step, outcome = run(ctx, until="read")
    assert step == "read" and not isinstance(outcome, NeedHelp), outcome
    keys = _read_keys(ctx)
    assert keys[:2] == ["records:0", "records:0:again"]  # one more run, under its own key
    assert keys.count("records:0:again") == 1 and not any(k.endswith(":again") for k in keys[2:])
    assert outcome.result["read_again"] == [0]
    assert outcome.result["usage_micros"] >= EMPTY["usage_micros"]  # the empty run's cost is counted


def test_a_batch_empty_twice_goes_to_help_as_before(tmp_path: Path) -> None:
    ctx = EmptyFirst(tmp_path, {"records:0", "records:0:again"})
    step, outcome = run(ctx, until="read")
    assert step == "read" and isinstance(outcome, NeedHelp)
    assert outcome.stop_code == "work_failed" and outcome.tried == "read batch 1: no_output"
    assert _read_keys(ctx) == ["records:0", "records:0:again"]  # two runs, never a third


def test_a_run_that_failed_otherwise_is_not_run_again(tmp_path: Path) -> None:
    """Only an empty result gets the one more run: a run out of time or budget goes to help at once."""

    class TimedOut(Ctx):
        def work(self, call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
            if call_key == "records:0":
                self.calls.append((call_key, kw.get("max_cost_micros")))
                return {"ok": False, "error_code": "timeout", "files": [], "usage_micros": 700}
            return super().work(call_key, brief, **kw)

    ctx = TimedOut(tmp_path)
    step, outcome = run(ctx, until="read")
    assert isinstance(outcome, NeedHelp) and outcome.tried == "read batch 1: timeout"
    assert _read_keys(ctx) == ["records:0"]


def test_the_keys_bound_the_runs_of_one_batch() -> None:
    assert len(task.RECORDS_KEYS) == 2 and task.RECORDS_KEYS[0].format(n=3) == "records:3"


def test_a_read_json_cut_short_is_no_usable_result_and_is_read_once_more(tmp_path: Path) -> None:
    class CutShort(Ctx):
        def work(self, call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
            if call_key == "records:0":
                self.calls.append((call_key, kw.get("max_cost_micros")))
                return {"ok": True, "files": [self.keep("read.json", b'{"pages": [')], "usage_micros": 700}
            return super().work(call_key, brief, **kw)

    ctx = CutShort(tmp_path)
    step, outcome = run(ctx, until="read")
    assert not isinstance(outcome, NeedHelp), outcome
    assert _read_keys(ctx)[:2] == ["records:0", "records:0:again"]
