"""A read batch whose run leaves no result is run once more before the job goes to a person.

On a firm's practice run (2026-12-07) one batch's agent finished without writing read.json, the job went
straight to help, and the same batch read cleanly when a person resumed it. Such a run is settled as its
key's answer, so the one more run goes under its own key (``read:<n>:again``): a new paid run inside the
job's cap, and settled in its turn. A second empty run goes to help as it always did."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import job
from packs.law_ca.tests.chron_support import Ctx, run
from workrunner.api import NeedHelp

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
    return [k for k, _ in ctx.calls if k.startswith("read:")]


def test_an_empty_batch_is_read_once_more_and_the_job_goes_on(tmp_path: Path) -> None:
    ctx = EmptyFirst(tmp_path, {"read:0"})
    step, outcome = run(ctx, until="read")
    assert step == "read" and not isinstance(outcome, NeedHelp), outcome
    keys = _read_keys(ctx)
    assert keys[:2] == ["read:0", "read:0:again"]  # one more run, under its own key
    assert keys.count("read:0:again") == 1 and not any(k.endswith(":again") for k in keys[2:])
    assert outcome.result["read_again"] == [0]
    assert outcome.result["usage_micros"] >= EMPTY["usage_micros"]  # the empty run's cost is counted


def test_a_batch_empty_twice_goes_to_help_as_before(tmp_path: Path) -> None:
    ctx = EmptyFirst(tmp_path, {"read:0", "read:0:again"})
    step, outcome = run(ctx, until="read")
    assert step == "read" and isinstance(outcome, NeedHelp)
    assert outcome.stop_code == "work_failed" and outcome.tried == "read batch 1: no_output"
    assert _read_keys(ctx) == ["read:0", "read:0:again"]  # two runs, never a third


def test_a_run_that_failed_otherwise_is_not_run_again(tmp_path: Path) -> None:
    """Only an empty result gets the one more run: a run out of time or budget goes to help at once."""

    class TimedOut(Ctx):
        def work(self, call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
            if call_key == "read:0":
                self.calls.append((call_key, kw.get("max_cost_micros")))
                return {"ok": False, "error_code": "timeout", "files": [], "usage_micros": 700}
            return super().work(call_key, brief, **kw)

    ctx = TimedOut(tmp_path)
    step, outcome = run(ctx, until="read")
    assert isinstance(outcome, NeedHelp) and outcome.tried == "read batch 1: timeout"
    assert _read_keys(ctx) == ["read:0"]


def test_the_keys_bound_the_runs_of_one_batch() -> None:
    assert len(job.READ_KEYS) == 2 and job.READ_KEYS[0].format(n=3) == "read:3"


def test_the_one_more_run_with_no_room_at_the_cap_goes_to_help_not_to_the_firm(tmp_path: Path) -> None:
    """Only the one more run is asked to be told at the cap (the runner's half: workrunner/tests/
    test_work_reply_at_cap.py); told, the step stops at help with its own code."""
    asked: dict[str, bool] = {}

    class NoRoom(Ctx):
        def work(self, call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
            asked[call_key] = bool(kw.get("reply_at_cap"))
            if call_key == "read:0":
                self.calls.append((call_key, kw.get("max_cost_micros")))
                return dict(EMPTY)
            if call_key == "read:0:again":
                self.calls.append((call_key, kw.get("max_cost_micros")))
                return {"ok": False, "error_code": job.OVER_CAP, "files": [], "usage_micros": 0}
            return super().work(call_key, brief, **kw)

    ctx = NoRoom(tmp_path)
    step, outcome = run(ctx, until="read")
    assert isinstance(outcome, NeedHelp) and outcome.stop_code == "read_again_over_cap", outcome
    assert asked["read:0"] is False and asked["read:0:again"] is True


def test_a_read_json_cut_short_is_no_usable_result_and_is_read_once_more(tmp_path: Path) -> None:
    class CutShort(Ctx):
        def work(self, call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
            if call_key == "read:0":
                self.calls.append((call_key, kw.get("max_cost_micros")))
                return {"ok": True, "files": [self.keep("read.json", b'{"pages": [')], "usage_micros": 700}
            return super().work(call_key, brief, **kw)

    ctx = CutShort(tmp_path)
    step, outcome = run(ctx, until="read")
    assert not isinstance(outcome, NeedHelp), outcome
    assert _read_keys(ctx)[:2] == ["read:0", "read:0:again"]
