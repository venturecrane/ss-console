"""A replay that stops on a step whose input or answer came from a fallback ends ``reached_fallback_wall:<step>``:
plumbing proven up to that step, never the job's own failure and never a pass; a step that failed before any
fallback keeps its own failure (readiness_fallback ``judged``).

The cases that showed it (2026-12-13), each reproduced here by an invented kind of the same shape:
* a discovery set replayed from a rehearsal older than the request planner: the planner's pick run
  (packs/law_ca/work_order/job.py ``read``: ``pick`` then ``pick:again``) had no saved answer, got the stub's
  empty session twice, left no pleadings.json, and the step stopped ``work_failed``; the runner's second consult
  (``second-1``) got an empty answer too: fallbacks pick 2, second-1 1, read as ``help_work_failed``;
* a medical chronology: its facts calls answered by fallback (2), then its sort calls (2), and the sort step
  stopped ``work_failed`` on the empty answers.
A synthetic answer is never built to pass a step's content checks: stub replays prove the plumbing; content is
proven by saved answers or the first real request.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters import readiness_fallback, readiness_replay, readiness_sweep, seat_job
from workrunner_adapters.stub_worker import Answers, StubModel, StubWorker, stub_paths

HEAD = """kind = "{name}"
version = 1
plugin = "plugin.py"
max_attempts = 1
retry_backoff_s = 0

[cost]
cap_micros = 20000000

[stops.work_failed]
text = "the run left no result."
second = {second}
"""
STEP = """
[[step]]
id = "{id}"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 60
{after}"""
OK = """

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""
#: The planner's shape: a pick run whose file the step needs, run once more when it left none.
PLANNER = (
    """from workrunner.api import CheckVerdict, Done, NeedHelp


def run_step(step_id, ctx):
    for key in ("pick", "pick:again"):
        reply = ctx.work(key, "pick the papers", reads=[], timeout_s=60)
        if any(f.get("name") == "pleadings.json" for f in reply.get("files") or []):
            return Done({"picked": True})
    return NeedHelp("work_failed", tried="pick: no usable file after one more run")
"""
    + OK
)
#: The chronology's shape: direct model calls per stage, each asked once more; facts takes what it gets, sort
#: needs an order it can use and stops without one.
CHRONOLOGY = (
    """from workrunner.api import CheckVerdict, Done, NeedHelp


def run_step(step_id, ctx):
    texts = [ctx.model(k, {"brief": step_id, "messages": []}).content.get("text") for k in (step_id, step_id + ":2")]
    if step_id == "facts":
        return Done({"facts": len([t for t in texts if t])})
    if any(texts):
        return Done({"sorted": True})
    return NeedHelp("work_failed", tried="sort: no order after one more call")
"""
    + OK
)
#: A step that fails on its own, before any call: the second consult after it is the only fallback.
OWN = (
    """from workrunner.api import CheckVerdict, NeedHelp


def run_step(step_id, ctx):
    return NeedHelp("work_failed", tried="the step's own failure")
"""
    + OK
)


def _replayed(tmp: Path, name: str, plugin: str, steps: list[str], second: bool) -> dict[str, Any]:
    """The invented kind through the runner on the stub with fallbacks, judged as the sweep judges a replay."""
    kind = tmp / "packs" / name
    kind.mkdir(parents=True)
    toml = HEAD.format(name=name, second=str(second).lower())
    for n, step in enumerate(steps):
        toml += STEP.format(id=step, after=f'after = ["{steps[n - 1]}"]\n' if n else "")
    (kind / "kind.toml").write_text(toml)
    (kind / "plugin.py").write_text(plugin)
    registry = Registry([tmp / "packs"])
    home = tmp / "replay"
    state = home / "state"
    state.mkdir(parents=True)
    answers = Answers(None, strict=True, fallback=True)
    with stub_paths(answers):
        ports = standin_ports(state / "standins.db", clock=SystemClock())
        ports.worker, ports.model = StubWorker(answers), StubModel(answers)  # type: ignore[assignment]
        st = store.Store(state / "state.db")
        job = intake.submit(st, registry, kind=name, inputs={}, routine_id="readiness", reply_to=None,
                            now=SystemClock().now(), cost_cap_micros=20_000_000)  # fmt: skip
        runner = Runner(Runtime(st, registry, ports, state), slots=1)
        runner.start()
        try:
            readiness_replay.drive_answering(runner, st, job, time.monotonic() + 60, registry, True)
        finally:
            runner.close()
        ending = seat_job.ending(st.conn, job)
    line = {"ending": ending, "fallback_steps": readiness_fallback.counted(dict(answers.fallbacks), [])}
    line["fallback_marks"] = sorted([t, step] for t, step in answers.fallback_marks)
    return {"line": line, "stages": dict(answers.fallbacks), "got": readiness_sweep.outcome(line, home)}


