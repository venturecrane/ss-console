"""The drafting kind of work: the root daemon's third slot, for drafting tasks.

The chronology daemon with the demand kind's swaps made again. It imports no
demand kind code (``demand_work_kind.py`` is the model, owned by the demand kind of work);
the drafting CHILD imports demand's kind-agnostic stages, pinned by
``tests/test_drafting_demand_contract.py``.

* its own queue (``SMD_DRAFTING_QUEUE_DIR``, written by the broker's
  ``drafting_task_submit`` as ``<queue>/<task_id>.json``) and its own task dirs
  (``<run_dir>/drafting-tasks``);
* the broker's DRAFTING verbs (``drafting_task_status`` / ``drafting_task_record``
  / ``drafting_allowance``, root only, the same shapes as demand's);
* its child: ``tasks draft <task_dir>``, with the drafting firm inputs on the
  allow-listed env and ``job.json`` stamped fresh before every run with the
  seat's slug, the month's drafting spend and the tasks left this cycle. Not the
  records vendor's env: no drafting stage uses it;
* its wake: the ``document-drafter`` skill's DELIVER mode, carrying the task id,
  class, outcome, folder id, the read-back files by ROLE and size, and the
  count of caption discrepancies and of the record corrections the task made
  from the court's paper. Never a file name or a reason: those carry
  client text, and the DELIVER turn reads them from the ledger row.

Memory: the drafting child runs in the DEMAND kind's memory cgroup, under its
cap, and waits while a demand child runs, so the Machine's caps still sum to
the chronology's and the demand's (2.5 GB + 1 GB on a 4 GB Machine) rather
than adding a third.

Unusable drafting inputs (no ``drafting-firm.yaml`` on the seat, or a schema
miss) defer a task once; on the next attempt it is recorded ``failed``
(``config_missing``: our cause, resumable, SMD alerted) instead of looping
silently. A held or failed task pages SMD once before its wake
(``task_notes.tell``: one ``job_stopped`` page) and its requester is told
nothing (Captain, 2026-11-06): the DELIVER turn it wakes is refused its bind,
and its status read still raises SMD's shortfall alert. There is no re-run verb for drafting,
so nothing is seeded from a superseded task.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, ClassVar

from records_contract import both_names

from . import (
    child as child_mod,
    firm_wording,
    task_notes,
    library_setup_work_kind,
    request_additions,
    requeue,
    spend,
    verdict as verdict_mod,
)
from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError
from .drafting import firm_rules, layout_into_library, progress as progress_mod
from .drafting.forms import saved as form_saved
from .firm_inputs import pin_env
from document_deliverables.matter_file.papers import store as page_store_mod
from .library_edit import handoff as library_edit_handoff
from .proof import watch as proof_watch
from .skill_load import load_line
from .child import as_the_child
from .daemon import TERMINAL, Daemon, memory_cap_mode
from . import seat_layout

logger = logging.getLogger("tasks.drafting")

QUEUE_ENV = "SMD_DRAFTING_QUEUE_DIR"
INPUTS_ENV = "TASKS_DRAFTING_INPUTS"
MEMORY_ENV = "SMD_DRAFTING_MEMORY_MAX_BYTES"
DEFAULT_MEMORY = 1024 * 1024 * 1024
SKILL = "document-drafter"
#: The demand kind's memory cgroup and child pid file: drafting shares the
#: first and waits on the second (see the module docstring).
CGROUP = "demand"
DEMAND_CHILD_PID = "demand-child.pid"
DEMAND_BUSY_RETRY_SECONDS = 30.0
#: The record of ledger-path briefs SMD released (``drafting/review_first.py``),
#: one JSON line per filed release, under the run dir (never wiped with a task):
#: the count ``evidence.review_first`` is read against, stamped into job.json.
RELEASES = "drafting-ledger-releases.jsonl"
#: A released form interrogatory set's line names its class (``drafting/forms/lane_hook.FORM_SET``).
FORM_RELEASES = "form_interrogatories"


def _delivery_notes(data: Path) -> dict[str, Any]:
    """A delivery's reply notes beyond its files: a library edit handed off
    (``library_edit``). The exhibits carry no note: the firm hears nothing of
    them but the files filed, in no new words without the Captain's (review
    r32, 2026-12-02); SMD reads the rest from the task's own record."""
    out: dict[str, Any] = {}
    edit = library_edit_handoff.delivery_note(data)
    if edit is not None:
        out["library_edit"] = edit
    return out


