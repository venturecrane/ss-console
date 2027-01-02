"""The negotiation kind of work: a root daemon slot of its own, for the negotiation watch.

The drafting kind's loop (it subclasses ``DraftingWorkKind`` for the claim, the
back-off and the cgroup join) with the negotiation swaps:

* its own queue (``SMD_NEGOTIATION_QUEUE_DIR``, written by the broker's
  ``negotiation_task_submit`` as ``<queue>/<task_id>.json``), task dirs
  ``<run_dir>/negotiation-tasks``, tick ``<run_dir>/negotiation-tick``, child pid
  ``<run_dir>/negotiation-child.pid``;
* the broker's NEGOTIATION verbs: ``negotiation_task_status`` (with no task id,
  the root view's ``month_cents``) and ``negotiation_task_record``;
* its child: ``tasks negotiate <task_dir>``, with the kind's state dir on the
  env and ``job.json`` stamped fresh before every run with the slug and the
  month's negotiation spend (the caps, statuses and the firm's authored
  negotiation design ride the broker's envelope);
* its wakes: ONE PER NEW OFFER. The broker turns each notice the task reported
  into a row with its own id (``negotiation_task_record`` answers with them),
  and each gets its own completion wake, "... for negotiation job <notice id>",
  so the skill's DELIVER mode sends exactly one email per offer through the
  verified binding. A notice's wake rides a terminal task dir of its own, so the
  daemon's at-most-once wake dispatch and its retention apply unchanged. A task
  that FAILED wakes once on its own id (the skill raises SMD's shortfall alert
  and tells the firm nothing); a delivered task with no new offer wakes nobody.

Memory: the child joins the DEMAND kind's memory cgroup and waits while any
other kind's child is live, so the Machine's caps do not grow by a slot.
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

from . import work_kinds, quiesce, spend, verdict as verdict_mod
from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError
from .child import as_the_child
from .daemon import Daemon
from document_deliverables.matter_file.papers import store as page_store_mod
from .proof import watch as proof_watch
from .skill_load import load_line
from .drafting_work_kind import DraftingWorkKind
from . import seat_layout

logger = logging.getLogger("tasks.negotiation")

QUEUE_ENV = "SMD_NEGOTIATION_QUEUE_DIR"
STATE_ENV = "TASKS_NEGOTIATION_STATE_DIR"
MEMORY_ENV = "SMD_NEGOTIATION_MEMORY_MAX_BYTES"
DEFAULT_MEMORY = 1024 * 1024 * 1024
SKILL = "negotiation-watch"
#: The demand cgroup's other children, declared
#: once as ``waits_for`` in operator/contracts/work-kinds.yaml (work-health reads it).
BUSY_PIDS = tuple(work_kinds.KIND_CHILD_PID[work_kind] for work_kind in work_kinds.KIND_WAITS_FOR["negotiation"])
BUSY_RETRY_SECONDS = 30.0
HEARTBEAT_SECONDS = 30.0
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


class NegotiationBroker:
    def __init__(self, client: BrokerClient) -> None:
        self.client = client

    def status(self, task_id: str) -> dict[str, Any] | None:
        return self.client._request({"action": "negotiation_task_status", "task_id": task_id}).get("job")

    def record(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self.client._request(
            {"action": "negotiation_task_record", "task_id": task_id, "state": state, "fields": fields}
        )

    def submit(self) -> dict[str, Any]:
        """The slot of now queued, as its cron's pre_run asks; a refusal is the broker's to give."""
        return self.client._request({"action": "negotiation_task_submit", "envelope": {"trigger": "scheduled"}})

    def recent(self) -> list[dict[str, Any]]:
        """The latest runs, newest first: each one's id, state and reason (one is open at a time)."""
        v = self.client._request({"action": "negotiation_task_status"}).get("jobs")
        if not isinstance(v, list):
            raise BrokerError("negotiation_task_status carried no list of runs")
        return v

    def month_cents(self, exclude_task_id: str) -> int:
        """This Pacific month's negotiation spend, the task itself left out
        (``exclude_job_id``): its child adds its own spend, so a resumed task
        is counted once, not twice."""
        v = self.client._request({"action": "negotiation_task_status", "exclude_task_id": exclude_task_id}).get(
            "month_cents"
        )
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise BrokerError("negotiation_task_status carried no month_cents; the task cannot be metered")
        return v

    def settings(self) -> dict[str, Any]:
        """The seat's negotiation settings from the broker's root view (the firm's mail domains, the
        authored design, the statuses watched): what a hold-and-check run with no task reads."""
        v = self.client._request({"action": "negotiation_task_status", "settings": True}).get("settings")
        if not isinstance(v, dict):
            raise BrokerError("negotiation_task_status carried no settings for this seat")
        return v


def negotiation_runner_cmd() -> list[str]:
    return as_the_child("negotiate")


