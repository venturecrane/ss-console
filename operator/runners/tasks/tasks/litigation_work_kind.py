"""The litigation kind of work: the root daemon's fourth slot, for litigation status tasks.

The drafting kind of work with the litigation swaps (it subclasses ``DraftingWorkKind`` for
the loop, the held-is-final rule, the back-off and the cgroup join):

* its own queue (``SMD_LITIGATION_QUEUE_DIR``, written by the broker's
  ``litigation_task_submit`` as ``<queue>/<task_id>.json``), task dirs
  ``<run_dir>/litigation-tasks``, tick ``<run_dir>/litigation-tick``, child pid
  ``<run_dir>/litigation-child.pid``;
* the broker's LITIGATION verbs: ``litigation_task_status`` (a task's row; with
  no task id, the root view's ``month_cents``) and ``litigation_task_record``;
* its child: ``tasks litigate <task_dir>``, with the litigation inputs and
  the kind's state dir on the allow-listed env, and ``job.json`` stamped fresh
  before every run with the slug, the month's litigation spend and the two
  caps from ``litigation-firm.yaml``;
* its wake: the ``litigation-status`` skill's DELIVER mode, counts only, and
  for a delivered one what was kept of how the person it writes to wants the
  email worded (``knowledge.for_email``; nothing kept, nothing added);
* the billing cycle's status-list allowance (2026-10-24), read when a status
  list starts, before anything is spent (the chronology page allowance's
  moment): a list past the cycle's included lists is held ``list_allowance:``
  without starting the child and SMD is paged ``limit_held`` to quote it. A
  deadlines report, a staff reassignment and a proof run's twin are never held
  by it;
* its stops (Captain, 2026-11-06): a held, failed or waiting list pages SMD
  once (``task_notes.tell``, ``job_stopped``) and the firm is told nothing; the
  DELIVER turn it wakes is refused its bind (broker ``stop_note``). A delivered
  list is replied on by that turn, in the skill's words, as before.

Memory: the child joins the DEMAND kind's memory cgroup and waits while a
demand OR a drafting child is live, so the Machine's caps do not grow by a
fourth slot. A litigation task runs for a long time, so a heartbeat thread keeps
the kind's tick fresh while the child runs (the drafting kind's tick stalls for
a whole task; boot smoke and monitoring read this tick).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from records_contract import both_names

from . import knowledge, work_kinds, smd_stop, task_measures, task_notes, spend, workspace_take, verdict as verdict_mod
from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError
from .firm_inputs import pin_env
from document_deliverables.matter_file.papers import store as page_store_mod
from .child import as_the_child
from .daemon import Daemon
from .proof import holds as proof_holds, watch as proof_watch
from .skill_load import load_line
from .drafting_work_kind import DraftingWorkKind
from . import seat_layout

logger = logging.getLogger("tasks.litigation")

QUEUE_ENV = "SMD_LITIGATION_QUEUE_DIR"
INPUTS_ENV = "TASKS_LITIGATION_INPUTS"
STATE_ENV = "TASKS_LITIGATION_STATE_DIR"
MEMORY_ENV = "SMD_LITIGATION_MEMORY_MAX_BYTES"
DEFAULT_MEMORY = 1024 * 1024 * 1024
SKILL = "litigation-status"
#: The demand cgroup's other children, declared
#: once as ``waits_for`` in operator/contracts/work-kinds.yaml (work-health reads it).
BUSY_PIDS = tuple(work_kinds.KIND_CHILD_PID[work_kind] for work_kind in work_kinds.KIND_WAITS_FOR["litigation"])
BUSY_RETRY_SECONDS = 30.0
HEARTBEAT_SECONDS = 30.0
#: The deadlines report's file names (``litigation/deadlines/book.py``), the
#: only names a wake ever carries: a fixed template, a date, a task suffix.
DEADLINES_FILE = re.compile(
    r"(Litigation deadlines|Statute report) \d{1,2}-\d{1,2}-\d{2} \(Operator [0-9A-Z]{6}\)\.xlsx"
)


class LitigationBroker:
    def __init__(self, client: BrokerClient) -> None:
        self.client = client

    def status(self, task_id: str) -> dict[str, Any] | None:
        return self.client._request({"action": "litigation_task_status", "task_id": task_id}).get("job")

    def record(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self.client._request(
            {"action": "litigation_task_record", "task_id": task_id, "state": state, "fields": fields}
        )

    def list_allowance(self, task_id: str) -> dict[str, Any]:
        """The cycle's status-list allowance without this task. A missing value
        raises: the kind of work defers rather than run a list it cannot meter."""
        v = self.client._request({"action": "litigation_task_status", "exclude_task_id": task_id}).get("list_allowance")
        if not isinstance(v, dict) or not isinstance(v.get("authored"), bool):
            raise BrokerError("litigation_task_status carried no list_allowance; the list cannot be metered")
        return v

    def month_cents(self, exclude_task_id: str) -> int:
        """This Pacific month's litigation spend. A missing value raises: the
        kind of work defers rather than run unmetered.
        The task itself is left out (``exclude_job_id``): its child adds its
        own spend, so a resumed task is counted once, not twice."""
        v = self.client._request({"action": "litigation_task_status", "exclude_task_id": exclude_task_id}).get(
            "month_cents"
        )
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise BrokerError("litigation_task_status carried no month_cents; the task cannot be metered")
        return v


def litigation_runner_cmd() -> list[str]:
    return as_the_child("litigate")


@dataclass
class LitigationWorkKind(DraftingWorkKind):
    queue_dir: Path = field(default_factory=lambda: Path(seat_layout.LITIGATION_QUEUE))
    inputs_dir: str | None = None
    state_dir: str | None = None
    textcache_dir: str | None = None
    heartbeat_seconds: float = HEARTBEAT_SECONDS
    WORK_KIND = "litigation"
    #: Not paused for a release: its runner keeps no Machine-stop checkpoint.
    DRAINS_FOR_RELEASE = False
    HEARTBEAT = "litigation-heartbeat"
    LOGGER = "tasks.litigation"
    DRAFTING_STEPS = False
    ONE_VERDICT = ("delivered", "held", "failed")
    INPUTS_DEFERRED = "litigation inputs not usable yet, deferring %s once: %s"
    BUSY_RETRY_SECONDS = BUSY_RETRY_SECONDS
    BUSY_PIDS = BUSY_PIDS

    def task_doc(self, task_id: str, envelope: dict[str, Any] | None = None) -> dict[str, Any]:
        """The child's ``job.json``: the envelope stamped with the slug, the month's litigation spend and the
        two caps from ``litigation-firm.yaml``. The firm's workspace reads the same document
        (``litigation/workspace_task.py`` ``inputs``), so both routes run a task from one stamp. ``envelope``:
        the task's envelope as given (a dry read of a task never taken, whose task dir holds none yet)."""
        from .litigation import firm as lit_firm

        env = envelope if envelope is not None else both_names.read_json(self.task_dir(task_id) / "envelope.json")
        firm = lit_firm.load(self.inputs_dir)
        return {
            **env,
            "task_id": task_id,
            "kind": "litigation",
            "slug": self.customer_slug,
            "month_cents_used": self.broker.month_cents(task_id),
            "per_job_cap_usd": float(firm.data["per_job_cap_usd"]),
            "monthly_budget_usd": float(firm.data["monthly_budget_usd"]),
        }

    def _write_task(self, task_id: str) -> Path:
        jd = self.task_dir(task_id)
        doc = self.task_doc(task_id)
        (jd / "data").mkdir(exist_ok=True)
        (jd / "job.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        self._chown_child(jd)
        return jd

    def _before_start(self, task_id: str) -> str | None:
        gated = self._gate(task_id)
        return gated if gated is not None else self._allowance_hold(task_id)

    def _start(self, task_id: str) -> Path | None:
        """A move queued before moves waited for a yes is ended by the broker at its first record, and SMD told
        (``litigation_verbs.litigation_dispatch``): it ends here too, and is not tried again."""
        jd = super()._start(task_id)
        if jd is None and "approved" not in (self._envelope(task_id).get("reassign") or {"approved": None}):
            try:
                ended = (self.broker.status(task_id) or {}).get("state") == "failed"
            except BrokerError:
                ended = False  # the broker did not answer: tried again
            if ended:
                self._write_state(task_id, state="failed", finished_at=self.clock())
        return jd

    def _inputs_error(self) -> Exception | None:
        from .litigation import firm as lit_firm

        try:
            lit_firm.load(self.inputs_dir)
        except lit_firm.LitigationConfigError as exc:
            return exc
        return None

    def _work_kind_env(self, task_id: str) -> dict[str, str]:
        out: dict[str, str] = page_store_mod.child_env()
        if self.inputs_dir:
            out[INPUTS_ENV] = str(pin_env(self.inputs_dir))
        if self.state_dir:
            out[STATE_ENV] = str(self.state_dir)
        return out

    def _allowance_reason(self, task_id: str, envelope: dict[str, Any] | None = None) -> str | None:
        """The ``list_allowance:`` hold reason when this status list may not
        start, else None. Raises ``BrokerError`` when the broker cannot say.
        ``envelope``: as given, in place of the task dir's (``job_doc``)."""
        if proof_watch.in_proof_run(self):
            return None  # a proof run's twin files nothing and is never delivered
        try:
            env = envelope if envelope is not None else both_names.read_json(self.task_dir(task_id) / "envelope.json")
        except (OSError, ValueError):
            env = {}
        if str(env.get("report") or "status") != "status":
            return None  # the allowance is for status lists only
        state = self.broker.list_allowance(task_id)
        if not state["authored"]:
            return None  # unset: no cap
        row = (self.broker.status(task_id) or {}).get("row") or {}
        if row.get("over_allowance_ref"):
            return None  # SMD quoted this list and the firm accepted (root's resubmit)
        if not state.get("readable"):
            problem = str(state.get("problem") or "unreadable")[:200]
            return (
                f"list_allowance: the authored list allowance or its billing cycle cannot be read ({problem}); "
                "the list was not started"
            )
        used, allowance = int(state.get("used") or 0), int(state.get("allowance") or 0)
        task_measures.counted(self, task_id, allowance, used)  # the count as it stood, on the task's row
        if used < allowance or task_measures.lifts(env):
            return None  # within the count, or the seat's limits.mode: proceed
        return (
            f"list_allowance: {used} of the {allowance} status lists included in {state.get('cycle') or 'this cycle'} "
            "are delivered; the list was not started and is held for SMD to quote"
        )

    def _allowance_hold(self, task_id: str) -> str | None:
        """Hold a status list past the cycle's allowance before anything runs:
        ``running -> held`` with nothing spent, SMD paged (``proof/watch.settle``
        pages ``limit_held`` for a ``list_allowance:`` reason, and
        ``task_notes`` its one ``job_stopped``). The firm is told nothing
        (Captain, 2026-11-06): the DELIVER turn it wakes is refused its bind."""
        try:
            reason = self._allowance_reason(task_id)
            if reason is None:
                return None
            self.broker.record(task_id, "running", {})
        except BrokerError as exc:
            logger.warning("broker could not meter %s's list allowance, deferring: %s", task_id, exc)
            return "deferred"
        cents = spend.recorded_cents(self.task_dir(task_id), self.WORK_KIND, 0)  # a resumed task keeps what it spent
        fields: dict[str, Any] = {"cents": cents, "reason": reason[:500], "stage": "allowance"}
        state, fields = proof_watch.settle(self, task_id, [], "held", fields)
        try:
            self.broker.record(task_id, state, fields)
        except BrokerError as exc:
            self._unrecorded(task_id, state, exc)
        return self._close(task_id, state, fields)

    def _fail_unconfigured(self, task_id: str, exc: Exception) -> str:
        reason = (
            "config_missing: the litigation firm inputs are not usable on this seat: " + str(exc).split(";")[0][:300]
        )
        try:
            self.broker.record(task_id, "running", {})
            cents = spend.recorded_cents(self.task_dir(task_id), self.WORK_KIND, 0)
            self.broker.record(task_id, "failed", {"cents": cents, "reason": reason, "stage": "config"})
        except BrokerError as err:
            logger.error("could not record config_missing for %s: %s", task_id, err)
            return "deferred"
        return self._close(task_id, "failed", {"stage": "config", "reason": reason})

    def _report(self, task_id: str, code: int, out: str) -> str:
        v = verdict_mod.one(self.task_dir(task_id), out, self.ONE_VERDICT)
        if v is None:
            from .litigation.reassign.write import no_verdict

            v = no_verdict(self.task_dir(task_id), code)
        state = str(v["verdict"])
        fields: dict[str, Any] = {k: v.get(k) for k in ("stage", "folder_id")}
        for k in ("cents", "matters_total", "matters_reread", "flags_new"):
            fields[k] = int(v.get(k) or 0)
        fields["cents"] = spend.recorded_cents(self.task_dir(task_id), self.WORK_KIND, fields["cents"])
        fields["files"] = [f for f in v.get("files") or [] if isinstance(f, dict)]
        if isinstance(v.get("counts"), dict):  # the deadlines report's named counts (integers only)
            fields["counts"] = {str(k): int(n) for k, n in v["counts"].items() if isinstance(n, int)}
        if isinstance(v.get("writes"), list):  # a reassignment's writes, onto the task's audit row
            fields["writes"] = [w for w in v["writes"] if isinstance(w, dict)]
        if isinstance(v.get("plan"), dict):  # a reassignment's list, which a yes approves
            fields["plan"] = v["plan"]
        if v.get("reason"):
            fields["reason"] = str(v["reason"])[:500]
        elif state == "delivered" and self._daemon_state(task_id).get("state") == workspace_take.STATE:
            fields["reason"] = ""  # the take's own reason, left on a delivered row, once told a requester false things
        fields.update(
            page_store_mod.task_fields(self.task_dir(task_id))
        )  # the task's page-store counts, for its audit row
        state, fields = proof_watch.settle(self, task_id, [v], state, fields)
        # Read before the ending is recorded: a stop between the record and the wake would cost the client its email.
        kept = self._kept(task_id, state)
        try:
            self.broker.record(task_id, state, fields)
        except BrokerError as exc:
            self._unrecorded(task_id, state, exc)
        return self._close(task_id, state, fields, kept)

    def _kept(self, task_id: str, state: str) -> str:
        """What was kept of how the person a delivered one is written to wants the email worded."""
        requester = str(self._envelope(task_id).get("requester") or "")
        return knowledge.for_email(self.WORK_KIND, requester) if state == "delivered" else ""

    def _unrecorded(self, task_id: str, state: str, exc: Exception) -> None:
        """An ending the broker did not take. The seat's own run goes on, its state file keeping it; a task the
        workspace holds is left as it was, for the workspace to say again: closed here over a row that never ended,
        it read as done and its reply was refused for good."""
        if self._daemon_state(task_id).get("state") == workspace_take.STATE:
            raise exc
        logger.error("could not record %s for %s: %s (the state file keeps it)", state, task_id, exc)

    def _close(self, task_id: str, state: str, fields: dict[str, Any], kept: str = "") -> str:
        """The task ended as its ledger row says: SMD paged on a held or failed one (the firm is told nothing,
        Captain 2026-11-06), then its state and its wake in ONE write, last. Cut short anywhere before that write,
        the task still reads as the workspace's, and :meth:`finish_taken` closes it."""
        reason = fields.get("reason") or None
        if state != "delivered":
            task_notes.tell(self, task_id, why=f"the task ended {state}", recorded={"state": state, "reason": reason})
        ended: dict[str, Any] = {"state": state, "finished_at": self.clock(), "reason": reason}
        asked = {"state": state, "reason": reason, "report": self._envelope(task_id).get("report")}
        if not task_notes.asks(self.WORK_KIND, asked):  # a reassignment's question is the broker's: no turn is woken
            task = "\n".join(filter(None, [self._compose_wake(task_id, state, fields), kept]))
            ended["wake"] = {"pending": True, "attempts": 0, "task": task}
        self._write_state(task_id, **ended)
        return state

    def finish_taken(self, task_id: str, row: dict[str, Any]) -> None:
        """A task the workspace took whose row has ended and which was never closed here: closed from the row,
        which holds all its wake says (``workspace_take.finish_ended``, which holds the task's lock)."""
        state = str(row.get("state") or "")
        if state not in self.ONE_VERDICT:
            return
        if state == "delivered" and row.get("reason"):  # recorded before the first record cleared it (``_report``)
            self.broker.record(task_id, state, {"reason": ""})
            row = {**row, "reason": ""}
        self._close(task_id, state, row, self._kept(task_id, state))
        smd_stop.set_aside_queue_copy(self, task_id, f"ended {state} in the firm's workspace")
        logger.warning("litigation task %s: its ending (%s) was cut short, and is finished here", task_id, state)

    def claim_next(self) -> str | None:
        workspace_take.finish_ended(self)
        return super().claim_next()

    def _envelope(self, task_id: str) -> dict[str, Any]:
        try:
            env = both_names.read_json(self.task_dir(task_id) / "envelope.json")
        except (OSError, ValueError):
            return {}
        return env if isinstance(env, dict) else {}

    def _compose_wake(self, task_id: str, state: str, fields: dict[str, Any], *, stage: str | None = None) -> str:
        """Code- and broker-authored text only: counts, ids, sizes. Never a
        file name, a matter fact, or the runner's free-text reason."""
        env = self._envelope(task_id)
        trig = str(env.get("trigger") or "")
        files = (
            "; ".join(f"{f.get('role') or 'file'} ({int(f.get('size') or 0)} bytes)" for f in fields.get("files") or [])
            or "none"
        )
        if env.get("report") == "deadlines":
            return self._deadlines_wake(task_id, state, fields, env, trig, stage)
        if env.get("report") == "reassign":
            from .litigation.reassign import wake as reassign_wake

            verdict = verdict_mod.one(self.task_dir(task_id), "", self.ONE_VERDICT) or {}
            return reassign_wake.compose(
                task_id=task_id, skill=SKILL, state=state, fields=fields, env=env, trig=trig, stage=stage,
                detail=verdict.get("reassign") or {},
                hold_line=proof_holds.wake_line("litigation", fields.get("reason")) if state == "held" else None,
            )  # fmt: skip
        lines = [
            f"Run the {SKILL} skill's DELIVER mode for litigation task {task_id}.",
            load_line(SKILL),
            "Kind: litigation." + (" Report: discovery breakdown." if env.get("report") == "discovery12" else ""),
            f"Trigger: {trig if trig in ('request', 'scheduled') else 'unknown'}.",
            f"Outcome: {state}.",
            f"Matters: {int(fields.get('matters_total') or 0)}; re-read this run: {int(fields.get('matters_reread') or 0)}; new flags: {int(fields.get('flags_new') or 0)}.",
            f"Folder id: {fields.get('folder_id') or 'none'}.",
            f"Files: {files}.",
            f"Requested by: {env.get('requester') or ''}.",
        ]
        if env.get("report") == "discovery12":
            # A count, never a matter: files the reading service declined twice,
            # printed in the breakdown for a hand check (discovery12/run.py).
            counts = (verdict_mod.one(self.task_dir(task_id), "", self.ONE_VERDICT) or {}).get("counts") or {}
            declined = int(counts.get("d12_declined") or 0)
            lines.append(f"Declined by the reading service (marked for a hand check): {declined}.")
        if state != "delivered":
            where = str(fields.get("stage") or stage or "")
            lines.append(
                f"Reason: stopped at {where if re.fullmatch(r'[a-z0-9_]{1,24}', where) else 'the runner (no verdict)'}."
            )
        if state == "held":  # the firm-safe token the skill words; the reason stays SMD's
            lines.append(proof_holds.wake_line("litigation", fields.get("reason")))
        return "\n".join(lines)

    def _deadlines_wake(
        self, task_id: str, state: str, fields: dict[str, Any], env: dict[str, Any], trig: str, stage: str | None
    ) -> str:
        """The deadlines report's wake. Code-authored text only: integers, the
        file names this code composed (a fixed template, the date and the task
        suffix, never a matter fact), and tokens."""
        raw = fields.get("counts")
        counts: dict[str, Any] = raw if isinstance(raw, dict) else {}
        folder = str(env.get("folder_name") or "")  # authored config, the broker's copy (ledger _FOLDER)
        names = [
            str(f.get("name") or "")
            for f in fields.get("files") or []
            if DEADLINES_FILE.fullmatch(str(f.get("name") or ""))
        ]
        lines = [
            f"Run the {SKILL} skill's DELIVER mode for litigation task {task_id}.",
            load_line(SKILL),
            "Kind: litigation. Report: deadlines.",
            f"Trigger: {trig if trig in ('request', 'scheduled') else 'unknown'}.",
            f"Outcome: {state}.",
            "Counts: " + ("; ".join(f"{k} {int(v)}" for k, v in sorted(counts.items())) or "none") + ".",
            f"Folder: {folder if re.fullmatch(r'[A-Za-z0-9 ._()-]{1,80}', folder) else 'none'}.",
            f"Files: {'; '.join(names) or 'none'}.",
            f"Requested by: {env.get('requester') or ''}.",
        ]
        if state != "delivered":
            where = str(fields.get("stage") or stage or "")
            lines.append(
                f"Reason: stopped at {where if re.fullmatch(r'[a-z0-9_]{1,24}', where) else 'the runner (no verdict)'}."
            )
        if state == "held":
            lines.append(proof_holds.wake_line("litigation", fields.get("reason")))
        return "\n".join(lines)


def build_work_kind(d: Daemon) -> LitigationWorkKind | None:
    raw = os.environ.get(QUEUE_ENV, "").strip()
    if not raw:
        logger.info("no %s; the litigation kind is not started", QUEUE_ENV)
        return None
    from .litigation.manifest import state_dir
    from document_deliverables.matter_file.papers.textcache import cache_dir

    return LitigationWorkKind(
        run_dir=d.run_dir,
        broker=LitigationBroker(d.broker.client if hasattr(d.broker, "client") else d.broker),
        runner_cmd=litigation_runner_cmd(),
        customer_slug=d.customer_slug,
        sticky_db=d.sticky_db,
        cgroup_root=d.cgroup_root,
        memory_max=int(os.environ.get(MEMORY_ENV) or DEFAULT_MEMORY),
        wipe_hours=d.wipe_hours,
        held_wipe_hours=d.held_wipe_hours,
        child_uid=d.child_uid,
        queue_dir=Path(raw),
        inputs_dir=os.environ.get(INPUTS_ENV) or None,
        state_dir=str(state_dir()),
        textcache_dir=str(cache_dir()),
    )


def start_work_kind(d: Daemon, *, stop: Callable[[], bool], poll_seconds: float) -> threading.Thread | None:
    work_kind = build_work_kind(d)
    if work_kind is None:
        return None
    t = threading.Thread(target=work_kind.run_forever, args=(stop, poll_seconds), name="litigation-kind", daemon=True)
    t.start()
    logger.info("litigation kind up: queue=%s tasks=%s", work_kind.queue, work_kind.tasks)
    return t


__all__ = ["LitigationBroker", "LitigationWorkKind", "build_work_kind", "start_work_kind"]