def _uploads_started(path: Path) -> bool:
    """A revision's ``versions.json`` (``revise/versions.py``) records a new version sent."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(state, dict) and any(isinstance(r, dict) and r.get("sent") for r in state.values())


def releases(run_dir: Path, cls: str = "") -> list[str]:
    """The task ids of every released held task of ``cls`` that filed, once each:
    ``""`` a ledger brief (a line with no class), else the set type it names."""
    p = Path(run_dir) / RELEASES
    if not p.is_file():
        return []
    out: list[str] = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            row = both_names.fields(json.loads(ln))
            jid, kind = str(row.get("task_id") or ""), str(row.get("class") or "")
        except (ValueError, AttributeError):
            continue
        if jid and kind == cls and jid not in out:
            out.append(jid)
    return out


class DraftingBroker:
    """``status``/``record`` mapped onto the drafting verbs, plus the month's
    drafting spend and the tasks left this cycle."""

    def __init__(self, client: BrokerClient) -> None:
        self.client = client

    def status(self, task_id: str) -> dict[str, Any] | None:
        return self.client._request({"action": "drafting_task_status", "task_id": task_id}).get("job")

    def record(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self.client._request(
            {"action": "drafting_task_record", "task_id": task_id, "state": state, "fields": fields}
        )

    def month_state(self, exclude_task_id: str) -> tuple[int, int]:
        """(this Pacific month's drafting spend in cents, drafting tasks left this
        cycle), both with this task excluded. A missing field raises: the kind of work
        defers rather than run unmetered."""
        resp = self.client._request({"action": "drafting_allowance", "exclude_task_id": exclude_task_id})
        cents, remaining = resp.get("cents_used"), resp.get("remaining")
        for name, v in (("cents_used", cents), ("remaining", remaining)):
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                raise BrokerError(f"drafting_allowance carried no {name}; the task cannot be metered")
        return int(cents), int(remaining)  # type: ignore[arg-type]


def drafting_runner_cmd() -> list[str]:
    return as_the_child("draft")


@dataclass
class DraftingWorkKind(Daemon):
    queue_dir: Path = field(default_factory=lambda: Path(seat_layout.DRAFTING_QUEUE))
    inputs_dir: str | None = None
    WORK_KIND = "drafting"
    #: Checkpoints only between stages; the filing step (``drafting/run.py`` ``_file``) has none.
    DRAINS_FOR_RELEASE = True
    HEARTBEAT = "drafting-heartbeat"
    LOGGER = LOOP_LOGGER = "tasks.drafting"
    BACKS_OFF = True
    TASK_WORD = "drafting"
    HELD_RESUME_REFUSED = "resume of held drafting task %s refused: a held task is final; ask again"
    #: The warning the first deferral on unusable firm inputs logs (task id, error).
    INPUTS_DEFERRED = "drafting inputs not usable yet, deferring %s once: %s"
    #: How long a task that found another kind's child running waits.
    BUSY_RETRY_SECONDS = DEMAND_BUSY_RETRY_SECONDS
    #: The child pid files a task does not START while one is live (``_busy``).
    BUSY_PIDS: ClassVar[tuple[str, ...]] = ()
    #: The drafting kind's own steps around its child: a library setup task
    #: handed to ``library_setup_work_kind`` first, the firm rule and wording alerts
    #: before the child, the repair, layout and refusal alerts after it, and the
    #: library changes once it ended. The kinds of work built on this one have none.
    DRAFTING_STEPS = True

    #: The progress note last sent per task (``drafting/progress.py``).
    progress_sent: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def queue(self) -> Path:
        return self.queue_dir

    def heartbeat(self, *, running: str | None) -> None:
        """The beat, and while a drafting child runs, its stage and pull
        progress noted on its ledger row (``drafting/progress.py``)."""
        super().heartbeat(running=running)
        if running and self.DRAFTING_STEPS:
            progress_mod.report(self, running, self.progress_sent, self.clock)

    def _note_paused(self, task_id: str) -> None:
        """A release paused the task: one progress note (an internal
        ``DRAFTING_TASK_PROGRESS`` row, never shown to the firm), so the triage
        measures the pause from its start; the resume records ``running``."""
        progress_mod.paused(self, task_id, self.progress_sent, self.clock)

    # -- one task (the host runs it: ``Daemon.run_job``) ---------------------------
    def _write_task(self, task_id: str) -> Path:
        jd = self.task_dir(task_id)
        env = both_names.read_json(jd / "envelope.json")
        cents, remaining = self.broker.month_state(task_id)
        doc = {
            **env,
            "task_id": task_id,
            "kind": "drafting",
            "slug": self.customer_slug,
            "month_cents_used": cents,
            "allowance_remaining": remaining,
            "ledger_releases": len(releases(self.run_dir)),
        }
        forms = len(releases(self.run_dir, FORM_RELEASES))
        if forms:  # absent counts as none released (``drafting/task.py``); a seat with none writes what it always did
            doc["form_releases"] = forms
        (jd / "data").mkdir(exist_ok=True)
        prior = (env.get("revise") or {}).get("prior_task_id") if isinstance(env.get("revise"), dict) else None
        if prior:
            form_saved.hand_to(self.run_dir, str(prior), jd / "data")  # a form set's saved values (forms/saved.py)
            units = env["revise"].get("units") or []  # a set revision: every prior task's served sets
            form_saved.hand_all(self.run_dir, [str(u.get("prior_task_id")) for u in units], jd / "data")
        (jd / "job.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        self._chown_child(jd)
        return jd

    def child_verb(self, env: dict[str, Any]) -> str | None:
        """A library setup task runs its own child (``library_setup_work_kind.child_cmd``)."""
        verb = super().child_verb(env)
        return (
            library_setup_work_kind.CHILD
            if verb is not None and env.get("kind") == library_setup_work_kind.KIND
            else verb
        )

    def _before_start(self, task_id: str) -> str | None:
        if self.DRAFTING_STEPS and library_setup_work_kind.is_setup(self, task_id):
            return library_setup_work_kind.run(self, task_id)
        return self._gate(task_id)

    def _gate(self, task_id: str) -> str | None:
        """Unusable firm inputs defer a task once, then fail it (``config_missing``,
        ``_fail_unconfigured``); a task waits while another kind's child it
        yields to is running (``waiting``, retried after ``BUSY_RETRY_SECONDS``)."""
        exc = self._inputs_error()
        if exc is not None:
            if not self._daemon_state(task_id).get("config_deferred"):
                self._log.warning(self.INPUTS_DEFERRED, task_id, exc)
                self._write_state(task_id, config_deferred=True)
                return "deferred"
            return self._fail_unconfigured(task_id, exc)
        if self._waits(task_id):
            self._write_state(task_id, retry_after=self.clock() + self.BUSY_RETRY_SECONDS)
            return "waiting"
        return None

    def _inputs_error(self) -> Exception | None:
        """The firm inputs' load error, or None when they load."""
        from .drafting import firm as drafting_firm

        try:
            drafting_firm.load(self.inputs_dir)
        except drafting_firm.DraftingConfigError as exc:
            return exc
        return None

    def _busy(self) -> bool:
        """The drafting child waits while a demand child runs (it shares that
        cgroup); the kinds of work built on this one wait on any of ``BUSY_PIDS`` live."""
        if self.DRAFTING_STEPS:
            return (self.run_dir / DEMAND_CHILD_PID).is_file()
        return any(child_mod.live(self.run_dir / p) for p in self.BUSY_PIDS)

    def _waits(self, task_id: str) -> bool:
        return self._busy()

    def _before_child(self, task_id: str) -> None:
        if self.DRAFTING_STEPS:
            firm_rules.alert_unusable(self, task_id)
            firm_wording.alert_unusable(self, task_id)

    def _work_kind_env(self, task_id: str) -> dict[str, str]:
        out: dict[str, str] = page_store_mod.child_env()
        if os.environ.get(firm_rules.PINS_ENV):
            out[firm_rules.PINS_ENV] = os.environ[firm_rules.PINS_ENV]
        if self.inputs_dir:
            out[INPUTS_ENV] = str(pin_env(self.inputs_dir))
        return out

    def _after_child(self, task_id: str) -> None:
        if self.DRAFTING_STEPS:
            firm_rules.alert_refused(self, task_id)
            layout_into_library.alert_unplaced(self, task_id)  # a rule the ledger could not place (piece 5)

    def _after_ending(self, task_id: str) -> None:
        if self.DRAFTING_STEPS:
            library_edit_handoff.hand_over(self, task_id)  # a firm's own save of its library file (piece 4)
            layout_into_library.hand_over(self, task_id)  # a layout rule written into the library file (piece 5)

    def _fail_unconfigured(self, task_id: str, exc: Exception) -> str:
        """Our cause, said once: the seat has no usable drafting inputs. Failed
        (resumable once the inputs are staged) so SMD's alert fires, instead of
        a task that defers every hour and tells no one."""
        first = str(exc).split(";")[0][:300]
        reason = f"config_missing: the drafting firm inputs are not usable on this seat: {first}"
        cents = spend.recorded_cents(self.task_dir(task_id), self.WORK_KIND, 0)
        try:
            self.broker.record(task_id, "running", {})
            self.broker.record(
                task_id, "failed", {"cents": cents, "reason": reason, "caption_discrepancies": [], "markers": []}
            )
        except BrokerError as err:
            logger.error("could not record config_missing for %s: %s", task_id, err)
            return "deferred"
        self._write_state(task_id, state="failed", finished_at=self.clock(), reason=reason)
        task_notes.tell(self, task_id, why="the task ended failed")
        task = self._compose_wake(task_id, "failed", {"cents": cents, "files": []}, stage="config")
        self._write_state(task_id, wake={"pending": True, "attempts": 0, "task": task})
        return "failed"

    def _cgroup_preexec(self) -> Callable[[], None] | None:
        """The DEMAND kind's memory cgroup, so the caps do not add a third
        gigabyte (the demand kind of work sets its limit; this joins it, creating it at
        the same limit only when the demand kind of work has not yet)."""
        mode = memory_cap_mode(self.cgroup_root)
        if mode == "none":
            return None
        if mode == "cgroup2":
            cg, limit_file = self.cgroup_root / CGROUP, self.cgroup_root / CGROUP / "memory.max"
        else:
            cg = self.cgroup_root / "memory" / CGROUP
            limit_file = cg / "memory.limit_in_bytes"
        try:
            if not cg.is_dir():
                cg.mkdir(exist_ok=True)
                limit_file.write_text(str(self.memory_max))
        except OSError as exc:
            logger.error("cgroup setup failed (%s); running uncapped", exc)
            return None

        def preexec() -> None:
            (cg / "cgroup.procs").write_text(str(os.getpid()))

        return preexec

    def _requeue_killed(self, task_id: str, code: int) -> bool:
        """A runner killed by a signal no stop explains, with no verdict, runs
        again after a delay, a bounded number of times (``requeue.py``), and
        resumes past every stage it finished (2026-11-04/05: two mediation
        briefs killed with -15 ended ``no_verdict`` and stopped for a person
        when nothing about the request or the file was wrong). Never in a
        proof run."""
        if proof_watch.in_proof_run(self):
            return False
        fields: dict[str, Any] = {"reason": verdict_mod.lost(code)}
        cents = spend.recorded_cents(self.task_dir(task_id), self.WORK_KIND, 0)
        if cents:
            fields["cents"] = cents
        return requeue.maybe_requeue(self, task_id, [], "failed", fields, None)

    def _no_verdict(self, task_id: str, code: int) -> dict[str, Any]:
        """The failed verdict of a runner that ended without one, naming the
        retries a kill already had (``_requeue_killed``)."""
        v: dict[str, Any] = {"reason": f"no_verdict: the runner exited {code} without a verdict", "stage": None}
        tries = int(self._daemon_state(task_id).get("infra_requeues") or 0) if code < 0 else 0
        if tries:
            v["reason"] += f" ({requeue.note(None, 'killed')}, {tries} time(s))"
        return v

    def _report(self, task_id: str, code: int, out: str) -> str:
        outcomes = verdict_mod.read(self.task_dir(task_id), out)
        v = outcomes[0] if outcomes and isinstance(outcomes[0], dict) else None
        if v is None:
            if code < 0 and self._requeue_killed(task_id, code):
                return "requeued"
            state, v = "failed", self._no_verdict(task_id, code)
        else:
            state = {"delivered": "delivered", "held": "held"}.get(str(v.get("outcome")), "failed")
        cents = spend.recorded_cents(
            self.task_dir(task_id), self.WORK_KIND, int(round(float(v.get("dollars") or 0) * 100))
        )
        fields: dict[str, Any] = {
            "cents": cents,
            "caption_discrepancies": list(v.get("caption_discrepancies") or []),
            "caption_corrections": list(v.get("caption_corrections") or []),
            "markers": list(v.get("markers") or []),
        }
        if v.get("caption_restore_incomplete"):
            # A record correction that could not be fully put back: SMD must look.
            logger.error("drafting task %s left a caption correction not fully put back", task_id)
        if v.get("reason"):
            fields["reason"] = str(v["reason"])[:500]
        kind = str(v.get("smd_released_class") or "")
        if state == "delivered" and v.get("smd_released") and task_id not in releases(self.run_dir, kind):
            # A held task SMD released has filed: it counts toward its class's review_first.
            row = {"task_id": task_id, "at": self.clock(), **({"class": kind} if kind else {})}
            with (Path(self.run_dir) / RELEASES).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(both_names.stored(row)) + "\n")
        if state == "delivered":
            form_saved.keep(self.run_dir, task_id, self.task_dir(task_id) / "data")  # what a change revises
            fields["folder_id"] = str(v.get("folder_id") or "")
            fields["delivery"] = {"files": list(v.get("files") or []), "cents": cents}
            if v.get("served_sets"):
                # A response task's served sets, filed or being prepared by us (drafting/served.py).
                fields["delivery"]["served_sets"] = list(v["served_sets"])
            for key in ("set_lines", "sets_left"):
                # A propounded revision's one line per set, changed or left (revise/propounded_run.py).
                got = (v.get("proof") or {}).get(key)
                if isinstance(got, list) and got:
                    fields["delivery"][key] = [str(x) for x in got]
            fields["delivery"].update(_delivery_notes(self.task_dir(task_id) / "data"))
        if state != "delivered" and _uploads_started(self.task_dir(task_id) / "data" / "versions.json"):
            # A revision that ended after sending a new version: the broker never
            # starts the same email again (it is resumed), ``drafting_ledger.uploads_started``.
            fields["delivery"] = {"uploads_started": True}
        fields.update(
            page_store_mod.task_fields(self.task_dir(task_id))
        )  # the task's page-store counts, for its audit row
        if self.DRAFTING_STEPS:
            # Its stage timings and expected finish outlive the run dir (``drafting/progress.py``).
            fields.update(progress_mod.final_fields(self.task_dir(task_id)))
        state, fields = proof_watch.settle(self, task_id, outcomes or [v], state, fields)
        try:
            self.broker.record(task_id, state, fields)
        except BrokerError as exc:
            logger.error("could not record %s for %s: %s (the state file keeps it)", state, task_id, exc)
        self._write_state(task_id, state=state, finished_at=self.clock(), reason=fields.get("reason"))
        if state != "delivered":
            # A held or failed task pages SMD; the firm is told nothing
            # (task_notes, Captain 2026-11-06).
            task_notes.tell(self, task_id, why=f"the task ended {state}")
        elif v.get("served_sets"):
            # A response task's sets SMD still owes: paged, and listed by work
            # health until SMD records each (drafting/deliver_by_smd.py --set).
            task_notes.tell_owed(self, task_id, v["served_sets"])
        task = self._compose_wake(task_id, state, {**fields, "files": v.get("files") or []}, stage=v.get("stage"))
        self._write_state(task_id, wake={"pending": True, "attempts": 0, "task": task})
        return state

    def _compose_wake(self, task_id: str, state: str, fields: dict[str, Any], *, stage: str | None = None) -> str:
        """Only code- and broker-authored text rides the unfenced wake: never a
        file name, never the runner's free-text reason."""
        env: dict[str, Any] = {}
        try:
            env = both_names.read_json(self.task_dir(task_id) / "envelope.json")
        except (OSError, ValueError):
            pass
        files = (
            "; ".join(f"{f.get('role') or 'file'} ({f.get('size')} bytes)" for f in fields.get("files") or []) or "none"
        )
        cls = str(env.get("document_class") or "")
        lines = [
            f"Run the {SKILL} skill's DELIVER mode for drafting task {task_id}.",
            load_line(SKILL),
            "Kind: drafting.",
            f"Document class: {cls if re.fullmatch(r'[a-z_]{1,40}', cls) else 'unknown'}.",
            f"Outcome: {state}.",
            f"Spend cents: {int(fields.get('cents') or 0)}.",
            f"Matter number: {env.get('matter_number', '')}.",
            f"Folder id: {fields.get('folder_id') or 'none'}.",
            f"Files: {files}.",
            f"Requested by: {env.get('requester') or ''}.",
            f"Caption discrepancies: {len(fields.get('caption_discrepancies') or [])}.",
            f"Caption corrections: {len(fields.get('caption_corrections') or [])}.",
        ]
        if isinstance(env.get("revise"), dict):
            # Code-authored: the broker decided this task revises a filed draft.
            lines.append("Mode: revision (new versions of the filed files, in place).")
        if fields.get("delivered_by") == "smd":
            # A hand delivery (deliver_by_smd): none of the kind's checks ran on these files, so
            # the reply claims a firm-rules check only when the record says one ran
            # (2026-11-24: "checked against all of your firm rules", untrue).
            ran = fields.get("firm_rules_checked") is True
            lines += ["Delivered by: SMD, by hand.", f"Firm rules check: {'run' if ran else 'not run'}."]
        if state != "delivered":
            lines.append(f"Reason: stopped at {stage or 'the runner (no verdict)'}.")
        return "\n".join(lines)

    def poll_requests(self) -> None:
        request_additions.take(self)