def test_the_planners_shape_reaches_the_fallback_wall_at_its_step(tmp_path: Path) -> None:
    r = _replayed(tmp_path, "fb_planner", PLANNER, ["read"], second=True)
    assert r["line"]["ending"] == "help_work_failed"
    assert r["stages"] == {"pick": 2, "second-1": 1}  # the case's own counts
    got = r["got"]
    assert (got["outcome"], got["code"]) == ("reached_fallback_wall", "reached_fallback_wall:read"), got
    assert got["failed"] == {"outcome": "stopped", "code": "help_work_failed"}  # its own ending, kept beside


def test_a_rehearsal_laid_out_again_through_its_seat_job_still_walls(tmp_path: Path) -> None:
    """runner-7b5133e8f3d5's shape (discovery_set from a rehearsal, pick 2, second-1 1, help_work_failed): a
    runner-only job whose folders were cleaned is replayed through its seat job (readiness_replay ``relay``), so its
    runner state is under ``<scratch>/home/<job>/state``, not the scratch's own ``state``, and the sweep judges it
    with the scratch as its home. The failure was not dated there and read as the job's own."""
    import shutil

    r = _replayed(tmp_path, "fb_planner_relaid", PLANNER, ["read"], second=True)
    scratch = tmp_path / "replay"
    relaid = scratch / "home" / "01JQ7Z8K3M4N5P6R7S8T9V0W1X"
    relaid.mkdir(parents=True)
    shutil.move(str(scratch / "state"), str(relaid / "state"))
    assert r["stages"] == {"pick": 2, "second-1": 1}
    got = readiness_sweep.outcome(r["line"], scratch)
    assert (got["outcome"], got["code"]) == ("reached_fallback_wall", "reached_fallback_wall:read"), got


def test_the_chronologys_shape_reaches_the_fallback_wall_at_its_step(tmp_path: Path) -> None:
    r = _replayed(tmp_path, "fb_chron", CHRONOLOGY, ["facts", "sort"], second=False)
    assert r["line"]["ending"] == "help_work_failed"
    assert r["stages"] == {"facts": 2, "sort": 2}  # the case's own counts
    assert r["got"]["code"] == "reached_fallback_wall:sort", r["got"]


def test_a_step_that_failed_before_the_first_fallback_keeps_its_own_failure(tmp_path: Path) -> None:
    r = _replayed(tmp_path, "fb_own", OWN, ["plan"], second=True)
    assert r["stages"] == {"second-1": 1}  # the only fallback is the consult after the step stopped
    assert r["got"] == {"outcome": "stopped", "code": "help_work_failed"}, r["got"]


#: The negotiation watch's shape (packs/law_ca/negotiation/job.py ``read_step``): three reads of each batch, each run
#: once more when it left no usable events.json; one that never does is the declared stop ``work_failed``, which the
#: lane ends failed (lane_sitting ``after``: ``could_not_work_failed``), its help request left open in the state.
NEGOTIATION = (
    """from workrunner.api import CheckVerdict, Done, NeedHelp


def run_step(step_id, ctx):
    for key in ("read:1:1", "read:1:1:again"):
        reply = ctx.work(key, "read the documents", reads=[], timeout_s=60)
        if any(f.get("name") == "events.json" for f in reply.get("files") or []):
            return Done({"reads": 1})
    return NeedHelp("work_failed", tried="read 1 of batch 1: no usable events.json after one more run")
"""
    + OK
)


