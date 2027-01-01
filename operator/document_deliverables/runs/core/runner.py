"""The runner loop: one tick at a time, in the order the scenario table fixes (D2, D3).

Each tick: apply signals in arrival order, expire due waits and help, send the
outbox in staging order, then service the running steps and claim into free
slots. The loop never runs step code; each attempt is a child process (see
executor.py). A handful of slots (default 2) means a quick request is answered
while another task's long step is still running.

A store that stays busy or a full disk at any commit rolls that transaction
back and ends the tick; nothing is half-written, and the next tick does the
same work again. Every handler ends the attempt (``attempts.outcome``) in the
transaction that decides it, so a dispatch retried after such a fault never
decides twice.
"""

from __future__ import annotations

import errno
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import IO, Any

from document_deliverables.runs.core import (
    crashpoint,
    drain,
    effects,
    help,
    kept,
    reruns,
    signals,
    spend,
    steps,
    store,
    versions,
    waits,
    work,
)
from document_deliverables.runs.core.executor import Child, ChildGone, note_call, serve, wait_readable
from document_deliverables.runs.core.registry import private_module_name
from document_deliverables.runs.core.runtime import Claim, Next, RunnerDefect, Runtime, StepRun
from document_deliverables.runs.ports.errors import LeaseLost

DEFAULT_SLOTS = 2


@dataclass(frozen=True)
class Claimed:
    """A claim committed but not yet checked against the kind's declaration (see _claim_one)."""

    task_id: int
    epoch: int
    generation: int
    kind: str


@dataclass
class Session:
    run: StepRun
    child: Child
    pending: dict[str, Any] | None = None
    outcome: dict[str, Any] | None = None


