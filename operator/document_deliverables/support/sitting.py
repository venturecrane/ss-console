"""One sitting of a task the firm's workspace took from a kind's queue on the seat, whatever the kind of work.

A kind's own driver (seat_chron_task.py) reads its envelope and its limits, takes the
task (seat_take.py) and lays out its inputs; this module is what every kind of work shares after that:

- the task's runner state under its home (``state/<unit>``, one per runner task: a joint chronology's
  clients each have one), submitted once under the seat task and the unit;
- the drive: the runner ticked to the task's ending, the seat's progress note written at each new marker
  with the task's recorded cost so far (``--cents``), a drain asked ``PAUSE_BEFORE_S`` before the claim's
  wall (the running step stops at its next boundary and the sitting ends ``continue:<marker>``), and a
  run with no time left or every account at its usage limit ending the sitting at once (sitting_end.py);
- the ending the pickup reads (bin/ops-coordinator-run): ``continue:``, ``waiting_usage:``,
  ``cost_limit:<setting>`` (held, mailed to team@, never a question to the firm), or seat_task's own;
- what a task that did not finish tells the seat: nothing for a pause or a usage wait; a question the kind
  asks is never sent to the firm (its answer cannot be read by code yet) but held for SMD,
  ``needs_smd:<code>``, the take kept with its last note; a true could-not ends the seat row failed with
  its code and the cost (``<kind>_end``);
- inputs that could not be laid out: the take given back to wait only when no work was done and nothing
  approved, else kept (held ``no_space``, or ``continue`` at the next tick).

Each kind names its seat ops by its prefix (``<kind>_progress``, ``_release``, ``_end``: seat_chron.py) and its progress
marker (``marker``).
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import drain, spend, store, work
from document_deliverables.runs.ports.worker import NOTIONAL
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.coordinator import seat_task
from document_deliverables.support import sitting_end
from document_deliverables.support.sitting_end import NEXT_SLOT as NEXT_SLOT
from document_deliverables.support.sitting_end import read_ending as read_ending
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_errors import unreachable
from document_deliverables.seat.calls.seat_take import paused_s

#: The drain is asked this long before the claim's wall (seat_task WALL_S, counted from this process's start).
PAUSE_BEFORE_S = 2400
COST_SETTING = {"cap": "per_job_cap", "allowance": "monthly_budget"}
MARKER_CHARS = re.compile(r"[^a-z0-9_]+")


def as_marker(text: str, most: int = 60) -> str:
    """A marker both the seat's stage note (a letter, then a-z 0-9 _, ``most`` at most) and the pickup's
    ``continue:`` line accept."""
    out = MARKER_CHARS.sub("_", text.lower()).strip("_")
    return (out if out[:1].isalpha() else f"m_{out}")[:most]


def end_code(end: str) -> str:
    """The reason code the seat records a could-not under (workspace_take: a letter, then a-z0-9_, 48 at most)."""
    code = re.sub(r"[^a-z0-9_]+", "_", end.removeprefix("could_not_").lower()).strip("_")
    return (code if code[:1].isalpha() else f"code_{code}")[:48] or "could_not"


def pause_time(pause_at: float | None) -> float:
    """When the drain is asked: the caller's time, else PAUSE_BEFORE_S before the claim's wall, less a pause waited out."""
    return pause_at if pause_at is not None else seat_task.STARTED + seat_task.WALL_S - PAUSE_BEFORE_S + paused_s()


def spent_in(db: Path) -> int:
    """The metered spend, in micros, of every runner task one runner state holds."""
    st = store.Store(db)
    try:
        return sum(spend.spend_of(st.conn, int(r[0])) for r in st.conn.execute("SELECT id FROM jobs"))
    finally:
        st.conn.close()


class Sitting:
    """One sitting of one task a kind's queue held: what the seat said at its start, and its runner states."""

    #: The prefix of the kind's seat ops (``<kind>_progress`` ...).
    work_kind = ""

    def __init__(self, task_id: str, home: Path, seat: SeatCall, env: dict[str, Any], facts: dict[str, Any]) -> None:
        self.task_id, self.home, self.seat, self.env, self.facts = task_id, home, seat, env, facts
        #: The runner tasks of this seat task, each ``{"unit": name}`` (a kind of work with one runner task has one).
        self.units: list[dict[str, Any]] = [{"unit": "job"}]
        self.registry = Registry([seat_task.PACK_KINDS])
        self.last_marker = ""
        self.first_marker = ""
        #: The current runner task's doorway (its ``no_space`` flag ends the sitting).
        self.doorway: Any = None
        #: The pages the task's delivery record counts, once it is built (what a limits crossing carries).
        self.pages_read: int | None = None

    def state_dir(self, unit: str) -> Path:
        path = self.home / "state" / unit
        path.mkdir(parents=True, exist_ok=True)
        return path

    def submit_key(self, unit: str) -> str:
        return f"{self.task_id}:{unit}"

    def store_of(self, unit: str) -> store.Store:
        return store.Store(self.state_dir(unit) / "state.db")

    def cents(self) -> int:
        """The task's recorded cost so far, in cents, every runner task together: metered spend only, so 0 for
        runs on SMD's subscription (what those would have cost stays on the runner's own record)."""
        return math.ceil(sum(self.spent(str(u["unit"])) for u in self.units) / 10_000)

    def spent(self, unit: str) -> int:
        return spent_in(self.state_dir(unit) / "state.db")

    def ran_metered(self) -> bool:
        """Whether any runner task settled a work run on a metered key: one that kept no notional
        figure (``document_deliverables.runs.ports.worker.NOTIONAL``), the mark of a run on the subscription."""
        for u in self.units:
            st = self.store_of(str(u["unit"]))
            try:
                for (reply,) in st.conn.execute("SELECT reply_json FROM calls WHERE settled IS NOT NULL"):
                    usage = (json.loads(reply or "{}") or {}).get("usage") or {}
                    if usage.get(work.WORK_RUN) and NOTIONAL not in usage:
                        return True
            finally:
                st.conn.close()
        return False

    def worked(self) -> bool:
        """Whether any runner task has a settled paid call: work done, metered or on the subscription."""
        for u in self.units:
            st = self.store_of(str(u["unit"]))
            try:
                if st.conn.execute("SELECT 1 FROM calls WHERE settled IS NOT NULL LIMIT 1").fetchone():
                    return True
            finally:
                st.conn.close()
        return False

    def marker(self, st: store.Store, task_id: int) -> str:
        """The task's progress as the seat's stage note and the ``continue:`` line keep it."""
        raise NotImplementedError

    def stopped(self, st: store.Store, task_id: int) -> bool:
        """Whether the sitting stops before its next tick: by default only a full volume (a read that could
        not be laid out). The caller closes the runner, which stops a step already started."""
        return self.doorway is not None and bool(getattr(self.doorway, "no_space", False))

    def note(self, marker: str) -> None:
        """The seat's stage note with the task's cost so far: never blocks (an answer refused is logged)."""
        self.seat(f"{self.work_kind}_progress", {"task": self.task_id, "marker": marker, "cents": self.cents()})

    def waiting(self, waited_s: float) -> None:
        """A batch round being waited on, declared as the task's progress (direct_model ``on_wait``): the last
        marker and the minutes waited, so each note is new to the seat and the watchers that read progress see
        a task waiting, never a silent one. The marker the sitting ends on is untouched."""
        base = (self.last_marker or "start")[:44]
        self.note(as_marker(f"{base}_batch_wait_{int(waited_s // 60)}m"))


