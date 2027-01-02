"""The drafting kind's second kind of task: "set up our ..." (``library_setup/``).

WHY INSIDE THE DRAFTING WORK_KIND. It already runs as the tasks uid with the case
system's client and the library interface, has a queue, a heartbeat, request
cards and a DELIVER wake. A kind of work of its own would need all of those again. A
setup envelope says ``"kind": "library_setup"``; ``DraftingWorkKind.run_job`` hands
it here before anything a drafting task needs (the drafting firm inputs, the
demand child's wait, the allowance read).

WHAT IS DIFFERENT FROM A DRAFT:

* The child is ``tasks library-setup``: no model, no spend, no file filed. Its
  row's cents stay 0.
* Its verdict is recorded as the task's state directly. A draft's
  ``proof/watch.settle`` (the filed files' read-back) does not apply: nothing
  is filed.
* ``observed`` (the switch is off): recorded, no wake, nothing sent. The
  broker never replies on an observed row (it is not a replyable state).
* ``delivered`` (live): the document-drafter DELIVER wake, marked
  ``Mode: library setup``; the reply is the broker's words from the row.
* ``filed`` (an administrator's choice, ``mode: accept``): the made file is in
  the firm's library; ``library_setup_handoff`` hands it to the root writer and
  records what the writer answered.
* ``held`` / ``failed``: SMD is paged (``task_notes.tell``) and the firm is told
  nothing, as for every drafting stop.

Only code-authored text rides the wake: ids, the kind, codes. Never a name.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import task_notes, library_setup_handoff, verdict as verdict_mod
from .child import run_child
from .daemon import CHILD_ENV_PASS
from .firm_inputs import pin_env
from .skill_load import load_line

logger = logging.getLogger("tasks.drafting")

KIND = "library_setup"
SKILL = "document-drafter"
CHILD = "library-setup"
INPUTS_ENV = "TASKS_DRAFTING_INPUTS"
#: What a verdict may record, and the ledger state each is.
STATES = {"observed": "observed", "delivered": "delivered", "held": "held"}
_FIELDS = (
    "setup_outcome",
    "hold",
    "counts",
    "candidates",
    "dropped_files",
    "chart_donors",
    "chart_source",
    "attorney_key",
    "attorney_name",
    "unusable",
    # "set up the document library": one entry per kind (``library_setup/task.py``)
    "kinds",
    "found",
    "current",
    "pointed",
    "contract",
)


def envelope(work_kind: Any, task_id: str) -> dict[str, Any]:
    try:
        env = both_names.read_json(work_kind.task_dir(task_id) / "envelope.json")
    except (OSError, ValueError):
        return {}
    return env if isinstance(env, dict) else {}


def is_setup(work_kind: Any, task_id: str) -> bool:
    return envelope(work_kind, task_id).get("kind") == KIND


def child_cmd(runner_cmd: list[str]) -> list[str]:
    """The kind's runner command with ``draft`` swapped for ``library-setup``."""
    return [*runner_cmd[:-1], CHILD] if runner_cmd and runner_cmd[-1] == "draft" else [*runner_cmd, CHILD]


def _write_task(work_kind: Any, task_id: str) -> Path:
    jd = work_kind.task_dir(task_id)
    doc = {**envelope(work_kind, task_id), "task_id": task_id, "slug": work_kind.customer_slug}
    (jd / "job.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    work_kind._chown_child(jd)
    return jd


def fields_of(v: dict[str, Any]) -> dict[str, Any]:
    """What the row records from a verdict: the report and, for a hold, its reason."""
    report = {k: v[k] for k in _FIELDS if k in v}
    out: dict[str, Any] = {"cents": 0, "report": report}
    if v.get("reason"):
        out["reason"] = str(v["reason"])[:500]
    return out


def compose_wake(task_id: str, env: dict[str, Any]) -> str:
    cls = str(env.get("setup_kind") or "")
    return "\n".join(
        [
            f"Run the {SKILL} skill's DELIVER mode for drafting task {task_id}.",
            load_line(SKILL),
            "Kind: drafting.",
            f"Document class: {cls if re.fullmatch(r'[a-z_]{1,40}', cls) else 'unknown'}.",
            "Outcome: delivered.",
            "Spend cents: 0.",
            f"Matter number: {env.get('library_matter_number', '')}.",
            "Folder id: none.",
            "Files: none.",
            f"Requested by: {env.get('requester') or ''}.",
            "Caption discrepancies: 0.",
            "Caption corrections: 0.",
            "Mode: library setup (nothing was filed; the reply is the task record's own words).",
        ]
    )


def _child(work_kind: Any, task_id: str, jd: Path) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k in CHILD_ENV_PASS}
    env.update(work_kind.child_env, TASKS_DAEMON_TASK_ID=str(task_id))
    if work_kind.inputs_dir:
        env[INPUTS_ENV] = str(pin_env(work_kind.inputs_dir))
    env.setdefault("TASKS_SEAT", "client")
    env.setdefault("PATH", "/usr/bin:/bin")
    env.setdefault("HOME", str(jd))
    verdict_mod.clear(jd)
    with (jd / "daemon.log").open("a", encoding="utf-8") as log:
        return run_child(
            work_kind,
            task_id,
            [*child_cmd(work_kind.runner_cmd), str(jd)],
            cwd=jd,
            env=env,
            log=log,
            pidfile=work_kind.run_dir / "drafting-child.pid",
            preexec=None,
        )


def run(work_kind: Any, task_id: str) -> str:
    """One setup task to a recorded state. Returns the state, or ``deferred``."""
    from document_deliverables.seat.wire.broker_client import BrokerError

    try:
        jd = _write_task(work_kind, task_id)
        work_kind.broker.record(task_id, "running", {})
    except BrokerError as exc:
        logger.warning("broker not ready for library setup %s, deferring: %s", task_id, exc)
        return "deferred"
    code, out = _child(work_kind, task_id, jd)
    work_kind.tasks_run += 1
    outcomes = verdict_mod.read(jd, out)
    v = outcomes[0] if outcomes and isinstance(outcomes[0], dict) else None
    if v is not None and v.get("outcome") == "filed":
        state, fields = library_setup_handoff.hand_over(work_kind, task_id, jd, v)
    elif v is None or str(v.get("outcome")) not in STATES:
        state, fields = "failed", {"cents": 0, "reason": f"no_verdict: the runner exited {code} without a verdict"}
    else:
        state, fields = STATES[str(v["outcome"])], fields_of(v)
    try:
        work_kind.broker.record(task_id, state, fields)
    except BrokerError as exc:
        logger.error("could not record %s for library setup %s: %s", state, task_id, exc)
    work_kind._write_state(task_id, state=state, finished_at=work_kind.clock(), reason=fields.get("reason"))
    if state in ("held", "failed"):
        task_notes.tell(work_kind, task_id, why=f"the library setup task ended {state}")
    elif state == "delivered":
        work_kind._write_state(
            task_id, wake={"pending": True, "attempts": 0, "task": compose_wake(task_id, envelope(work_kind, task_id))}
        )
    return state


__all__ = ["KIND", "child_cmd", "compose_wake", "envelope", "fields_of", "is_setup", "run"]
