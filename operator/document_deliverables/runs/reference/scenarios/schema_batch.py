"""The table's words for a step that makes MANY paid work runs (batches), each under its own cost ceiling.

Written before the frame change, as the answer key for it (plan: the chronology on
the rebuilt runner, "Frame changes this needs"). schema.py and schema_agent.py
stay as they were; this module adds to them. Standard library only and nothing from
the rest of workrunner, like the other schema modules. f_rows.py holds the rows;
BATCHES.md says, by behaviour, what each row expects the frame to offer.

THE FOUR FRAME CHANGES THE ROWS NEED (names are the frame builder's to choose)

1. A per-run cost ceiling on ``Ctx.work``. The run reserves exactly that ceiling,
   never the task's whole remaining room. Where the room left is below the ceiling
   the call is a cost limit, as a model call whose price does not fit is (D9):
   never a smaller reservation.
2. A work run that comes back ``usage_limit`` or ``no_time_left`` is not settled
   against its key: what it reports it cost is counted, its reservation is
   released, and the next run of the same key and request runs again.
3. A clearance from help makes a new run only of the work call whose result sent
   the step to help; the step's earlier settled runs replay at no cost.
4. A code step may keep a file of up to MAX_CODE_KEPT_BYTES (256 MiB, today's work
   file ceiling) without the bytes crossing the pipe whole.

DECISIONS THE TABLE MAKES (the plan was silent; the lead reviews these)

D37 The reference kind ``batches``: ``plan`` (code) reads the ``batches`` count;
    ``read`` (agent, paid) makes one work run per batch, keyed "b1", "b2", ... in
    order, each with the per-run ceiling BATCH_CEILING_MICROS, and asks
    ``should_pause()`` before every batch; ``exhibits`` (code) keeps one file of
    ``exhibit_bytes`` bytes (0: none); ``deliver`` (code) files one folder.
    A batch's request is {"batch": N, "fail": <the fail input>}; it carries no
    attempt number and no help round, so a retry, a resume or a restart asks the
    same request and a settled batch replays free.
D38 The stand-in worker reads the request's batch and ``fail`` list. ``fail`` is a
    list of {"batch", "code", "times"}: that batch's first ``times`` runs come
    back ok=False with that code; later runs succeed. Runs are counted per task
    and call key in the stand-ins' file, so a fresh runner after a kill counts
    the runs the killed one made. An ok run costs BATCH_COST_MICROS; ``bad_exit``
    costs BATCH_COST_MICROS too (the run was made and paid); ``usage_limit`` and
    ``no_time_left`` cost 0. The stand-in records, per run, the call key and the
    ceiling it was given (``limits.max_cost_micros``).
D39 BATCH_CEILING_MICROS equals STANDIN_CALL_MICROS, so D24's kill bound (the
    row's spend_max plus one call per kill) still holds when a kill leaves one
    batch's reservation presumed. BATCH_COST_MICROS is below the ceiling, so a
    run reserving its ceiling and a run reserving the whole room end at
    different places in the cap row (f_batches_cap_before_batch_5).
D40 A usage_limit or no_time_left reply ends the attempt without counting it:
    the task records ``step_deferred`` and goes back to queued at the same step.
    The plug-in does not handle it (the frame does, as it does a cost limit).
    After usage_limit the task is not claimed again until DEFER_USAGE_LIMIT_S has
    passed on the clock (every account was tried already by the worker, so an
    at-once retry is pointless); after no_time_left it is claimable at once.
D41 Any other ok=False reply is an ordinary failed run: settled and paid, and
    the step returns Retry(). The retry replays that settled failure free (as
    e_lookup_max_turns does), so the second attempt fails the same way and help
    opens with ``attempts_exhausted``. The batch's worker ran once.
D42 Moment for a drain while a run is in flight: the action DrainInCall(call=N)
    acts while the step's N-th paid call of its first attempt is with the worker
    (the stand-in worker calls the harness's hook before it returns). The run
    already started finishes and settles; the step then pauses at the
    ``should_pause()`` before batch N+1. A drain at a batch boundary uses
    schema_agent's "after_turn:read:N" moment, read here as "after batch N".
D43 BatchExpect adds what Expect cannot say: worker runs per batch (generation 1,
    across attempts and claims), the ceiling every run was given and reserved,
    the size of the kept exhibit, and the ceiling a refused keep names. Fields
    left None are not asserted.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schema import EVENTS, STANDIN_CALL_MICROS, Action, Expect, KindSketch, StepSketch
from .schema_agent import TABLE_ACTIONS, TABLE_KIND_SKETCHES, TABLE_REFERENCE_KINDS

BATCH_CEILING_MICROS = STANDIN_CALL_MICROS
BATCH_COST_MICROS = 60_000
DEFER_USAGE_LIMIT_S = 1_800
TRANSIENT_WORK_CODES = ("usage_limit", "no_time_left")
MAX_CODE_KEPT_BYTES = 256 * 1024 * 1024  # equal to ports/kept.py MAX_WORK_FILE_BYTES today
EXHIBIT_BYTES = 40 * 1024 * 1024

BATCH_REFERENCE_KINDS: dict[str, str] = {
    "batches": "a plan, a step that reads in many paid work runs under one ceiling each, one kept exhibit, one filing",
}

# batches: how many work runs ``read`` makes. fail: the stand-in worker's failures (D38), a test knob.
# exhibit_bytes: the size of the one file ``exhibits`` keeps.
BATCH_INPUTS = ("batches", "fail", "exhibit_bytes")

BATCH_KIND_SKETCHES: dict[str, KindSketch] = {
    "batches": KindSketch(
        steps=(
            StepSketch("plan", "code", reads=("batches",)),
            StepSketch(
                "read", "agent", paid=True, reads=("batches", "fail"), after=("plan",), check=True, timeout_s=60
            ),
            StepSketch("exhibits", "code", reads=("exhibit_bytes",), after=("read",)),
            StepSketch("deliver", "code", after=("exhibits",), effects=("file_folder",)),
        ),
    ),
}

BATCH_EVENTS: dict[str, str] = {
    "step_deferred": (
        "a work run came back usage_limit or no_time_left: not settled, not an attempt; the task is queued "
        "at the same step (after usage_limit, not before DEFER_USAGE_LIMIT_S)"
    ),
}


@dataclass(frozen=True, kw_only=True)
class DrainInCall(Action):
    """A drain while the step's ``call``-th paid call of its first attempt is with the worker (D42)."""

    call: int
    when: str = "during:read"


BATCH_ACTIONS: tuple[type, ...] = (DrainInCall,)


@dataclass(frozen=True)
class BatchExpect(Expect):
    # Worker runs of read's batches 1..N in generation 1, in batch order (D43).
    worker_runs: tuple[int, ...] | None = None
    # The ceiling every work run of read was given, and the reservation each call row holds.
    run_ceiling_micros: int | None = None
    # The size of the one file exhibits kept.
    kept_exhibit_bytes: int | None = None
    # A keep refused at this ceiling: the refusal the step saw names this number of bytes.
    keep_refused_at: int | None = None


# What f_rows are checked against: the table's vocabulary and this module's together.
BATCH_TABLE_REFERENCE_KINDS: dict[str, str] = {**TABLE_REFERENCE_KINDS, **BATCH_REFERENCE_KINDS}
BATCH_TABLE_KIND_SKETCHES: dict[str, KindSketch] = {**TABLE_KIND_SKETCHES, **BATCH_KIND_SKETCHES}
BATCH_TABLE_ACTIONS: tuple[type, ...] = TABLE_ACTIONS + BATCH_ACTIONS
BATCH_TABLE_EVENTS: dict[str, str] = {**EVENTS, **BATCH_EVENTS}