def results_of(s: Sitting, unit: str) -> dict[str, Any]:
    """The settled step results of one runner task of the sitting, by step (the newest generation's)."""
    st = s.store_of(unit)
    try:
        rows = st.conn.execute(
            "SELECT r.step, r.result_json FROM step_results r JOIN jobs j ON j.id = r.job_id "
            "WHERE j.submit_key = ? ORDER BY r.generation",
            (s.submit_key(unit),),
        ).fetchall()
    finally:
        st.conn.close()
    return {str(step): json.loads(value) for step, value in rows}


def drive(s: Sitting, runner: Runner, st: store.Store, task_id: int, pause_at: float) -> None:
    """The runner to the task's ending, a pause asked at ``pause_at`` (once every step has stopped), or a
    usage limit's wait; the seat's progress note written at each new marker."""
    draining = False
    s.first_marker = s.marker(st, task_id)
    while True:
        if s.stopped(st, task_id):
            return
        runner.tick()
        marker = s.marker(st, task_id)
        if marker != s.last_marker:
            s.last_marker = marker  # the seat's stage note, the continue line's text
            s.note(marker)
        row = store.task(st.conn, task_id)
        if str(row["state"]) not in ("queued", "running"):
            return
        if not draining and time.monotonic() >= pause_at:
            drain.request(st, now=SystemClock().now())
            draining = True
        if draining and not runner.sessions and not runner.to_advance:
            return
        if work.deferral(st.conn, task_id) is not None:
            return  # a run with no time left, or every account at its limit: this sitting gains nothing
        if runner.sessions:
            runner.wait_io(1.0)
        elif runner.idle():
            time.sleep(0.2)


