"""The on-Machine task runner daemon (routine 11, ss#2614): `python -m tasks.daemon`.

Runs as root under the entrypoint's respawn loop, forked before the exec-drop.
It starts every kind of work in ``lanes.WORK_KINDS`` on its own thread and then only waits
on the main thread (``supervise``), where the stop signal lands. ``Daemon`` is
what every kind of work shares: it watches the kind's queue the broker writes
(``<queue>/<task_id>.json``), runs one task at a time as the dedicated `tasks`
uid under the kind's memory cap, and reports every transition back through
the broker (each kind's ``*_task_record`` verb, root only), which writes the
ledger row and the audit row under its own uid. It is the one task host: its
``run_job`` and ``tick`` run every kind's tasks. What a task IS (its gate, its
input file, its child's env and argv, its verdict, its wake) is the kind's:
``_before_start``, ``_write_job``, ``_child_env``, ``_report`` and
``_compose_wake`` are hooks each kind of work defines, and ``CLAIMS`` / ``BACKS_OFF``
declare its loop. This module imports no kind of work.

What every kind holds itself to:

* One task at a time per kind of work, oldest first (task ids are ULIDs; the file name sorts).
* An envelope with no ledger row is quarantined, never run.
* A seat at HARD_STOP runs nothing: the task is recorded `held` once, stays
  queued, and is re-checked every poll without a new record.
* A crash mid-task resumes at the same task: the driver's state file skips the
  stages that finished; the daemon re-runs `tasks run` on restart.
* The child gets an allow-listed env: the Anthropic key (the seat's workspace,
  ADR 0062), the Smokeball credentials, the firm config path, and the task
  marker TASKS_DAEMON_TASK_ID (the Smokeball connector's audit-record
  exemption keys on it). Nothing else.
* Workdirs are wiped 72 h after a terminal state, and after a longer window
  when a task stopped and waited (`retention.py`) -- never before either.
* Liveness is a tick file and a heartbeat json (`memory_cap` says whether the
  cgroup controller was present; boot smoke reads it). No Sentry here or in
  the child: exception locals carry the envelope.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, ClassVar

from .child import CHILD_UID_NAME, RUNNER_BIN
from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError
from document_deliverables.matter_file.papers.store import ENV as PAGE_STORE_ENV
from .seat_probes import CGROUP_ROOT, memory_cap_mode, sticky_level

from . import child as child_mod, work_kinds, work_kind_proof, proof_run, quiesce, requeue, rewake, smd_stop, wake_grace
from . import task_measures, release_drain, resume as resume_mod, retention, run_record, sweeps, verdict as verdict_mod
from .back_off import BackOff
from .proof import watch as proof_watch
from . import task_lock, task_state, seat_layout
from document_deliverables.seat.wire import seat_env
from document_deliverables.seat.wire.seat_env import RUN_DIR_ENV as RUN_DIR_ENV, SOCKET_ENV

logger = logging.getLogger("tasks.daemon")

DEFAULT_RUN_DIR = seat_layout.TASKS_RUN
STICKY_DB_ENV = "SMD_STICKY_STOP_DB_PATH"
DEFAULT_STICKY_DB = "/opt/data/smd/sticky_stop.db"
POLL_ENV = "SMD_TASKS_POLL_SECONDS"
DEFAULT_MEMORY_MAX = 2560 * 1024 * 1024
WIPE_HOURS_ENV = "SMD_TASKS_WIPE_HOURS"
DEFAULT_WIPE_HOURS = 72
GATE_URL_ENV = "SMD_TASKS_GATE_URL"
DEFAULT_GATE_URL = "http://127.0.0.1:8643"
WAKE_SECRET_ENV = "WEBHOOK_SECRET_MCP"
WAKE_MAX_ATTEMPTS = 5
#: The kinds of work whose DELIVER wake first asks the broker whether the task's thread
#: already holds a reply sent after it finished (2026-11-06): the drafting
#: kind of work, whose completion reply the seat sends in code whatever the turn does.
THREAD_CHECKED_WORK_KINDS = frozenset({"drafting"})
#: ``main``'s exit when the Machine's stop signal ended the loop (128 + SIGINT,
#: the shell's own convention). ``operator/templates/entrypoint.sh`` does not
#: respawn on it; every other exit is a crash and is respawned.
STOPPED_EXIT = 130
CHILD_ENV_PASS = (
    "TASKS_DATA_DIR",
    "ANTHROPIC_API_KEY",
    "SMOKEBALL_REGION",
    "SMOKEBALL_ENVIRONMENT",
    "SMOKEBALL_CLIENT_ID",
    "SMOKEBALL_CLIENT_SECRET",
    "SMOKEBALL_API_KEY",
    "SMOKEBALL_AUTH_MODE",
    "SMOKEBALL_ACCOUNT_ID",
    "SMOKEBALL_REFRESH_TOKEN_FILE",
    "MEDCHRON_FIRM_CONFIG",
    "TASKS_PRICING_JSON",
    "CUSTOMER_SLUG",
    # The store of paid page text every kind of work reads through (document_deliverables/matter_file/papers/textcache.py,
    # matter/store.py): set on every task seat by entrypoint-work-kinds.sh, and the
    # switch that turns the page store on.
    PAGE_STORE_ENV,
)


#: ``stopped_by_smd`` is SMD's task stop (``smd_stop.py``): final, so a stopped
#: task is never resumed, requeued or claimed again by any kind of work.
#: ``observed``: a library setup task run with its seat switch off (``library_setup_work_kind``).
TERMINAL = frozenset({"delivered", "failed", "stopped_by_smd", "observed"})


@dataclass
class Daemon(BackOff):
    run_dir: Path
    broker: Any
    runner_cmd: list[str]
    customer_slug: str
    sticky_db: str = DEFAULT_STICKY_DB
    cgroup_root: Path = CGROUP_ROOT
    memory_max: int = DEFAULT_MEMORY_MAX
    wipe_hours: float = DEFAULT_WIPE_HOURS
    held_wipe_hours: float = retention.DEFAULT_HELD_WIPE_HOURS
    child_uid: str | None = None
    clock: Callable[[], float] = time.time
    child_env: dict[str, str] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)
    #: Wake id -> when THIS process first found the gateway unreachable for it
    #: (``wake_grace``). Never written to the volume.
    _unreachable_since: dict[str, float] = field(default_factory=dict)
    tasks_run: int = 0
    wakes_failed: int = 0
    #: The loop's stop flag, bound by ``run_forever``; a kind of work reads it when its
    #: child exits to tell a Machine stop from a failure.
    stopping: Callable[[], bool] = lambda: False
    #: How often a running task's beat thread rewrites the heartbeat
    #: (``child.run_child``), and how long a stop waits for a child to
    #: checkpoint before terminating it.
    heartbeat_seconds: float = 30.0
    drain_seconds: float = field(default_factory=child_mod.drain_seconds)
    #: The quiesce lines this kind of work already logged (``quiesce.py``: once each).
    _quiesce_logged: set[str] = field(default_factory=set)
    #: Task id -> the kind fingerprint a release asked it to pause under
    #: (``release_drain.py``), until its child exits.
    release_drains: dict[str, str] = field(default_factory=dict)
    gate_url: str = field(default_factory=lambda: os.environ.get(GATE_URL_ENV) or DEFAULT_GATE_URL)
    wake_secret: str = field(default_factory=lambda: os.environ.get(WAKE_SECRET_ENV, ""))
    #: What a kind names itself by: the wake's handoff id prefix, the memory
    #: cgroup, the heartbeat file and (unless ``TICK`` says otherwise) the tick
    #: file ``<WORK_KIND>-tick``. Every kind of work sets them; the base is no kind, only the
    #: seat's shared settings each kind of work is built from (``build``). The drafting
    #: kind of work also joins the demand kind's memory cgroup.
    WORK_KIND = ""
    HEARTBEAT = ""
    #: The tick file's name when it is not ``<WORK_KIND>-tick`` (the chronology's is
    #: ``tick``, from when it was this class).
    TICK = ""
    #: The logger the kind's own lines go to (``tasks.<kind>``; the chronology's
    #: is ``tasks.daemon``, from when it was this class), and the one its loop's
    #: lines go to when that differs (the drafting family's loop logs as
    #: ``tasks.drafting``, whose loop it was).
    LOGGER = "tasks.daemon"
    LOOP_LOGGER = ""
    #: The host's loop policy (``tick``), the kind's own. A kind of work that does not
    #: CLAIM runs no task: each tick wipes, wakes and beats. A
    #: kind of work that BACKS_OFF (demand, drafting) holds a held task final (a resume
    #: of one is refused, and a seat pause records no hold, since a recorded
    #: hold could never resume), retries a deferred task after a growing wait
    #: instead of at its queue's head, and backs off a task whose start raised.
    #: Any other kind of work takes its due requeued task first and clears a pause hold
    #: when the pause lifts.
    CLAIMS = True
    #: A kind of work whose task a release may pause (``release_drain.py``): its
    #: checkpoints keep everything paid for, and none sits between a document
    #: filed and its delivery recorded. Any other kind's task runs on while the
    #: release waits.
    DRAINS_FOR_RELEASE = False
    BACKS_OFF = False
    #: A backing-off kind's log lines: the word naming its task, and the line a
    #: refused resume of a held task logs (it takes the task id).
    TASK_WORD = ""
    HELD_RESUME_REFUSED = ""
    #: The child's argv after its task dir (the chronology's ``--json``), and the
    #: names it gets from the daemon's own environment beyond ``CHILD_ENV_PASS``.
    CHILD_ARGS: ClassVar[tuple[str, ...]] = ()
    ENV_PASS: ClassVar[tuple[str, ...]] = ()
    #: A kind of work whose runner writes ONE verdict object names the verdicts it may
    #: carry (``verdict.one``); a real ending reached as the Machine's stop
    #: landed is then recorded, never left to run again (``verdict.finished``).
    ONE_VERDICT: ClassVar[tuple[str, ...]] = ()
    #: The warnings a task deferred at its start logs, each taking the task id and
    #: the broker's error: (its task file could not be written, its running could
    #: not be recorded).
    START_DEFERRED = ("broker not ready for %s, deferring: %s", "broker not ready for %s, deferring: %s")

    # -- paths -------------------------------------------------------------
    @property
    def queue(self) -> Path:
        return self.run_dir / work_kinds.KIND_QUEUE_DIR.get(self.WORK_KIND, f"{self.WORK_KIND}-queue")

    @property
    def tasks(self) -> Path:
        return self.run_dir / work_kinds.KIND_TASKS_DIR.get(self.WORK_KIND, f"{self.WORK_KIND}-tasks")

    @property
    def _log(self) -> logging.Logger:
        return logging.getLogger(self.LOGGER)

    @property
    def _loop_log(self) -> logging.Logger:
        return logging.getLogger(self.LOOP_LOGGER or self.LOGGER)

    def task_dir(self, task_id: str) -> Path:
        return self.tasks / task_id

    # -- liveness ------------------------------------------------------------
    def heartbeat(self, *, running: str | None) -> None:
        cap = memory_cap_mode(self.cgroup_root)
        payload = {
            "pid": os.getpid(),
            "started_at": self.started_at,
            "last_poll_at": self.clock(),
            "tasks_run": self.tasks_run,
            "running": running,
            "memory_cap": cap,
            "queued": len(self._queued()),
            "wakes_pending": len(self._wakes_pending()),
            "wakes_failed": self.wakes_failed,
            "quiesced": quiesce.active(self),
            "paused_for_release": release_drain.listed(self, TERMINAL),
            # The broker's uid may not read the stop file; it reads this (workspace_broker/work_kind_take.py ``seat_paused``).
            "seat_paused": work_kind_proof.seat_paused(self),
        }
        tmp = self.run_dir / f".{self.HEARTBEAT}.tmp"
        try:
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            os.chmod(tmp, 0o644)
            tmp.replace(self.run_dir / f"{self.HEARTBEAT}.json")
            (self.run_dir / (self.TICK or f"{self.WORK_KIND}-tick")).touch()
        except OSError as exc:  # the daemon IS the thing the heartbeat reports on
            logger.warning("heartbeat write failed: %s", exc)

    # -- queue ---------------------------------------------------------------
    def _queued(self) -> list[Path]:
        if not self.queue.is_dir():
            return []
        return sorted(p for p in self.queue.glob("*.json") if not p.name.startswith("."))

    def _daemon_state(self, task_id: str) -> dict[str, Any]:
        return task_state.read(self, task_id)

    def _write_state(self, task_id: str, **fields: Any) -> dict[str, Any]:
        # Under the task's lock (``task_lock``): a seat-writer confirm holds it for its whole run, so this
        # read-modify-write never interleaves with one (review item 7, 2026-12-09).
        with task_lock.held(self.task_dir(task_id)):
            return task_state.merge(self, task_id, fields)

    def _beat(self, task_id: str, stop: Any) -> None:
        while not stop.wait(self.heartbeat_seconds):
            self.heartbeat(running=task_id)

    def _in_progress(self) -> list[str]:
        # A quiesced kind of work resumes nothing either: a resume starts a child.
        if not self.tasks.is_dir() or quiesce.active(self):
            return []
        out = []
        for d in sorted(self.tasks.iterdir()):
            st = self._daemon_state(d.name)
            if not (d.is_dir() and st.get("state") not in TERMINAL and st.get("claimed")):
                continue
            # SMD stopped it: ``smd_stop.take_unclaimed`` records it; it never
            # starts again (a kind's run_job records ``running`` before its child).
            if smd_stop.read(d) is not None:
                continue
            # A runner-held task (a refusal, an unexplained file, an unmatched
            # folder) is PARKED: it needs a person, and re-running it changes
            # nothing but the audit log (live-caught 2026-08-31: a cap-refused
            # task re-ran every tick, one RUNNING/HELD pair per cycle). Only a
            # seat-pause hold resumes by itself, via the sticky-stop path.
            if st.get("state") == "held" and not st.get("held_paused"):
                continue
            out.append(d.name)
        return out

    def claim_next(self) -> str | None:
        """Move the oldest envelope into its task dir. A file the broker has no
        row for is quarantined. An idle kind of work runs a requested proof first; a
        task whose kind is not proven on this seat waits (``work_kind_proof.py``)."""
        smd_stop.take_unclaimed(self)
        if quiesce.active(self) or proof_run.run_pending(self):
            return None
        for env_path in self._queued():
            task_id = env_path.stem
            if self._daemon_state(task_id).get("state") == task_state.UNREADABLE:
                continue  # nothing here says whether it ran: it is SMD's (``task_state.py``)
            try:
                row = self.broker.status(task_id)
            except BrokerError as exc:
                logger.warning("broker unreachable while claiming %s: %s", task_id, exc)
                return None
            if row is None:
                q = self.queue / "quarantine"
                q.mkdir(exist_ok=True, mode=0o700)
                env_path.replace(q / env_path.name)
                retention.mark_set_aside(q / env_path.name)
                logger.error("quarantined %s: the broker has no ledger row for it", task_id)
                continue
            # Before the kind-proof gate, which may release a hold: an ended
            # task's envelope never runs, whenever its kind of work is proven.
            why = smd_stop.stale_envelope(self, task_id, row)
            if why is not None:
                smd_stop.set_aside(self, env_path, task_id, why)
                continue
            if not work_kind_proof.admits(self, task_id, env_path, row):
                continue
            jd = self.task_dir(task_id)
            jd.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not work_kind_proof.claim_move(env_path, jd / "envelope.json"):
                continue  # the firm's workspace took it between the scan and this claim
            self._write_state(task_id, claimed=True, state="submitted", claimed_at=self.clock(), attempts=0)
            return task_id
        return None

    # -- one task ------------------------------------------------------------------
    def run_task(self, task_id: str) -> str:
        """Run one claimed task to a ledger state: the kind's gate
        (``_before_start``), its input file and the ``running`` record
        (``_start``), the child (``child.run_child``) and the kind's verdict
        mapping (``_report``). Returns the state, or ``deferred`` /
        ``interrupted`` / ``requeued`` (or a kind's own word, ``waiting``)."""
        early = self._before_start(task_id)
        if early is not None:
            return early
        jd = self._start(task_id)
        if jd is None:
            return "deferred"
        self._before_child(task_id)
        child_env = self._child_env(task_id, jd)
        verdict_mod.clear(jd)
        with (jd / "daemon.log").open("a", encoding="utf-8") as log:
            code, out = child_mod.run_child(
                self,
                task_id,
                resume_mod.start_run(self, task_id, [*self.runner_cmd, str(jd), *self.CHILD_ARGS]),
                cwd=jd,
                env=child_env,
                log=log,
                pidfile=self.run_dir / work_kinds.KIND_CHILD_PID[self.WORK_KIND],
                preexec=self._cgroup_preexec(),
            )
        self.tasks_run += 1
        self._after_child(task_id)
        cut = not self._ended(task_id, out or "") and resume_mod.cut_short_by_stop(self, task_id, code, out or "")
        release_drain.settle(self, task_id, cut_short=cut, terminal=TERMINAL)
        if cut:
            self._after_ending(task_id)
            return "interrupted"
        state = self._report(task_id, code, out or "")
        task_measures.send(self, task_id, jd)  # the task's measurements and limits, on its row
        self._after_ending(task_id)
        return state

    def _start(self, task_id: str) -> Path | None:
        """The task's input file, written fresh (``_write_job``), and its
        ``running`` record; None when the broker could not answer (deferred)."""
        try:
            jd = self._write_task(task_id)
        except BrokerError as exc:
            self._log.warning(self.START_DEFERRED[0], task_id, exc)
            return None
        try:
            self.broker.record(task_id, "running", self._running_fields(task_id))
        except BrokerError as exc:
            self._log.warning(self.START_DEFERRED[1], task_id, exc)
            return None
        return jd

    def _child_env(self, task_id: str, jd: Path) -> dict[str, str]:
        """The child's allow-listed environment: ``CHILD_ENV_PASS`` and the
        kind's ``ENV_PASS`` from the daemon's own, the kind's ``child_env``, and
        the task marker. The Smokeball connector exempts the tasks uid from
        recording each write in the audit ledger ONLY on a task this daemon
        launched, because the task's own rows record it; a person running as
        tasks by hand has no marker and must name themselves or is refused
        (smokeball_connector/write_record.py)."""
        out = {k: v for k, v in os.environ.items() if k in CHILD_ENV_PASS or k in self.ENV_PASS}
        out.update(self.child_env, TASKS_DAEMON_TASK_ID=str(task_id))
        out.update({**self._work_kind_env(task_id), **task_measures.child_env(jd)})  # its limits kept (and lifted)
        out.setdefault("TASKS_SEAT", "client")
        out.setdefault("PATH", "/usr/bin:/bin")
        out.setdefault("HOME", str(jd))
        return out

    # -- one task: the kind's own (each kind of work defines these) -------------------
    def _before_start(self, task_id: str) -> str | None:
        """HOOK. The kind's gate before anything is written: a state word ends
        this task's turn (its firm inputs not usable yet: ``deferred``), None
        runs it."""
        return None

    def _write_task(self, task_id: str) -> Path:
        """HOOK. Write the task's input file from its envelope, fresh before
        every run and every resume; returns the task dir."""
        raise NotImplementedError(f"the {self.WORK_KIND or 'base'} kind of work defines no task file")

    def _running_fields(self, task_id: str) -> dict[str, Any]:
        """HOOK. The fields of the attempt's ``running`` record ({} on most kinds of work)."""
        return {}

    def _work_kind_env(self, task_id: str) -> dict[str, str]:
        """HOOK. The kind's own child env: its firm inputs (pinned), state dirs."""
        return {}

    def _before_child(self, task_id: str) -> None:
        """HOOK. What the kind of work checks just before its child starts (an alert)."""

    def _note_paused(self, task_id: str) -> None:
        """HOOK. Note on the ledger row that the task paused for a release
        (``release_drain.settle``); a kind of work with no progress note has none."""

    def child_verb(self, env: dict[str, Any]) -> str | None:
        """The ``jobs`` command this kind's child would run for a task of this envelope: the word after
        the runner's own path in ``runner_cmd``. None when the runner is not the ``jobs`` command (a
        test's stand-in), so ``work_kind_proof.runs_on_seat`` checks only what the seat itself would run."""
        cmd = list(self.runner_cmd or [])
        if RUNNER_BIN not in cmd or cmd.index(RUNNER_BIN) + 1 >= len(cmd):
            return None
        return cmd[cmd.index(RUNNER_BIN) + 1]

    def _after_child(self, task_id: str) -> None:
        """HOOK. What the kind of work reads from its child's work before the ending."""

    def _ended(self, task_id: str, out: str) -> bool:
        """True when the child's verdict is a real ending, recorded even when the
        Machine's stop landed as it was written (``ONE_VERDICT`` kinds of work)."""
        if not self.ONE_VERDICT:
            return False
        return verdict_mod.finished(verdict_mod.one(self.task_dir(task_id), out, self.ONE_VERDICT))

    def _after_ending(self, task_id: str) -> None:
        """HOOK. What the kind hands over once the task's turn ended (a stop or a verdict)."""

    def _report(self, task_id: str, code: int, out: str) -> str:
        """HOOK. Map the child's verdict onto the ledger and the wake."""
        raise NotImplementedError(f"the {self.WORK_KIND or 'base'} kind of work defines no verdict mapping")

    def _compose_wake(self, task_id: str, state: str, fields: dict[str, Any], *, stage: str | None = None) -> str:
        """HOOK. The DELIVER turn's task text for a finished task."""
        raise NotImplementedError(f"the {self.WORK_KIND or 'base'} kind of work defines no wake")

    def _chown_child(self, path: Path) -> None:
        if not self.child_uid:
            return
        try:
            import pwd

            pw = pwd.getpwnam(self.child_uid)
        except KeyError:
            logger.error("child uid %s does not exist; the child would run as root, refusing", self.child_uid)
            raise
        for p in [path, *path.rglob("*")]:
            os.chown(p, pw.pw_uid, pw.pw_gid)
        # The child owns its task dir outright; nobody else needs a mode bit
        # (root reads regardless, and the broker never traverses jobs/).
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - owner-only; the rule fires on any chmod, and 0700 is the tightest mode that lets the child write its own workdir.
        os.chmod(path, 0o700)

    def _cgroup_preexec(self) -> Callable[[], None] | None:
        mode = memory_cap_mode(self.cgroup_root)
        if mode == "none":
            return None
        if mode == "cgroup2":
            cg = self.cgroup_root / self.WORK_KIND
            limit_file, limit = cg / "memory.max", str(self.memory_max)
        else:  # cgroup1: the hybrid layout Fly guests run
            cg = self.cgroup_root / "memory" / self.WORK_KIND
            limit_file, limit = cg / "memory.limit_in_bytes", str(self.memory_max)
        try:
            cg.mkdir(exist_ok=True)
            limit_file.write_text(limit)
        except OSError as exc:
            logger.error("cgroup setup failed (%s); running uncapped", exc)
            return None

        def preexec() -> None:
            (cg / "cgroup.procs").write_text(str(os.getpid()))

        return preexec

    # -- the deliver wake (ss#2616) --------------------------------------------
    def _wakes_pending(self) -> list[str]:
        if not self.tasks.is_dir():
            return []
        names = sorted(d.name for d in self.tasks.iterdir())
        return [n for n in names if (self._daemon_state(n).get("wake") or {}).get("pending")]

    def dispatch_wakes(self) -> None:
        """At-most-once with a loud loss: consumed on a 2xx answer AND on a
        timeout after the request was sent (a duplicate deliver turn is worse
        than a lost one). Consuming a wake is NOT counting the reply as sent:
        a consumed wake arms the reply watch (``proof/watch.py``), which pages
        SMD when the requester's reply is not seen in Sent Items in time. A
        paused seat's 503 retries without consuming an attempt, and so does a
        gateway that cannot be reached at all, for
        ``wake_grace.WAKE_UNREACHABLE_GRACE_SECONDS`` of this process; five real failures
        write a same-state ledger note (an audit row) and page."""
        self._dispatch_wakes()
        proof_watch.check_reply_watches(self)
        proof_watch.check_reroutes(self)

    def _thread_already_answered(self, task_id: str, wake: dict[str, Any]) -> bool:
        """True when this kind's DELIVER wake must not start, because the task's
        thread already holds a reply sent after the task finished (an SMD hand
        release counts): the completion would be the requester's second email
        (A&P, 2026-11-06). The wake is closed, not retried, and the daemon log
        says why in one line. Asked once per wake; a broker that could not
        answer lets the wake go (the broker's bind re-checks at the send)."""
        if self.WORK_KIND not in THREAD_CHECKED_WORK_KINDS or wake.get("thread_checked"):
            return False
        broker = getattr(self.broker, "client", self.broker)
        seen = rewake.thread_check(broker)(rewake.reply_kind(self.WORK_KIND), task_id)
        if seen.get("checked") and seen.get("answered"):
            wake.update(pending=False, outcome="refused: thread_answered")
            self._write_state(task_id, wake=wake)
            logger.warning("%s task %s: DELIVER wake not sent: %s", self.WORK_KIND, task_id, seen["answered"])
            return True
        if seen.get("checked"):
            wake["thread_checked"] = True
            self._write_state(task_id, wake=wake)
        return False

    def _dispatch_wakes(self) -> None:
        import http.client
        from urllib.parse import urlparse

        for task_id in self._wakes_pending():
            wake = dict(self._daemon_state(task_id).get("wake") or {})
            if not self.wake_secret:
                logger.warning("no %s in the daemon env; wake for %s stays pending", WAKE_SECRET_ENV, task_id)
                return
            if self._thread_already_answered(task_id, wake):
                continue
            # Each distinct wake gets its own id and every re-post of one wake the
            # same id (`rewake.handoff_id`): the gateway drops a reused id with the
            # same text and refuses one with different text (admission_conflict).
            # The number is persisted BEFORE the post (`rewake.post_id`).
            body = json.dumps({"handoff_id": rewake.post_id(self, task_id, wake), "task": wake["task"]})
            url = urlparse(self.gate_url)
            sent = False
            outcome = "error"
            try:
                conn = http.client.HTTPConnection(url.hostname or "127.0.0.1", url.port or 8643, timeout=15)
                try:
                    conn.connect()
                    sent = True
                    conn.request(
                        "POST",
                        "/webhooks/handoff",
                        body=body,
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.wake_secret}"},
                    )
                    resp = conn.getresponse()
                    raw = resp.read()
                    if 200 <= resp.status < 300:
                        outcome = "delivered"
                    elif resp.status == 503 and b"paused" in raw:
                        outcome = "paused"
                    else:
                        outcome = f"status {resp.status}"
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001 - each shape maps to a wake decision
                outcome = wake_grace.failed_outcome(exc, sent=sent)
            # Before every other branch, so any answer (delivered, paused, a
            # timeout) ends this wake's grace and a later outage starts afresh.
            if wake_grace.waiting(self, task_id, outcome):
                continue
            if outcome == "delivered" or (sent and outcome.startswith("timeout")):
                wake.update(pending=False, sent_at=self.clock(), outcome=outcome)
                self._write_state(task_id, wake=wake)
                proof_watch.arm_reply_watch(self, task_id)
                continue
            if outcome == "paused":
                logger.info("seat paused; wake for %s stays pending without consuming an attempt", task_id)
                continue
            wake["attempts"] = int(wake.get("attempts", 0)) + 1
            logger.warning(
                "wake for %s failed (%s), attempt %d/%d", task_id, outcome, wake["attempts"], WAKE_MAX_ATTEMPTS
            )
            if wake["attempts"] >= WAKE_MAX_ATTEMPTS:
                wake.update(pending=False, outcome=f"failed: {outcome}")
                self.wakes_failed += 1
                try:
                    state = self._daemon_state(task_id).get("state") or "failed"
                    self.broker.record(task_id, state, {"wake": {"wake_failed": True, "outcome": outcome}})
                except BrokerError as exc:
                    logger.error("could not record the lost wake for %s: %s", task_id, exc)
                proof_watch.wake_lost(self, task_id, outcome)
            self._write_state(task_id, wake=wake)

    # -- the loop ------------------------------------------------------------------
    def _paused(self, task_id: str) -> bool:
        level = sticky_level(self.sticky_db)
        if level != "HARD_STOP":
            return False
        if self.BACKS_OFF:
            return True
        if not self._daemon_state(task_id).get("held_paused"):
            try:
                run = run_record.fields_for(self, "stop", code="seat_paused")
                self.broker.record(task_id, "held", {"reason": "seat paused (sticky stop HARD_STOP)", **run})
            except BrokerError as exc:
                logger.warning("could not record the pause hold for %s: %s", task_id, exc)
            self._write_state(task_id, state="held", held_paused=True)
        return True

    def wipe_expired(self) -> list[str]:
        """Terminal tasks at `wipe_hours`, parked ones at `held_wipe_hours`
        (`retention.py` carries the policy and why it is two windows). The
        hourly unrecorded-spend sweep (`sweeps.before_wipe`) runs first, before a
        workdir whose usage it reads can go."""
        sweeps.before_wipe(self)  # the hourly unrecorded-spend sweep, then the set-aside prune
        return retention.wipe_expired(self, TERMINAL)

    def poll_requests(self) -> None:
        """HOOK. What a kind of work answers while it would otherwise only wait: called
        once a second from the idle sleep and from a running child's wait. It
        must not raise (``request_additions.take`` does not)."""

    def tick(self) -> str | None:
        """One iteration: resume requests, heartbeat, wipe, wakes, then one task
        (the kind's loop policy: ``CLAIMS``, ``BACKS_OFF``)."""
        if not self.CLAIMS:
            self.wipe_expired()
            self.dispatch_wakes()
            self.heartbeat(running=None)
            return None
        self.poll_requests()
        if self.BACKS_OFF:
            self._refuse_held_resumes()
        resume_mod.take_requests(self)
        self.wipe_expired()
        self.dispatch_wakes()
        if self.BACKS_OFF:
            current = self._ready()
        else:
            current = requeue.due(self, self._in_progress())
        task_id = current[0] if current else self.claim_next()
        self.heartbeat(running=task_id)
        if task_id is None:
            return None
        if quiesce.read(self) is None:
            # Its turn with no release waiting: not paused, even when this turn
            # ends before a child starts (a deferral), so no release waits on it.
            release_drain.clear(self, task_id)
        if self._paused(task_id):
            return "paused"
        if self.BACKS_OFF:
            return self._run_backing_off(task_id)
        was_paused = bool(self._daemon_state(task_id).get("held_paused"))
        if was_paused:
            self._write_state(task_id, held_paused=False)
        out = self.run_task(task_id)
        if was_paused and out == "deferred" and self._daemon_state(task_id).get("state") == "held":
            # A pause lifted, and the broker could not start the run yet: still
            # a pause hold, which resumes by itself, never a runner hold, which
            # waits for a person forever (the lifecycle matrix, 2026-11-17).
            self._write_state(task_id, held_paused=True)
        return out

    def run_forever(self, stop: Callable[[], bool], poll_seconds: float) -> None:
        self.stopping = stop
        while not stop():
            try:
                self.tick()
            except Exception:
                logger.exception("tick failed")
            sweeps.after_tick(self)  # the handed requests' clock: rows past their deadline end and page SMD
            slept = 0.0
            while slept < poll_seconds and not stop():
                time.sleep(min(1.0, poll_seconds - slept))
                slept += 1.0
                smd_stop.take_unclaimed(self)
                self.poll_requests()