def wake_task(task_id: str, outcome: str, stage: str = "") -> str:
    """Code-authored only: the id, the kind, the trigger, the outcome. Never a
    matter, a name or a figure; the notice row holds those."""
    lines = [
        f"Run the {SKILL} skill's DELIVER mode for negotiation task {task_id}.",
        load_line(SKILL),
        "Kind: negotiation.",
        "Trigger: scheduled.",
        f"Outcome: {outcome}.",
    ]
    if outcome == "failed":
        where = stage if re.fullmatch(r"[a-z0-9_]{1,24}", stage or "") else "the runner (no verdict)"
        lines.append(f"Reason: stopped at {where}.")
    return "\n".join(lines)


@dataclass
class NegotiationWorkKind(DraftingWorkKind):
    queue_dir: Path = field(default_factory=lambda: Path(seat_layout.NEGOTIATION_QUEUE))
    state_dir: str | None = None
    heartbeat_seconds: float = HEARTBEAT_SECONDS
    WORK_KIND = "negotiation"
    #: Not paused for a release: its runner keeps no Machine-stop checkpoint.
    DRAINS_FOR_RELEASE = False
    HEARTBEAT = "negotiation-heartbeat"
    LOGGER = "tasks.negotiation"
    DRAFTING_STEPS = False
    ONE_VERDICT = ("delivered", "failed")
    BUSY_RETRY_SECONDS = BUSY_RETRY_SECONDS
    BUSY_PIDS = BUSY_PIDS

    def _write_task(self, task_id: str) -> Path:
        jd = self.task_dir(task_id)
        env = both_names.read_json(jd / "envelope.json")
        doc = {
            **env,
            "task_id": task_id,
            "kind": "negotiation",
            "slug": self.customer_slug,
            "month_cents_used": self.broker.month_cents(task_id),
        }
        (jd / "data").mkdir(exist_ok=True)
        (jd / "job.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        self._chown_child(jd)
        return jd

    def _inputs_error(self) -> Exception | None:
        return None  # the negotiation kind of work loads no firm inputs before it runs

    def _work_kind_env(self, task_id: str) -> dict[str, str]:
        out = page_store_mod.child_env()
        if self.state_dir:
            out[STATE_ENV] = str(self.state_dir)
        return out

    def claim_next(self) -> str | None:
        self._later_slot_came()
        return super().claim_next()

    def _later_slot_came(self) -> None:
        """What a later slot's submit left the seat to do about a run the workspace took (the broker's reasons).
        One that gave way leaves nothing here: its queue copy set aside, what it had read removed, its task dir
        ended so the wipe takes it. One cut short while entering is finished (:meth:`_finish`), and so is any
        run whose row is delivered and whose write is not finished here: its emails are not all asked for yet.
        Each waits for the next tick while a confirm of it runs, and a finish while the seat holds
        (``workspace_write.held``): tried then, it would use up the slot's ask and wait afterwards for another slot."""
        from . import smd_stop, workspace_take, workspace_write
        from .negotiation import plan_budget
        from .negotiation.enter_apply import FINISH, GAVE_WAY

        for task_id in workspace_take.taken(self):
            st = self._daemon_state(task_id)
            try:
                row = self.broker.status(task_id) or {}
                gave_way = str(row.get("reason") or "").startswith(GAVE_WAY)
                if not gave_way and not quiesce.active(self) and smd_stop.read(self.task_dir(task_id)) is None:
                    if workspace_take.settled(self, task_id, row):
                        if row.get("state") == "failed":
                            plan_budget.forget(self, task_id)
                        continue  # nobody to tell, or its emails are too old to send and SMD is told instead
                cut = row.get("reason") == FINISH or row.get("state") == "delivered"
                if cut and workspace_write.busy(st) and not quiesce.active(self) and not workspace_write.held(self):
                    self._finish(task_id, slot_waits=row.get("reason") == FINISH)
                if not gave_way:
                    continue
                with workspace_take.not_writing(self, task_id):
                    smd_stop.set_aside_queue_copy(self, task_id, "it gave way to a later slot")
                    plan_budget.forget(self, task_id)
                    self._write_state(task_id, state="failed", reason=GAVE_WAY, finished_at=self.clock())
            except Exception as exc:  # noqa: BLE001 - whatever is wrong with this one, the rest are served
                logger.warning("negotiation run %s not closed yet: %s: %s", task_id, type(exc).__name__, exc)

    def _finish(self, task_id: str, *, slot_waits: bool) -> None:
        """The run's entry finished from its saved plan by the confirm's own writes, then the slot refused for it
        submitted again. Not finished, it stays as it was and the next slot asks again; one whose delivery is
        recorded already is tried again at the next tick, since only its emails are left; one the seat's
        hold stopped keeps the slot's ask, for the first tick after it."""
        from . import workspace_write
        from .negotiation.enter_apply import ENTERING
        from .negotiation.enter_by_workspace import WRITER

        if workspace_write.finish(self, task_id, WRITER):
            if slot_waits:
                got = self.broker.submit()
                logger.info(
                    "negotiation slot after %s: accepted=%s task=%s", task_id, got.get("accepted"), got.get("task_id")
                )
        elif not workspace_write.held(self) and (self.broker.status(task_id) or {}).get("state") == "running":
            self.broker.record(task_id, "running", {"reason": ENTERING})

    def _report(self, task_id: str, code: int, out: str) -> str:
        v = verdict_mod.one(self.task_dir(task_id), out, self.ONE_VERDICT)
        if v is None:
            v = {
                "verdict": "failed",
                "stage": None,
                "reason": f"no_verdict: the runner exited {code} without a verdict",
            }
        return report(self, task_id, v)

    def _notice_wake(self, notice_id: str) -> None:
        """A terminal task dir carrying only the notice's pending wake, written once: a repeated record of
        the same delivery (the workspace's confirm run again after a lost answer) answers with the same
        notice ids, and a wake already written (or already sent) is never written again."""
        if self._daemon_state(notice_id).get("notice"):
            return
        jd = self.task_dir(notice_id)
        jd.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._write_state(
            notice_id,
            state="delivered",
            notice=True,
            finished_at=self.clock(),
            wake={"pending": True, "attempts": 0, "task": wake_task(notice_id, "notice")},
        )


def report(work_kind: NegotiationWorkKind, task_id: str, v: dict[str, Any], run: dict[str, Any] | None = None) -> str:
    """One verdict recorded on the ledger, and its wakes: the kind's own report (``_report``) and the
    delivery from the firm's workspace (``negotiation/enter_by_workspace.py``, ``run`` its
    ``workrunner_delivery`` block) both come through here, so the firm is told the same way either way.

    ``delivered`` carries the counts and the notices (one completion wake per notice id the broker
    answers with: one email per notice); ``failed`` wakes once on the task's own id (SMD's shortfall
    alert; the firm is told nothing). Run again for the same delivery, the broker answers with the
    same notice ids (a delivered row is recorded once) and each wake is written once. The wakes are written
    BEFORE the task's own state says it ended: a report cut short anywhere is seen as unfinished and run again."""
    state = "delivered" if v["verdict"] == "delivered" else "failed"
    cents = spend.recorded_cents(work_kind.task_dir(task_id), work_kind.WORK_KIND, int(v.get("cents") or 0))
    fields: dict[str, Any] = {"stage": v.get("stage"), "cents": cents}
    for k in ("matters_total", "matters_seeded", "docs_read", "docs_failed"):
        fields[k] = int(v.get(k) or 0)
    fields["notices"] = [n for n in v.get("notices") or [] if isinstance(n, dict)] if state == "delivered" else []
    if v.get("reason"):
        fields["reason"] = str(v["reason"])[:500]
    fields.update(
        page_store_mod.task_fields(work_kind.task_dir(task_id))
    )  # the task's page-store counts, for its audit row
    state, fields = proof_watch.settle(work_kind, task_id, [v], state, fields)
    fields.setdefault("notices", [])
    if run is not None:
        fields["run"] = run
    notice_ids: list[str] = []
    try:
        answer = work_kind.broker.record(task_id, state, fields)
        notice_ids = [str(i) for i in answer.get("notice_ids") or [] if _ULID.match(str(i))]
    except BrokerError as exc:
        if run is not None:
            raise  # the workspace's confirm is run again; the daemon keeps nothing for it
        logger.error("could not record %s for %s: %s (the state file keeps it)", state, task_id, exc)
    for nid in notice_ids:
        work_kind._notice_wake(nid)
    ended: dict[str, Any] = {"state": state, "finished_at": work_kind.clock(), "reason": fields.get("reason")}
    if state == "failed":
        task = wake_task(task_id, "failed", str(v.get("stage") or ""))
        ended["wake"] = {"pending": True, "attempts": 0, "task": task}
    work_kind._write_state(task_id, **ended)
    return state


def build_work_kind(d: Daemon) -> NegotiationWorkKind | None:
    raw = os.environ.get(QUEUE_ENV, "").strip()
    if not raw:
        logger.info("no %s; the negotiation kind is not started", QUEUE_ENV)
        return None
    from .negotiation.state import state_dir as default_state_dir

    return NegotiationWorkKind(
        run_dir=d.run_dir,
        broker=NegotiationBroker(d.broker.client if hasattr(d.broker, "client") else d.broker),
        runner_cmd=negotiation_runner_cmd(),
        customer_slug=d.customer_slug,
        sticky_db=d.sticky_db,
        cgroup_root=d.cgroup_root,
        memory_max=int(os.environ.get(MEMORY_ENV) or DEFAULT_MEMORY),
        wipe_hours=d.wipe_hours,
        held_wipe_hours=d.held_wipe_hours,
        child_uid=d.child_uid,
        queue_dir=Path(raw),
        state_dir=os.environ.get(STATE_ENV) or str(default_state_dir()),
    )


def start_work_kind(d: Daemon, *, stop: Callable[[], bool], poll_seconds: float) -> threading.Thread | None:
    work_kind = build_work_kind(d)
    if work_kind is None:
        return None
    t = threading.Thread(target=work_kind.run_forever, args=(stop, poll_seconds), name="negotiation-kind", daemon=True)
    t.start()
    logger.info("negotiation kind up: queue=%s tasks=%s", work_kind.queue, work_kind.tasks)
    return t


__all__ = ["NegotiationBroker", "NegotiationWorkKind", "build_work_kind", "report", "start_work_kind", "wake_task"]