def test_the_negotiation_slots_failed_reads_reach_the_fallback_wall(tmp_path: Path) -> None:
    """A kept slot with no saved answers: its reads on the stub's empty sessions end could_not_work_failed, the
    slot's own reading runs (never the seat's plan read, which ends on its own code before any run)."""
    r = _replayed(tmp_path, "fb_negotiation", NEGOTIATION, ["read"], second=False)
    assert r["stages"] == {"read": 2}
    line = {**r["line"], "ending": "could_not_work_failed"}  # as the lane ends it
    got = readiness_sweep.outcome(line, tmp_path / "replay")
    assert (got["outcome"], got["code"]) == ("reached_fallback_wall", "reached_fallback_wall:read"), got
    assert got["failed"] == {"outcome": "stopped", "code": "could_not_work_failed"}


#: A fallback served to a step other than the one that later failed (the draft's own call, say).
UNRELATED = {"fallback_steps": {"n": 1, "steps": {"pick": 1}}, "fallback_marks": [[1.0, "draft"]]}


def test_an_undatable_stop_after_a_fallback_is_a_wall_and_a_crash_is_its_own(tmp_path: Path) -> None:
    """No open help request to date it by. A stop after any fallback is never the job's verdict (2026-12-14): it is
    the wall at the step the first fallback fed. A crash in the sitting or finish code is today's code's own
    finding, however many fallbacks came before."""
    refused = {"outcome": "stopped", "code": "deliver_refused_locally"}
    assert readiness_fallback.judged(refused, UNRELATED, tmp_path) == {
        "outcome": "reached_fallback_wall", "code": "reached_fallback_wall:draft", "failed": refused}  # fmt: skip
    crashed = {"outcome": "crashed", "exception": "KeyError", "first_frame": "finish_from.py:88 write_manifest"}
    assert readiness_fallback.judged(crashed, UNRELATED, tmp_path) == crashed
    assert readiness_sweep.outcome({"crash": {"exception": "KeyError", "first_frame": "dry_sitting.py:1 run"},
                                    **UNRELATED}, tmp_path)["outcome"] == "crashed"  # fmt: skip


def test_a_step_that_failed_after_a_fallback_fed_another_step_is_the_wall_there(tmp_path: Path) -> None:
    """The failing step was not itself fed, but the run went on from a made-up answer before it stopped: the wall,
    at the step the first fallback fed, never the job's verdict (2026-12-14)."""
    r = _replayed(tmp_path, "fb_planner2", PLANNER, ["read"], second=True)
    moved = {**r["line"], "fallback_marks": [[t, "another_step"] for t, _s in r["line"]["fallback_marks"]]}
    got = readiness_sweep.outcome(moved, tmp_path / "replay")
    assert got["outcome"] == "reached_fallback_wall" and got["code"] == "reached_fallback_wall:another_step", got
    assert got["failed"] == {"outcome": "stopped", "code": "help_work_failed"}


def test_a_wall_is_never_a_pass_and_a_wait_is_left_as_it_is(tmp_path: Path) -> None:
    stopped = {"outcome": "stopped", "code": "help_work_failed"}
    assert readiness_fallback.judged(stopped, {"ending": "help_work_failed"}, tmp_path) == stopped
    waiting = {"outcome": "stopped", "code": "asked_firm:example_needed"}
    assert readiness_fallback.judged(waiting, UNRELATED, tmp_path) == waiting
    for held in ("needs_smd:work_failed", "plan_refused:no_envelope", "help_base_not_short_form"):  # every stop kind
        got = readiness_fallback.judged({"outcome": "stopped", "code": held}, UNRELATED, tmp_path)
        assert got["outcome"] == "reached_fallback_wall" and got["code"] == "reached_fallback_wall:draft", got
    assert readiness_sweep._worst({"reached_fallback_wall": 1, readiness_sweep.WITH_FALLBACKS: 1}) == (
        "reached_fallback_wall"
    )
    assert not readiness_sweep.passed({"kinds": {"k": {"verdict": "reached_fallback_wall"}}})