def ending(s: Sitting, st: store.Store, task_id: int) -> str:
    row = store.task(st.conn, task_id)
    deferred = sitting_end.deferred_ending(st.conn, task_id, s.last_marker or "start", s.first_marker)
    if deferred is not None:
        return deferred  # no time left: continue; every account at its limit with nothing moved: waiting_usage
    if str(row["state"]) == "queued":
        return f"continue:{s.last_marker or 'start'}"  # paused before the wall
    cost = st.conn.execute(
        "SELECT limit_hit FROM waits WHERE job_id = ? AND state = 'open' AND wait_kind = 'cost_consent'", (task_id,)
    ).fetchone()
    if cost is not None:
        return f"cost_limit:{COST_SETTING.get(str(cost[0]), 'per_job_cap')}"
    return sitting_end.ending(st.conn, task_id)


#: The ending of a could-not whose seat write did not land (``after``): held for SMD, never a quiet ending.
END_NOT_WRITTEN = "could_not_end:"
#: The ending of a sitting whose give-back write (the release, or the could-not's end) could not reach the seat,
#: through the restart the call waited out (seat_errors ``Restart``): the row is still the workspace's.
#: bin/ops-coordinator-take ends it ``retry`` (the next tick runs attempt 2, whose take finds the row already its
#: own) when nothing was filed and an attempt is left, else held: the ONE place that is decided is its RERUN.
UNREACHABLE = "seat_unreachable:"


def not_written(prefix: str, write: dict[str, Any], code: str) -> str:
    """The ending of a give-back write the seat did not take: ``seat_unreachable:<code>`` when it could not
    reach the seat (seat_errors ``unreachable``), else ``prefix`` and the code, held and mailed as before."""
    return f"{UNREACHABLE if unreachable(write.get('error')) else prefix}{code}"


def not_laid_out(s: Sitting, why: str) -> str:
    """The inputs could not be laid out (a pull or a full volume). Given back to wait on the seat only when
    no work was done and nothing approved (a take that was never runnable); otherwise the take is kept, so
    an approval and work done are never lost: held ``no_space``, or continued at the next tick. Work done,
    not cents: a run on SMD's subscription costs nothing metered and is work all the same."""
    if not s.worked() and not int(s.facts.get("approved_pages") or 0):
        released = s.seat(f"{s.work_kind}_release", {"task": s.task_id})
        if why.startswith("continue:") and not released.get("ok"):
            # A quiet ending only when the seat took the release (the rule in sitting_end.py, above ``read_ending``).
            return not_written("could_not_release:", released, why.removeprefix("continue:"))
        return why
    if why == "no_space" or why.startswith("continue:"):  # a timed-out read is already a continue (read_ending)
        return why
    return f"continue:{as_marker(why)}"


def after(s: Sitting, end: str) -> str:
    """A runner task that did not finish this sitting: the ending the pickup reads, and what the seat is told."""
    if end.startswith(("continue:", "waiting_usage:")):
        return end
    if end == "help_usage_limit":
        # The frame's own stop after usage limits in a row: held for SMD like the other waits, one email.
        return "needs_smd:usage_limit"
    if end.startswith("needs_firm:"):
        # Never asked of the firm: held for SMD, one email, the same ending every sitting until the cause is
        # gone. The seat keeps its last progress note; the code is in this ending only.
        return f"needs_smd:{end.split(':', 1)[1]}"
    if end.startswith("could_not_"):
        # A true could-not (a stop the kind declares, nothing to work from): the seat row ends failed. When the
        # seat did not take that write the row is still the workspace's, running, and nothing will end it: the
        # ending says so (held and mailed, ``could_not_end:<code>``), so no caller turns it into a quiet one.
        ended = s.seat(f"{s.work_kind}_end", {"task": s.task_id, "code": end_code(end), "cents": s.cents()})
        if not ended.get("ok"):
            return not_written(END_NOT_WRITTEN, ended, end_code(end))
    return end