def build_work_kind(d: Daemon) -> DraftingWorkKind | None:
    """The kind of work beside a built chronology daemon, or None when this seat has no
    drafting queue (an image whose entrypoint predates the kind of work)."""
    raw = os.environ.get(QUEUE_ENV, "").strip()
    if not raw:
        logger.info("no %s; the drafting kind is not started", QUEUE_ENV)
        return None
    return DraftingWorkKind(
        run_dir=d.run_dir,
        broker=DraftingBroker(d.broker.client if isinstance(d.broker, DraftingBroker) else d.broker),
        runner_cmd=drafting_runner_cmd(),
        customer_slug=d.customer_slug,
        sticky_db=d.sticky_db,
        cgroup_root=d.cgroup_root,
        memory_max=int(os.environ.get(MEMORY_ENV) or DEFAULT_MEMORY),
        wipe_hours=d.wipe_hours,
        held_wipe_hours=d.held_wipe_hours,
        child_uid=d.child_uid,
        queue_dir=Path(raw),
        inputs_dir=os.environ.get(INPUTS_ENV) or None,
    )


def start_work_kind(d: Daemon, *, stop: Callable[[], bool], poll_seconds: float) -> threading.Thread | None:
    work_kind = build_work_kind(d)
    if work_kind is None:
        return None
    t = threading.Thread(target=work_kind.run_forever, args=(stop, poll_seconds), name="drafting-kind", daemon=True)
    t.start()
    logger.info("drafting kind up: queue=%s tasks=%s", work_kind.queue, work_kind.tasks)
    return t


__all__ = ["DraftingBroker", "DraftingWorkKind", "TERMINAL", "build_work_kind", "start_work_kind"]
