"""A chronology the firm's workspace took, on the ledger (2026-12-07).

The seat's job runner takes a waiting chronology for the firm's workspace
(``jobs.medchron.workspace_job take``): the row moves ``submitted -> running`` with
a reason that starts ``workrunner``, which is how the ops machine's pickup and
every reader tell a workspace job from one the seat's own route runs. When the
workspace gives it back (``release``), the row goes ``running -> submitted``
with its lane_unproven waiting note, as it stood before the take.

That one move is off the chronology's table of moves (``_ALLOWED_NEXT``), and
it stays illegal, word for word, for any row the workspace did not take: the
old route's running row carries no ``workrunner`` reason. Codes and states
only; nothing here reads a document.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

# The rule every lane shares lives in ``lane_take``; these names are its, kept here
# for the chronology's readers.
from .lane_take import DEBIT_NOW as DEBIT_NOW
from .lane_take import WAITING_PREFIX as WAITING_PREFIX
from .lane_take import WORKRUNNER_PREFIX as WORKRUNNER_PREFIX
from .lane_take import debit_now as debit_now
from .lane_take import guard_release, release_table

#: A taken job waiting on SMD's approval of pages past the allowance: still ``running``
#: (``jobs.medchron.allowance.WORKSPACE_WAITING``).
WORKSPACE_WAITING = "workrunner: waiting on page allowance approval"
#: The chronology's release edge (``lane_take.release_table``).
RELEASE_EDGE = ("running", "submitted")
#: The release's own audit row. Never MEDCHRON_JOB_SUBMITTED: that is the job's submission, and a
#: second one with no request on it blanked the job's request in the hourly miss collector
#: (``bin/lib/miss_derive.py``) and showed the firm a second "Started" line.
RELEASED_AUDIT_TYPE = "MEDCHRON_JOB_RELEASED"


#: A note on a chronology the workspace runs (its cost so far, a wait on SMD's approval of pages past
#: the allowance, that approval): not a new start. Under MEDCHRON_JOB_RUNNING each showed the firm's
#: portal another "Is building a medical chronology package" line; this row is kept off its feed.
PROGRESS_AUDIT_TYPE = "MEDCHRON_JOB_PROGRESS"


def released(prev: str | None, state: str) -> bool:
    """The move is the release edge: the firm's workspace handed the job back to the lane gate's wait."""
    return (prev, state) == RELEASE_EDGE


def workspace_audit_type(before: dict[str, Any] | None, state: str) -> str | None:
    """The audit type of a record on a job the firm's workspace handles, when it is not the state's own:
    RELEASED for the release, PROGRESS for any later record while the workspace runs it. None otherwise,
    so the take and every old-route record keep the state's own type."""
    prev = (before or {}).get("state")
    if released(prev, state):
        return RELEASED_AUDIT_TYPE
    ours = str((before or {}).get("reason") or "").startswith(WORKRUNNER_PREFIX)
    return PROGRESS_AUDIT_TYPE if prev == state == "running" and ours else None


#: Who delivered, on a delivered row's ``delivery_json`` (``jobs.medchron.deliver_by_smd --by workrunner``).
WORKRUNNER_BY = "workrunner"


def reply_in_code(row: dict[str, Any] | None) -> bool:
    """A chronology the work runner delivered from the firm's workspace: its one
    reply is the broker's words, sent in code (``reply_text.code_sent``), whatever
    the seat's ``fixed_wording`` mode, new or update. An old-route or hand
    delivery is not (its row's delivery carries no such ``by``)."""
    if not row or row.get("state") != "delivered":
        return False
    try:
        delivery = json.loads(row.get("delivery_json") or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(delivery, dict) and delivery.get("by") == WORKRUNNER_BY


class WorkspaceRelease:
    """The release edge, mixed into ``MedchronLedger`` ahead of the shared ledger."""

    def _next(self) -> dict[str, Any]:
        """The lane's table of moves plus the release edge (``lane_take``)."""
        return release_table(self._rules()._ALLOWED_NEXT, RELEASE_EDGE)  # type: ignore[attr-defined]

    def _guard(self, job_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        guard_release(job_id, cur, state, fields, RELEASE_EDGE)


__all__ = [
    "DEBIT_NOW",
    "PROGRESS_AUDIT_TYPE",
    "RELEASED_AUDIT_TYPE",
    "RELEASE_EDGE",
    "WAITING_PREFIX",
    "WORKRUNNER_BY",
    "WORKRUNNER_PREFIX",
    "WORKSPACE_WAITING",
    "WorkspaceRelease",
    "debit_now",
    "released",
    "reply_in_code",
    "workspace_audit_type",
]
