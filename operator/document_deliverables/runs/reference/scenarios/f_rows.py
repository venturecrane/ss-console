"""Rows for a step that makes many paid work runs (batches), each under its own cost ceiling.

Written before the frame change, as its answer key; the frame builder makes them pass.
Until the frame has a per-run ceiling on Ctx.work and the ``batches`` reference kind,
they are data only: scenarios.ALL does not include them yet, and FRAME_BATCH_ROWS names
them for the builder who folds them in (BATCHES.md). Vocabulary and decisions D37 to
D43: schema_batch.py. Every value is made up.
"""

from __future__ import annotations

from .schema import (
    Act,
    AdvanceClock,
    AnswerClient,
    Drain,
    HelperClear,
    KillAt,
    Obstacle,
    RestartWithKindVersion,
    Said,
    Scenario,
)
from .schema_agent import turn_moment
from .schema_batch import (
    BATCH_CEILING_MICROS,
    BATCH_COST_MICROS,
    DEFER_USAGE_LIMIT_S,
    EXHIBIT_BYTES,
    MAX_CODE_KEPT_BYTES,
    BatchExpect,
    DrainInCall,
)

_B = BATCH_COST_MICROS
_SIX = (1, 1, 1, 1, 1, 1)
_START = ("submitted", "response_sent", "claimed")
_PLAN = ("step_committed",)
_READ_TO_DELIVER = ("step_committed",) * 3  # read, exhibits, deliver
_SEND_AND_FINISH = ("effect_staged", "effect_sent", "effect_confirmed", "response_sent", "finished")
_DONE = (Said("got_it"), Said("here_it_is"))
_FILED = (Act("file_folder", 1, "confirmed"),)
_INPUTS = {"batches": 6, "fail": [], "exhibit_bytes": 0}
_FINISHED_EVENTS = _START + _PLAN + _READ_TO_DELIVER + _SEND_AND_FINISH


def _fail(batch: int, code: str, times: int) -> dict:
    return {**_INPUTS, "fail": [{"batch": batch, "code": code, "times": times}]}


