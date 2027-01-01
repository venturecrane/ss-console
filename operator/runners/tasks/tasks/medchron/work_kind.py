"""The chronology kind of work: a kind of the task runner like the others, with no run of its own.

Until 2026-11-04 this kind of work WAS the runner's base class (``daemon.Daemon``), so
the runner core imported the chronology's firm config, coverage, allowance and
update modules, and every other kind of work inherited them. It is a subclass now, and
the core imports no kind of work (``tests/test_runner_core_imports_no_work_kind.py``).

Since 2026-12-12 it starts no child: the firm's workspace makes every
chronology (packs/law_ca/chronology) and the seat's own run (``tasks run``, its
stages and gates) is removed. The kind of work never admits a task (``RUNS_ON_SEAT``
false, ``work_kind_proof.admits``): each waits under ``task_for_workspace: <key>`` until
the workspace takes it (``workspace_task.py``) and delivers it
(``deliver_by_smd.py``, which builds this kind of work to record the delivery and
compose its wake).

What is the chronology's own, and lives here:

* its deliver wake: the ``medical-chronology-maintainer`` skill's DELIVER mode
  (``_compose_wake``).

Its on-disk names are UNCHANGED from when it was the base class: the queue is
``<run_dir>/queue``, the task dirs ``<run_dir>/jobs``, the beat
``heartbeat.json`` and the tick ``tick``. Held tasks and the seat self-test read
them; a later volume release renames them (ADR 0103).
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from typing import Any, Callable

from records_contract import both_names

from .. import daemon as daemon_mod, workspace_take
from ..daemon import Daemon
from ..proof import holds as proof_holds
from ..skill_load import load_line
from . import allowance as allowance_mod

logger = logging.getLogger("tasks.daemon")


def wake_folder_lines(state: str, fields: dict[str, Any]) -> list[str]:
    """The DELIVER wake's folder line. A joint matter delivered one chronology
    per client, each in its own folder, and the wake names every one (ids
    only; the deliver turn reads each folder's name)."""
    folders = [str(f) for f in (fields.get("delivery") or {}).get("folders") or []]
    if state == "delivered" and len(folders) > 1:
        return [f"Delivered folder ids (one chronology per client, {len(folders)} clients): {', '.join(folders)}."]
    if fields.get("folder_id"):
        return [f"Delivered folder id: {fields['folder_id']}."]
    return []


#: The chronology's own memory cap (``tasks/work_kind_memory.py``, ``machine.lane_memory_mb.medchron``). No
#: child runs under it since 2026-12-12; kept so the authored cap and its seat check read as before.
MEMORY_MAX_ENV = "SMD_MEDCHRON_MEMORY_MAX_BYTES"
SKILL = "medical-chronology-maintainer"


@dataclass
class MedchronWorkKind(Daemon):
    #: Explicit firm-config path; None resolves the env/default the seat uses (``allowance.py``).
    firm_config: str | None = None
    WORK_KIND = "medchron"
    #: No child: every task waits for the firm's workspace (``work_kind_proof.admits``).
    RUNS_ON_SEAT = False
    #: Every record carries a run block (``run_record.py``, ``bin/work-health.py --runs``).
    RUN_RECORD = True
    #: Whether a delivery's proof landed (``proof/watch._record_proven``).
    proof_recorded: bool | None = None
    HEARTBEAT = "heartbeat"
    TICK = "tick"

    def claim_next(self) -> str | None:
        workspace_take.finish_ended(self)
        return super().claim_next()

    def finish_taken(self, task_id: str, row: dict[str, Any]) -> None:
        from . import deliver_by_smd

        deliver_by_smd.finish(self, task_id, row)

    # -- the deliver wake (ss#2616) --------------------------------------------
    def _compose_wake(self, task_id: str, state: str, fields: dict[str, Any], *, stage: str | None = None) -> str:
        """The handoff task text. Only broker/envelope-authored fields ride it
        (requester, ref, matter number, counts, folder id) — never a file name,
        a client name, or a DOB: the deliver turn reads the folder itself, so
        no tenant-authored string reaches the unfenced wake prompt.

        A hold or failure names WHERE it stopped, never why: `stage` is a DAG
        stage name (code-authored vocabulary), whereas the runner's `reason` is
        free text that quotes matter file names and folder names (a decision
        hold lists the files it could not place). The ledger row and the
        console keep the full reason for a person reading their own tenant."""
        env: dict[str, Any] = {}
        try:
            env = both_names.read_json(self.task_dir(task_id) / "envelope.json")
        except (OSError, ValueError):
            pass
        matter_no = (env.get("matter") or {}).get("number", "")
        # Code-authored: an update INTO the delivered chronology says so.
        upd = ["Request: update into the delivered chronology."] if isinstance(env.get("update"), dict) else []
        lines = [
            f"Run the {SKILL} skill's DELIVER mode for chronology task {task_id}.",
            load_line(SKILL),
            f"Outcome: {state}. Matter number: {matter_no}.",
            # SMD's redo: the seat sends its one-sentence reply in code
            # (hermes-smd-reply ``turn_sources.WAKE_REDO``).
            *(["Redo: yes."] if env.get("redo_of") else []),
            f"Documents: {fields.get('documents', 0)}; pages: {fields.get('pages', 0)}; "
            f"spend cents: {fields.get('cents', 0)}.",
            *upd,
        ]
        lines.extend(wake_folder_lines(state, fields))
        lines.extend(allowance_mod.credit_wake_lines(getattr(self, "broker", None), task_id, state, fields))
        if state != "delivered":
            lines.append(f"Held at: {stage or 'runner (no verdict)'}.")
        if state == "held":  # the firm-safe token the skill words; the reason stays SMD's
            lines.append(proof_holds.wake_line(self.WORK_KIND, fields.get("reason")))
        requester = env.get("requested_by") or ""
        ref = env.get("request_ref") or ""
        none_note = "(none - a rehearsal submission; report in the memo, create no task, send nothing)"
        lines.append(f"Requester: {requester or none_note}.")
        if ref:
            lines.append(f"Request ref: {ref}.")
        return "\n".join(lines)


def build_work_kind(d: Daemon) -> MedchronWorkKind:
    """The chronology kind of work on the seat's shared settings (``daemon.build``)."""
    return MedchronWorkKind(
        run_dir=d.run_dir,
        broker=d.broker,
        runner_cmd=[],
        customer_slug=d.customer_slug,
        sticky_db=d.sticky_db,
        cgroup_root=d.cgroup_root,
        memory_max=int(os.environ.get(MEMORY_MAX_ENV) or daemon_mod.DEFAULT_MEMORY_MAX),
        wipe_hours=d.wipe_hours,
        held_wipe_hours=d.held_wipe_hours,
        child_uid=d.child_uid,
        started_at=d.started_at,
        gate_url=d.gate_url,
        wake_secret=d.wake_secret,
    )


def build() -> MedchronWorkKind:
    """The chronology kind of work as the seat runs it, for the chronology's own CLIs
    (``allowance``, the ``*_decide`` tools, the backfills, deliver-by-SMD)."""
    return build_work_kind(daemon_mod.build())


def start_work_kind(d: Daemon, *, stop: Callable[[], bool], poll_seconds: float) -> threading.Thread:
    work_kind = build_work_kind(d)
    t = threading.Thread(target=work_kind.run_forever, args=(stop, poll_seconds), name="medchron-kind", daemon=True)
    t.start()
    logger.info("medchron kind up: queue=%s tasks=%s", work_kind.queue, work_kind.tasks)
    return t


__all__ = ["MEMORY_MAX_ENV", "SKILL", "MedchronWorkKind", "build", "build_work_kind", "start_work_kind"]
