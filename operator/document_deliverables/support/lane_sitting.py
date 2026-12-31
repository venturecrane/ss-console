"""A lane the firm's workspace runs, named once: a ``LaneJob``, and the one driver that runs a sitting of it.

A lane whose waiting jobs sit in their own queue on the seat (not the document queue seat_job.py reads) is
one row of ``sitting_lanes.LANE_JOBS``. A row either names the lane's own driver (``driver``: the chronology,
whose clients each run a runner job and whose pages wait on an allowance) or gives the pieces the shared
driver here needs, which is the shape a lane with one runner job and one delivery has:

1. the envelope read once and kept in the job's home (``envelope_file``), so a later sitting reads no queue;
2. ``before_take``: what must hold before the seat row is taken (the firm's limits, a matter the request
   names); an ending stops the sitting with nothing taken. It sets the job's cap (``LaneSitting.cap_micros``);
3. the seat row taken (``<lane>_take``, seat_take.py), then ``lay_out`` (the inputs on the volume, once): a
   failure is sitting.py ``not_laid_out``;
4. the kind's one runner job driven (sitting.py ``drive``) through ``doorway``, with ``inputs_of`` as its
   inputs and the cap as its cost cap: the stage note at each new marker, the drain before the wall;
5. a runner job that finished is delivered (``deliver``, the lane's seat writer: dry run, then confirm);
   one that did not goes through sitting.py ``after``. A stop the kind declares (``help_<code>``) is held
   for SMD like a question, or, where the lane says ``stops_end_failed`` (a scheduled job whose next slot
   runs anyway), ends the seat row failed with its code;
6. ``done`` runs when the job ends for good (delivered or a could-not): a lane removes what it laid out.

Nothing here names a firm, a matter or a kind's words: each row is the lane's.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import drain, intake, spend, store
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import Worker
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.level import FixedLevel
from document_deliverables.support import direct_model, job_measures, sitting
from document_deliverables.support.seat_calls import SeatCall
from document_deliverables.support.seat_home import write_whole
from document_deliverables.support.worker_cli import WalledWorker

#: The paid route (the live lane sittings a firm's request reaches through seat_job ``run_job`` and
#: sitting_lanes ``run_lane``: negotiation, demand):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

#: The ending of a runner job that finished this sitting: the lane's ``deliver`` runs next.
FINISHED = "finished"
#: A stop: no direct model calls now, and the walled agent's canary has not passed on this image (``sit``).
WALL_UNPROVEN = "workrunner_canary_not_passed"
#: A lane's own driver: one sitting of one job, its ending (bin/ops-workrunner-run reads it).
Driver = Callable[..., str]


class LaneSitting(sitting.Sitting):
    """One sitting of one job of a lane the shared driver runs: one runner job, named for the lane."""

    def __init__(
        self, lane: LaneJob, job_id: str, home: Path, seat: SeatCall, env: dict[str, Any], facts: dict[str, Any]
    ) -> None:
        super().__init__(job_id, home, seat, env, facts)
        self.lane_job = lane
        self.lane = lane.lane
        self.units = [{"unit": lane.lane}]
        #: What the job may spend in all, in micros: set by ``before_take`` (else the workspace's cap).
        self.cap_micros = 0
        #: The practice system's ``model_route`` (direct_model.py ``route``) for a lane whose kind makes direct
        #: calls (``LaneJob.direct``), set before its doorway is made; agent sessions until then.
        self.route: dict[str, Any] = direct_model.route(False, [])

    def marker(self, st: store.Store, job_id: int) -> str:
        row = store.job(st.conn, job_id)
        return sitting.as_marker(str(row["cursor_step"] or "start"), self.lane_job.marker_most)


@dataclass(frozen=True)
class LaneJob:
    """One lane the firm's workspace runs: its seat ops' prefix, where its envelope is read and kept, and how
    a sitting of it runs (its own ``driver``, or the shared one's pieces)."""

    #: The prefix of the lane's seat ops (``<lane>_envelope``, ``_take``, ``_progress``, ``_release``, ``_end``)
    #: and the lane bin/ops-workrunner-run checks this python can run (lane_python.py).
    lane: str
    #: The seat op that reads a waiting job's envelope from the lane's queue.
    envelope_op: str
    #: The envelope as the job's home keeps it after its first sitting (its presence says the lane).
    envelope_file: str
    #: The lane's own driver, called as ``driver(job_id, home=, seat=, make_worker=, cap_usd=, envelope=)``;
    #: None runs the shared driver with the pieces below.
    driver: Driver | None = None
    #: The pack's kind of a job, from its envelope.
    kind_of: Callable[[dict[str, Any]], str] | None = None
    #: The longest stage note the lane's seat row keeps.
    marker_most: int = 60
    #: Checks before the take, given the sitting and the workspace's cap in micros: an ending stops the
    #: sitting with nothing taken; None goes on. Sets ``LaneSitting.cap_micros``.
    before_take: Callable[[LaneSitting, int], str | None] | None = None
    #: The inputs on the volume, once: None when laid out, else why not (sitting.py ``not_laid_out``).
    lay_out: Callable[[LaneSitting], str | None] | None = None
    #: The runner job's inputs.
    inputs_of: Callable[[LaneSitting], dict[str, Any]] | None = None
    #: The runner job's doorway (its ``no_space`` flag ends the sitting).
    doorway: Callable[[LaneSitting], Any] | None = None
    #: The finished job delivered through the lane's seat writer: the ending.
    deliver: Callable[[LaneSitting], str] | None = None
    #: What leaves the workspace when the job ends for good.
    done: Callable[[LaneSitting], None] | None = None
    #: A stop the kind declares ends the seat row failed (True), or is held for SMD (False).
    stops_end_failed: bool = False
    #: The kind's paid runs are direct model calls where the workspace can make them (the runner's model port
    #: on the client's key, direct_model.py ``for_workspace``); the doorway answers ``model_route`` from
    #: ``LaneSitting.route``. False: agent sessions only.
    direct: bool = False

    def kept(self, home: Path) -> bool:
        """Whether this job's home is this lane's: its envelope was kept on a first sitting."""
        return (home / self.envelope_file).is_file()

    def run(
        self,
        job_id: str,
        *,
        home: Path,
        seat: SeatCall,
        make_worker: Callable[[], Worker],
        cap_usd: float,
        envelope: dict[str, Any] | None = None,
    ) -> str:
        """One sitting of one job of this lane: its own driver, or the shared one."""
        if self.driver is not None:
            return self.driver(
                job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=envelope
            )
        return run_lane_job(
            self, job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=envelope
        )


def run_lane_job(
    lane: LaneJob,
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
    pause_at: float | None = None,
) -> str:
    """One sitting of one job of a lane the shared driver runs. Returns the ending code."""
    pieces = (lane.kind_of, lane.lay_out, lane.inputs_of, lane.doorway, lane.deliver)
    if any(p is None for p in pieces):
        return f"lane_not_built:{lane.lane}"
    home.mkdir(parents=True, exist_ok=True)
    if envelope is not None and not lane.kept(home):
        write_whole(home / lane.envelope_file, json.dumps(envelope))
    env = json.loads((home / lane.envelope_file).read_text())
    s = LaneSitting(lane, job_id, home, seat, env, {})
    kind = lane.kind_of(env)  # type: ignore[misc]
    decl = s.registry.get(kind)
    if decl is None:
        return f"kind_not_built:{kind}"
    cap = int(cap_usd * 1_000_000)
    s.cap_micros = min(cap, int(decl.decl.cap_micros or cap))
    if lane.before_take is not None:
        stop = lane.before_take(s, s.cap_micros)
        if stop:
            return stop
    taken = seat(f"{lane.lane}_take", {"job": job_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    why = lane.lay_out(s)  # type: ignore[misc]
    if why and lane.stops_end_failed and not s.worked():
        return slot_not_laid_out(s, why)
    if why:
        return sitting.not_laid_out(s, why)
    end = sit(s, kind, make_worker(), pause_at)
    end = lane.deliver(s) if end == FINISHED else after(s, end)  # type: ignore[misc]
    if end.startswith(("delivered", "could_not_")) and not end.startswith(sitting.END_NOT_WRITTEN):
        if lane.done is not None:
            lane.done(s)
    else:
        s.note(s.last_marker or "start")  # held, waiting or continued: the seat row carries the cost so far
    return end


def slot_not_laid_out(s: LaneSitting, why: str) -> str:
    """A scheduled lane's slot (``stops_end_failed``) whose inputs could not be laid out, with nothing done:
    its seat row is ended failed with the code, never given back to wait, because a slot left waiting is
    ended only when the next one comes, and SMD is paged for it (workspace_broker/negotiation_verbs.py ``_give_way``). A
    read that only timed out ends ``next_slot:<code>``: the claim ends done and the next slot reads the same
    documents again. Any other cause
    ends ``could_not_<code>``, held for SMD as before, the lane free for its next slot. Either way a quiet
    ending is given only when the seat took the end write: one it did not take ends
    ``could_not_end:<code>``, held and mailed, because the row it left running refuses every later slot, or
    ``seat_unreachable:<code>`` when that write could not reach the seat: attempt 2 runs the same slot again
    (bin/ops-finisher-claim RERUN), its take finding the row its own."""
    code = why.removeprefix("continue:")
    end = sitting.after(s, f"could_not_{code}")
    if end.startswith((sitting.END_NOT_WRITTEN, sitting.UNREACHABLE)):
        return end  # the row is still running: a quiet next_slot would leave the lane stopped with no one told
    return f"{sitting.NEXT_SLOT}{code}" if why.startswith("continue:") else end


def sit(s: LaneSitting, kind: str, worker: Worker, pause_at: float | None) -> str:
    """The kind's runner job to its ending this sitting: ``finished``, or the ending sitting.py reads."""
    lane = s.lane_job
    name = str(s.units[0]["unit"])
    state = s.state_dir(name)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    if lane.direct:
        port, s.route = direct_model.for_workspace(state, [])
        if port is not None:
            ports.model = port
        elif isinstance(worker, WalledWorker) and not worker.proven():
            # No direct calls here now, so its paid runs would be walled agents: never on a wall no canary passed
            # (a Routine's program is started without the check a claimed job gets, bin/ops-workrunner-run).
            return f"help_{WALL_UNPROVEN}"
    ports.doorway = s.doorway = lane.doorway(s)  # type: ignore[misc]
    ports.worker = worker
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    drain.clear(st)  # a sitting that paused for its wall left the flag; this one runs
    spend.set_proceed(st, job_measures.lifted(s.env))  # the seat's limits.mode: proceed, as the queue file carries it
    inputs = {**lane.inputs_of(s), "cap_left_micros": s.cap_micros}  # type: ignore[misc]
    job_id = intake.submit(
        st, s.registry, kind=kind, inputs=inputs, routine_id=f"seat:{kind}", reply_to=None,
        now=SystemClock().now(), submit_key=s.submit_key(name), cost_cap_micros=s.cap_micros,
    )  # fmt: skip
    runner = Runner(Runtime(st, s.registry, ports, state), slots=1)
    runner.start()
    try:
        sitting.drive(s, runner, st, job_id, sitting.pause_time(pause_at))
    finally:
        runner.close()
    job_measures.report(s.seat, lane.lane, s.job_id, limits={"cap_cents": s.cap_micros // 10_000})
    try:
        if getattr(s.doorway, "no_space", False):
            return "no_space"  # held: SMD frees the volume; the next sitting goes on from the same place
        return sitting.ending(s, st, job_id)  # ``finished`` (seat_job ``ending``) when the runner job is done
    finally:
        st.conn.close()


def after(s: LaneSitting, end: str) -> str:
    """A runner job that did not finish: a stop the kind declares is held for SMD like a question (the take
    kept, one email), or ends the seat row failed where the lane says so; everything else as every lane
    (sitting.py ``after``)."""
    if end.startswith("help_") and end != "help_usage_limit":
        code = end.removeprefix("help_")
        return sitting.after(s, f"could_not_{code}") if s.lane_job.stops_end_failed else f"needs_smd:{code}"
    return sitting.after(s, end)


__all__ = [
    "FINISHED",
    "WALL_UNPROVEN",
    "Driver",
    "LaneJob",
    "LaneSitting",
    "after",
    "run_lane_job",
    "sit",
    "slot_not_laid_out",
]
