"""The Record's two entries for a request the Document Deliverables System makes, written by the seat's own broker.

* ``TASK_STARTED``: the workspace claimed the request, once per row (:func:`started`, from ``handover_settle.claim``).
* ``TASK_FILED``: its documents are filed, each read back on its matter: one entry for each task they are for, with how
  many (:func:`filed`, from ``handover_return.deliver``). It says nothing of the reply, which REPLY_SENT and
  REPLY_FAILED record.

Each is written once the claim or the delivery is saved, so none is there without it. These two are for the firm to read:
whatever goes wrong with one is logged and it is left out, and nothing about it can stop or undo the request. What must be
on the Record before it counts, the save and the email, has its own entries.

ONE PIECE OF WORK, ONE START. A row that names the seat task it came from (``job_id``) has its start in the Record from
that task's own ledger, so none is written here. No ledger writes the filing of a handed-over request. A Routine has no
row here at all: its own ledger writes both.

Ids, codes and counts only (Law 15). ``owed_id`` ties the two; ``skill_name`` is the kind of work's, as on a seat
task's own entries, and is what the portal words the line by. A kind that is not one of the seat's has none.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from records_contract import both_names

from . import handover, smd_owed
from .audit_ledger import LedgerWriter
from .work_kinds import KIND_SKILL

logger = logging.getLogger(__name__)

STARTED = "TASK_STARTED"
FILED = "TASK_FILED"


def _env(row: Any) -> dict[str, Any]:
    from .handover_return import _envelope

    return _envelope(row["envelope_json"])


def _one(values: list[str]) -> str:
    """The value they all share, else ""."""
    return values[0] if len(set(values)) == 1 else ""


def _kind(row: Any, env: dict[str, Any], tasks: list[dict[str, Any]]) -> str:
    """The kind of work the tasks share: each one's own, else what the stopped task or the row's kind says; "" for
    several, or for one that is not the seat's."""
    of_row = str(env.get("kind") or smd_owed._LANE.get(both_names.heard(row["kind"]), ""))
    kind = _one([str(t["lane"] or of_row) for t in tasks])
    return kind if kind in KIND_SKILL else ""


def _write(db_path: str, action: str, row: Any, on: list[dict[str, Any]], env: dict[str, Any], **counts: Any) -> None:
    kind, matter = _kind(row, env, on), _one([str(t["matter_id"] or "") for t in on])
    entry = {
        "action_type": action,
        "actor": "workspace-broker",
        "actor_role": "broker",
        "skill_name": KIND_SKILL.get(kind),
        "matter_ref": matter if smd_owed._MATTER_ID.match(matter) else None,  # an id, never a name kept as one
        "metadata": json.dumps(
            {"owed_id": row["id"], "work_kind": kind, **counts}, sort_keys=True, separators=(",", ":")
        ),
    }
    LedgerWriter(db_path).append(entry)


def started(db_path: str, row: Any) -> None:
    """The claim's entry. ``row`` is as it was before the claim: nothing on one already claimed, or no longer open and
    the workspace's."""
    from .handover_return import _tasks

    if row is None or row["claimed_at"] or row["closed_at"] is not None or row["taker"] != handover.TAKER_WORKSPACE:
        return
    try:
        env = _env(row)
        if not env.get("job_id"):
            tasks = _tasks(db_path, env)
            _write(db_path, STARTED, row, tasks, env, tasks=len(tasks))
    except Exception:  # whatever went wrong, the claim stands
        logger.exception("handed_record: the start of %s was not written", row["id"])


def filed(db_path: str, row: Any, tasks: list[dict[str, Any]], files: list[dict[str, Any]]) -> None:
    """The delivery's documents: one entry for each task that has one. A file that names no task is the only one's, or,
    on a row from before files named theirs, the whole request's."""
    try:
        env = _env(row)
        by_id = {t["id"]: [t] for t in tasks}
        only = tasks[0]["id"] if len(tasks) == 1 else ""
        counts: dict[str, int] = {}
        for f in files:
            named = str(f.get("task") or "")
            task = named if named in by_id else only
            counts[task] = counts.get(task, 0) + 1
        for task, n in counts.items():
            _write(db_path, FILED, row, by_id.get(task, tasks), env, files=n, **({"task": task} if task else {}))
    except Exception:  # whatever went wrong, the delivery stands
        logger.exception("handed_record: the filing of %s was not written", row["id"])


__all__ = ["FILED", "STARTED", "filed", "started"]