@dataclass
class Runner:
    rt: Runtime
    slots: int = DEFAULT_SLOTS
    sessions: list[Session] = field(default_factory=list)
    to_advance: list[Claim | Claimed] = field(default_factory=list)
    store_faults: int = 0
    _lock: store.RunnerLock | None = None
    _log: IO[bytes] | None = None

    # -- life ------------------------------------------------------------------------------------

    def start(self) -> list[int]:
        """Take the process lock, then return every task left running to queued. Returns those tasks."""
        self._lock = store.RunnerLock(self.rt.state_dir / "runner.lock")
        self._lock.acquire()
        self._log = (self.rt.state_dir / "steps.log").open("ab")
        recovered = store.recover(self.rt.store, self.rt.now())
        # A drain belongs to the process that was asked to stop for a release. A runner
        # that is started afterwards is the new release, and must not inherit it.
        drain.clear(self.rt.store)
        return recovered

    def close(self) -> None:
        """Kill every step child and let go of the lock. Running tasks stay running until the next start."""
        for session in self.sessions:
            session.child.kill()
        self.sessions.clear()
        self.to_advance.clear()
        if self._log is not None:
            self._log.close()
            self._log = None
        if self._lock is not None:
            self._lock.release()
            self._lock = None

    def run_forever(self, *, idle_s: float = 0.2, should_stop: Callable[[], bool] | None = None) -> None:
        """Tick until asked to stop, or until a drain has paused every step."""
        while not (should_stop and should_stop()):
            self.tick()
            if drain.is_draining(self.rt.store) and not self.sessions and not self.to_advance:
                return
            if self.sessions:
                self.wait_io(idle_s)
            elif self.idle():
                time.sleep(idle_s)

    def wait_io(self, timeout: float) -> None:
        wait_readable([s.child for s in self.sessions if s.outcome is None and s.pending is None], timeout)

    # -- the tick --------------------------------------------------------------------------------

    def tick(self) -> None:
        try:
            self._phase(signals.apply_pending)
            self._phase(waits.expire_due)
            self._phase(help.expire_due)
            self._phase(effects.send_outbox)
            for session in list(self.sessions):
                with self._guard(session.run.task_id):
                    self._service(session)
            self._advance_pending()
            self._claim_free_slots()
            self._advance_pending()
        except store.StoreFault:
            self.store_faults += 1

    # -- the runner's own defects ------------------------------------------------------------------
    #
    # An SQLite error that is not a store fault (an IntegrityError, say) or a RunnerDefect
    # means the runner is wrong about one task. It must not escape tick(): the process would
    # die, restart, meet the same task and die again, and every other task would stop with it.
    # So the task is set aside for the life of this process: not claimed, not sent for, its
    # step child killed, one line in defects.log. The transaction that raised rolled back,
    # so nothing half-written stays. The next start returns it to queued and tries again.
    # It is not help with kind_defect: the kind did nothing wrong. A person is told with the
    # runner's own stop code, runner_defect, in a fresh transaction after the failed one rolled
    # back; once that help is open the task is in a person's hands, so it leaves set_aside and is
    # claimed again only when the help is cleared (or the helper steps in).

    #
    # An OSError while serving one task (a full disk laying out a run's inputs, a file that cannot be
    # opened) is the same kind of failure: the machine, not the kind, failed on that task. It sets the
    # task aside with help (runner_defect, tried "io_failed:<errno name>") and the other tasks go on.

    @contextmanager
    def _guard(self, task_id: int) -> Iterator[None]:
        try:
            yield
        except (sqlite3.Error, RunnerDefect, OSError) as exc:
            self._set_aside(exc.task_id if isinstance(exc, RunnerDefect) and exc.task_id else task_id, exc)

    def _phase(self, phase: Callable[[Runtime], None]) -> None:
        """A whole-runner phase. A defect it can name a task for sets that task aside and runs the phase again."""
        for _ in range(len(self.rt.set_aside) + 64):
            try:
                phase(self.rt)
                return
            except RunnerDefect as exc:
                if exc.task_id is None or exc.task_id in self.rt.set_aside:
                    self._log_defect(None, exc)
                    return
                self._set_aside(exc.task_id, exc)
            except (sqlite3.Error, OSError) as exc:
                self._log_defect(None, exc)  # no task to blame: skip the phase this tick, never crash
                return

    def _set_aside(self, task_id: int, exc: BaseException) -> None:
        self.rt.set_aside.add(task_id)
        for session in [s for s in self.sessions if s.run.task_id == task_id]:
            self._drop(session)
        self.to_advance = [c for c in self.to_advance if c.task_id != task_id]
        self._log_defect(task_id, exc)
        try:
            asked = help.open_for_runner_defect(self.rt, task_id, defect_detail(exc))
        except (sqlite3.Error, store.StoreFault) as again:
            self._log_defect(task_id, again)  # help could not be opened either: the task stays aside
            return
        if asked:
            self.rt.set_aside.discard(task_id)

    def _log_defect(self, task_id: int | None, exc: BaseException) -> None:
        try:
            with (self.rt.state_dir / "defects.log").open("a", encoding="utf-8") as fh:
                fh.write(f"{self.rt.now():.0f} task {task_id}: {type(exc).__name__}: {exc}\n")
        except OSError:
            pass  # the disk that failed the task may be the one this line goes to: help is opened anyway

    def idle(self) -> bool:
        """Nothing to do until the world moves: no step running, nothing to apply, send, expire or claim."""
        if self.sessions or self.to_advance or signals.pending_count(self.rt):
            return False
        conn = self.rt.store.conn
        if effects.sendable_ids(conn, skip=self.rt.set_aside):
            return False
        now = self.rt.now()
        due = conn.execute(
            "SELECT (SELECT COUNT(*) FROM waits WHERE state = 'open' AND deadline <= ?) + "
            "(SELECT COUNT(*) FROM help_requests WHERE state = 'open' AND (deadline <= ? OR step_in_deadline <= ?))",
            (now, now, now),
        ).fetchone()[0]
        return not due and self._claimable() is None

    # -- claiming --------------------------------------------------------------------------------

    def _claimable(self) -> int | None:
        # While draining nothing new starts: a paused task would otherwise be claimed again at once.
        if drain.is_draining(self.rt.store):
            return None
        rows = self.rt.store.conn.execute(
            "SELECT id FROM jobs WHERE state = 'queued' AND (run_after IS NULL OR run_after <= ?) ORDER BY id",
            (self.rt.now(),),
        )
        conn = self.rt.store.conn
        for row in rows:
            task_id = int(row[0])
            # A requeued task with something still to send is not claimed in the same tick:
            # the outbox goes first (D2), or the task would be claimed and requeued in a loop.
            if task_id in self.rt.set_aside or task_id in self.rt.out_of_time or effects.sendable_ids(conn, task_id):
                continue
            return task_id
        return None

    def _claim_free_slots(self) -> None:
        while len(self.sessions) + len(self.to_advance) < self.slots:
            if not self._claim_one():
                return

    def _claim_one(self) -> bool:
        """Commit the claim and nothing else. The kind and version checks run in _advance, so a store
        fault after this commit leaves the claim in to_advance for the next tick, never stranded."""
        task_id = self._claimable()
        if task_id is None:
            return False
        now = self.rt.now()
        with self._guard(task_id), self.rt.store.tx() as conn:
            epoch = store.transition(conn, task_id, "running", "claimed", now=now, bump_epoch=True)
            row = store.task(conn, task_id)
            self.to_advance.append(Claimed(task_id, epoch, int(row["generation"]), str(row["kind"])))
        crashpoint.hit("after_claim", task_id)
        return True

    def _resolve(self, claimed: Claimed) -> Claim | None:
        """The kind and version checks at claim. None when the task left running (help, or not ours)."""
        row = store.task(self.rt.store.conn, claimed.task_id)
        if row["state"] != "running" or int(row["lease_epoch"]) != claimed.epoch:
            return None
        kind = self.rt.registry.get(claimed.kind)
        if kind is None:
            versions.on_kind_missing(self.rt, claimed.task_id, claimed.epoch)
            return None
        claim = Claim(claimed.task_id, claimed.epoch, claimed.generation, kind.decl, kind.dir)
        return claim if versions.check_at_claim(self.rt, claim) else None

    # -- moving a claim from step to step --------------------------------------------------------

    def _still_mine(self, claim: Claim) -> bool:
        row = store.task(self.rt.store.conn, claim.task_id)
        return row["state"] == "running" and int(row["lease_epoch"]) == claim.epoch

    def _advance_pending(self) -> None:
        """Each claim waiting to move, in order. A store fault leaves the claim at the head for next tick."""
        while self.to_advance:
            item = self.to_advance[0]
            with self._guard(item.task_id):
                if isinstance(item, Claimed):
                    resolved = self._resolve(item)
                    if resolved is not None:
                        self.to_advance[0] = resolved  # checked once: a later fault does not check again
                        self._advance(resolved)
                else:
                    self._advance(item)
            # Done with this claim (a task has one entry at most; one set aside is already gone).
            if self.to_advance and self.to_advance[0].task_id == item.task_id:
                self.to_advance.pop(0)

    def _advance(self, claim: Claim) -> None:
        """Start the claim's next step, or finish it. Leaves the claim queued here if the store faults."""
        if not self._still_mine(claim):
            return
        reruns.apply_at_boundary(self.rt, claim)
        step_id = steps.next_step(self.rt, claim)
        if step_id is None:
            effects.finish(self.rt, claim)
            return
        run = steps.begin_attempt(self.rt, claim, step_id)
        start = {
            "plugin": str(claim.kind_dir / claim.decl.plugin),
            "module": private_module_name(claim.kind_dir, claim.decl.kind, claim.decl.version),
            "step": step_id,
            "check": run.step.check,
        }
        child = Child.spawn(
            start=start, timeout_s=run.step.timeout_s, monotonic_now=self.rt.ports.clock.monotonic(), log=self._log
        )
        self.sessions.append(Session(run, child))

    # -- servicing a running step ----------------------------------------------------------------

    def _service(self, session: Session) -> None:
        if session.outcome is None and session.pending is None:
            self._read(session)
        if session.pending is not None:
            try:
                reply = serve(self.rt, session.run, session.pending)
            except LeaseLost:
                self._drop(session)
                return
            session.pending = None
            try:
                session.child.send(reply)
            except ChildGone as exc:
                session.outcome = {"type": "error", "detail": str(exc)}
        if session.outcome is not None:
            self._conclude(session)

    def _read(self, session: Session) -> None:
        """Read what the child wrote BEFORE judging its deadline: an outcome written in time counts."""
        try:
            messages = session.child.read_messages()
        except ChildGone as exc:
            session.outcome = {"type": "error", "detail": str(exc)}
            return
        for message in messages:
            if message.get("op") == "outcome":
                session.outcome = dict(message["outcome"])
            else:
                session.pending = message
                note_call(self.rt, session.run, message)
        if session.outcome is None and session.pending is None:
            if session.child.timed_out(self.rt.ports.clock.monotonic()):
                session.child.kill()
                session.outcome = {"type": "timeout"}

    def _conclude(self, session: Session) -> None:
        session.child.kill()
        kept.drop_scratch(self.rt.state_dir, session.run.task_id)  # the attempt's own folder goes with it
        try:
            nxt = self._dispatch(session.run, session.outcome or {})
        except LeaseLost:
            nxt = "release"
        self.sessions.remove(session)
        if nxt == "continue":
            self.to_advance.append(session.run.claim)

    def _drop(self, session: Session) -> None:
        session.child.kill()
        self.sessions.remove(session)

    def _attempt_ended(self, run: StepRun) -> bool:
        row = self.rt.store.conn.execute("SELECT outcome FROM attempts WHERE id = ?", (run.attempt_id,)).fetchone()
        return row is not None and row[0] is not None

    def _dispatch(self, run: StepRun, outcome: dict[str, Any]) -> Next:
        """One named function per outcome; each lives in the module that owns it.

        What the runner SERVED the step decides first: a stop, a cost limit or a
        pause it sent cannot be undone by a plug-in that caught the raise and
        reported Done, so whatever the child says after one of those is discarded.
        """
        rt = self.rt
        if self._attempt_ended(run):
            # Decided before a store fault cut the rest short: finish the sending, then go on.
            effects.send_outbox(rt, run.task_id)
            return "continue"
        if run.stop_served:
            return signals.on_stopped(rt, run)
        if run.limit_hit is not None:
            return spend.on_limit(rt, run)
        if run.deferred is not None:
            return work.on_deferred(rt, run)
        if run.paused:
            return drain.on_paused(rt, run)
        kind = outcome.get("type")
        if kind == "done":
            return steps.on_done(rt, run, outcome.get("result"), outcome.get("verdict"))
        if kind == "ask":
            return waits.ask(rt, run, str(outcome["code"]))
        if kind == "need_help":
            return help.on_need_help(rt, run, str(outcome["stop_code"]), str(outcome.get("tried", "")),
                                     stopped_on=str(outcome.get("stopped_on", "")))  # fmt: skip
        if kind == "raised":
            return self._raised(run, str(outcome.get("what")))
        why = {"retry": "retry", "timeout": "timeout"}.get(str(kind), "error")
        return steps.on_attempt_failed(rt, run, why)

    def _raised(self, run: StepRun, what: str) -> Next:
        """A raise the child reports that the runner never served is the runner's defect, not an ending."""
        if what == "lease_lost":
            return "release"
        raise RunnerDefect(f"task {run.task_id}: the step reported {what!r}, which was never served", run.task_id)


def defect_detail(exc: BaseException) -> str:
    """What help's ``tried`` says of the runner's own failure: the type, or for an OS error
    ``io_failed:<errno name>`` (ENOSPC, EACCES...), never its message, which may hold a path."""
    cause = exc.__cause__ if isinstance(exc, RunnerDefect) else exc  # a send's fault, raised as a defect
    if isinstance(cause, OSError):
        return f"io_failed:{errno.errorcode.get(cause.errno or 0, 'unknown')}"
    return type(exc).__name__


def open_runner(rt: Runtime, *, slots: int = DEFAULT_SLOTS) -> Runner:
    runner = Runner(rt, slots=slots)
    runner.start()
    return runner