def _finished(
    *, events: tuple[str, ...] = _FINISHED_EVENTS, runs: tuple[int, ...] = _SIX, spend: int | None = None, **kw
) -> BatchExpect:
    cost = sum(runs) * _B if spend is None else spend
    base = {
        "state": "finished",
        "events": events,
        "responses": _DONE,
        "acts": _FILED,
        "spend_min": cost,
        "spend_max": cost,
        "worker_runs": runs,
        "run_ceiling_micros": BATCH_CEILING_MICROS,
    }
    base.update(kw)
    return BatchExpect(**base)


ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="f_batches_all_settle",
        title="Six batches each reserve their own ceiling, never the task's room, and settle; the task finishes",
        kind="batches",
        inputs=_INPUTS,
        expect=_finished(),
    ),
    Scenario(
        id="f_batches_kill_during_batch_4",
        title="Killed after batch 3 settled, while batch 4 ran: batches 1 to 3 replay free, batch 4 runs again",
        kind="batches",
        inputs=_INPUTS,
        # The 4th call_returned is batch 4's: its run was made and its reply lost, so its reservation is
        # presumed (one ceiling) and it is run again; 1 to 3 settled and are never asked of the worker again.
        script=(KillAt(point="call_returned", ordinal=4),),
        kill_matrix=False,
        expect=_finished(
            events=_START + _PLAN + ("recovered", "claimed") + _READ_TO_DELIVER + _SEND_AND_FINISH,
            runs=(1, 1, 1, 2, 1, 1),
            spend=6 * _B + BATCH_CEILING_MICROS,
        ),
    ),
    Scenario(
        id="f_batches_drain_after_batch_2",
        title="A release drains the runner after batch 2 settled: no attempt counted, it resumes at batch 3",
        kind="batches",
        inputs=_INPUTS,
        script=(Drain(when=turn_moment("read", 2)), RestartWithKindVersion(version=1)),
        expect=_finished(
            events=_START + _PLAN + ("paused_for_release", "claimed") + _READ_TO_DELIVER + _SEND_AND_FINISH
        ),
    ),
    Scenario(
        id="f_batches_drain_during_batch_2",
        title="A drain asked while batch 2's run is in flight: that run settles, the step pauses before batch 3",
        kind="batches",
        inputs=_INPUTS,
        script=(DrainInCall(call=2), RestartWithKindVersion(version=1)),
        expect=_finished(
            events=_START + _PLAN + ("paused_for_release", "claimed") + _READ_TO_DELIVER + _SEND_AND_FINISH
        ),
    ),
    Scenario(
        id="f_batches_usage_limit_waits",
        title="Batch 3 comes back usage_limit: not settled, not an attempt; the task waits and is not claimed early",
        kind="batches",
        # times=2: a usage limit outlives a reply lost to a kill (kill matrix call_returned on b3), so the
        # re-run after recovery is refused again and the task still waits; unkilled, only the first run is made.
        inputs=_fail(3, "usage_limit", 2),
        expect=BatchExpect(
            state="queued",
            events=_START + _PLAN + ("step_deferred",),
            responses=(Said("got_it"),),
            spend_min=2 * _B,
            spend_max=2 * _B,
            worker_runs=(1, 1, 1, 0, 0, 0),
            run_ceiling_micros=BATCH_CEILING_MICROS,
        ),
    ),
    Scenario(
        id="f_batches_usage_limit_then_runs",
        title="After the usage-limit wait batch 3 runs again and succeeds; batches 1 and 2 are not paid again",
        kind="batches",
        inputs=_fail(3, "usage_limit", 1),
        script=(AdvanceClock(seconds=DEFER_USAGE_LIMIT_S),),
        expect=_finished(
            events=_START + _PLAN + ("step_deferred", "claimed") + _READ_TO_DELIVER + _SEND_AND_FINISH,
            runs=(1, 1, 2, 1, 1, 1),
            spend=6 * _B,  # the usage-limit run cost nothing
        ),
    ),
    Scenario(
        id="f_batches_no_time_left_then_runs",
        title="Batch 3 comes back no_time_left: not settled, not an attempt; the next claim runs it again at once",
        kind="batches",
        inputs=_fail(3, "no_time_left", 1),
        expect=_finished(
            events=_START + _PLAN + ("step_deferred", "claimed") + _READ_TO_DELIVER + _SEND_AND_FINISH,
            runs=(1, 1, 2, 1, 1, 1),
            spend=6 * _B,
        ),
    ),
    Scenario(
        id="f_batches_bad_result_twice_help",
        title="Batch 3 comes back bad: the retry replays that settled failure free, and help is asked",
        kind="batches",
        inputs=_fail(3, "bad_exit", 2),
        expect=BatchExpect(
            state="waiting_help",
            events=_START + _PLAN + ("step_retry", "step_retry", "help_requested"),
            responses=(Said("got_it"),),
            obstacles=(Obstacle("read", "attempts_exhausted"),),
            spend_min=3 * _B,
            spend_max=3 * _B,
            worker_runs=(1, 1, 1, 0, 0, 0),
            run_ceiling_micros=BATCH_CEILING_MICROS,
        ),
    ),
    Scenario(
        id="f_batches_bad_result_cleared",
        title="Help clears the bad batch: only batch 3 runs again; batches 1 and 2 replay free across the clearance",
        kind="batches",
        inputs=_fail(3, "bad_exit", 1),
        script=(HelperClear(clearance="the records for batch 3 were re-pulled"),),
        expect=_finished(
            events=_START
            + _PLAN
            + ("step_retry", "step_retry", "help_requested", "help_cleared", "claimed")
            + _READ_TO_DELIVER
            + _SEND_AND_FINISH,
            runs=(1, 1, 2, 1, 1, 1),
            spend=7 * _B,  # the bad run was made and paid
            obstacles=(Obstacle("read", "attempts_exhausted"),),
        ),
    ),
    Scenario(
        id="f_batches_cap_before_batch_5",
        title="The task's cap leaves less than one ceiling before batch 5: the client is asked; after yes 5 and 6 run, 1 to 4 replay free",
        kind="batches",
        inputs=_INPUTS,
        # Before batch 5: 4 x 60,000 spent; 240,000 + one 100,000 ceiling > 300,000. A run that reserved the whole
        # room instead would get past batch 5 and stop at batch 6: this row tells the two apart.
        cost_cap_micros=300_000,
        script=(AnswerClient(code="cost_limit", value="yes"),),
        kill_skip=("call_reserved", "call_returned"),  # a kill there is our crash: help, not the client
        expect=_finished(
            events=_START
            + _PLAN
            + ("cost_limit_reached", "question_asked", "response_sent", "cost_yes", "claimed")
            + _READ_TO_DELIVER
            + _SEND_AND_FINISH,
            responses=(Said("got_it"), Said("need_something", "cost_limit"), Said("here_it_is")),
            cost_limit_hit="cap",
        ),
    ),
    Scenario(
        id="f_batches_keeps_40_mib_exhibit",
        title="The exhibits code step keeps a 40 MiB file; accepted under the 256 MiB ceiling for a code step",
        kind="batches",
        inputs={**_INPUTS, "exhibit_bytes": EXHIBIT_BYTES},
        expect=_finished(kept_exhibit_bytes=EXHIBIT_BYTES),
    ),
    Scenario(
        id="f_batches_exhibit_over_ceiling_refused",
        title="An exhibit one byte over 256 MiB is refused as a keep is today; the step fails twice and help is asked",
        kind="batches",
        inputs={**_INPUTS, "exhibit_bytes": MAX_CODE_KEPT_BYTES + 1},
        kill_matrix=False,  # a 256 MiB file per crash point; the ending is help either way
        expect=BatchExpect(
            state="waiting_help",
            events=_START + _PLAN + ("step_committed", "step_retry", "step_retry", "help_requested"),
            responses=(Said("got_it"),),
            obstacles=(Obstacle("exhibits", "attempts_exhausted"),),
            spend_min=6 * _B,
            spend_max=6 * _B,
            worker_runs=_SIX,
            run_ceiling_micros=BATCH_CEILING_MICROS,
            keep_refused_at=MAX_CODE_KEPT_BYTES,
        ),
    ),
)

FRAME_BATCH_ROWS: frozenset[str] = frozenset(r.id for r in ROWS)