def _require(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise SystemExit(f"{name} is required")
    return v


def build() -> Daemon:
    """The seat's shared settings every kind of work is built from (each kind's
    ``build_work_kind``). It runs nothing itself: it has no kind of work, so no queue, no
    child and no beat; ``runner_cmd`` and ``memory_max`` are each kind's own."""
    run_dir = Path(os.environ.get(seat_env.RUN_DIR_ENV) or DEFAULT_RUN_DIR)
    return Daemon(
        run_dir=run_dir,
        broker=BrokerClient(_require(SOCKET_ENV)),
        runner_cmd=[],
        customer_slug=_require("CUSTOMER_SLUG"),
        sticky_db=os.environ.get(STICKY_DB_ENV) or DEFAULT_STICKY_DB,
        wipe_hours=float(os.environ.get(WIPE_HOURS_ENV) or DEFAULT_WIPE_HOURS),
        held_wipe_hours=float(os.environ.get(retention.HELD_WIPE_HOURS_ENV) or retention.DEFAULT_HELD_WIPE_HOURS),
        child_uid=CHILD_UID_NAME,
    )


#: How often the supervisor wakes to look at the stop flag and the kinds of work.
SUPERVISE_SECONDS = 0.5


def supervise(threads: list[Any], *, stop: Callable[[], bool]) -> None:
    """The main thread's loop: it runs no kind of work, it only waits, so the signal
    handlers and ``STOPPED_EXIT`` stay on the main thread. It returns on the
    Machine's stop, or when every kind thread has ended without one (each
    kind's loop catches its ticks' errors, so that is a crash and the
    entrypoint respawns the daemon)."""
    while not stop():
        if not any(t.is_alive() for t in threads):
            logger.error("no kind of work is running; the tasks daemon exits for the entrypoint to respawn it")
            return
        time.sleep(SUPERVISE_SECONDS)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=os.environ.get("SMD_TASKS_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    stopped: dict[str, Any] = {"flag": False, "at": None}

    def _stop(*_: Any) -> None:
        stopped["flag"] = True
        stopped["at"] = stopped["at"] or time.monotonic()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        d = build()
    except SystemExit as exc:
        logger.error("tasks daemon not started: %s", exc)
        return 2
    if memory_cap_mode(d.cgroup_root) == "none":
        logger.error(
            "no cgroup memory controller at %s; tasks will run UNCAPPED (boot smoke fails on this)", d.cgroup_root
        )
    poll = float(os.environ.get(POLL_ENV) or 5)
    logger.info("tasks daemon up: run_dir=%s poll=%ss", d.run_dir, poll)
    # Every kind of work on its own thread, started the same way from one table, so no
    # kind of work waits on another's task (``lanes.WORK_KINDS``). Imported here, not at the
    # top: the runner core imports no kind of work (test_runner_core_imports_no_lane).
    from .work_kind_modules import start_work_kinds

    threads = [t for t in start_work_kinds(d, stop=lambda: stopped["flag"], poll_seconds=poll) or [] if t is not None]
    supervise(threads, stop=lambda: stopped["flag"])
    # Each kind of work drains its own child under the same deadline, measured from the
    # stop; the process waits for them instead of abandoning them mid-checkpoint
    # (they are daemon threads).
    if stopped["flag"]:
        child_mod.join_work_kinds(threads, since=stopped["at"], budget=d.drain_seconds)
    # The Machine's stop is FINAL for this process: the entrypoint's loop
    # restarts the daemon on any other exit, and a daemon respawned inside a
    # dying Machine has no stop flag. On 2026-10-15 one did exactly that,
    # re-running claimed work and spending a DELIVER wake's five attempts on a
    # gateway that was already gone (proof:wake_lost, a page for a deploy).
    return STOPPED_EXIT if stopped["flag"] else 0


if __name__ == "__main__":
    sys.exit(main())
