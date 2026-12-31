"""A chronology the firm's workspace took, on the ledger (2026-12-07).

The seat's job runner takes a waiting chronology for the firm's workspace
(``tasks.medchron.workspace_task take``): the row moves ``submitted -> running`` with
a reason that starts ``workrunner``, which is how the ops machine's pickup and
every reader tell a workspace job from one the seat's own route runs. When the
workspace gives it back (``release``), the row goes ``running -> submitted``
with its task_for_workspace waiting note, as it stood before the take.

That one move is off the chronology's table of moves (``_ALLOWED_NEXT``), and
it stays illegal, word for word, for any row the workspace did not take: the
old route's running row carries no ``workrunner`` reason. Codes and states
only; nothing here reads a document.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from records_contract import both_names

from .work_kinds import both_actions

# The rule every lane shares lives in ``work_kind_take``; these names are its, kept here
# for the chronology's readers.
from .work_kind_take import DEBIT_NOW as DEBIT_NOW
from .work_kind_take import WAITING_PREFIX as WAITING_PREFIX
from .work_kind_take import DOCUMENT_DELIVERABLES_PREFIX as DOCUMENT_DELIVERABLES_PREFIX
from .work_kind_take import debit_now as debit_now
from .work_kind_take import guard_release, release_table

#: A taken job waiting on SMD's approval of pages past the allowance: still ``running``
#: (``tasks.medchron.allowance.WORKSPACE_WAITING``).
WORKSPACE_WAITING = "workrunner: waiting on page allowance approval"
#: The chronology's release edge (``work_kind_take.release_table``).
RELEASE_EDGE = ("running", "submitted")
#: The release's own audit row. Never MEDCHRON_TASK_SUBMITTED: that is the job's submission, and a
#: second one with no request on it blanked the job's request in the hourly miss collector
#: (``bin/lib/miss_derive.py``) and showed the firm a second "Started" line.
RELEASED_AUDIT_TYPE = "MEDCHRON_TASK_RELEASED"


#: A note on a chronology the workspace runs (its cost so far, a wait on SMD's approval of pages past
#: the allowance, that approval): not a new start. Under MEDCHRON_TASK_RUNNING each showed the firm's
#: portal another "Is building a medical chronology package" line; this row is kept off its feed.
PROGRESS_AUDIT_TYPE = "MEDCHRON_TASK_PROGRESS"
#: The lane gate's note on a waiting chronology, ``task_for_workspace: <key>`` or its clearing (""), written
#: in the same ``submitted`` state (``tasks/work_kind_proof.py``). Under MEDCHRON_TASK_SUBMITTED it showed the
#: firm a second "Started a medical chronology package"; this row is kept off its feed. The drafting
#: lane's twin is ``drafting_work_kind_held.WORK_KIND_HELD_AUDIT_TYPE``.
WORK_KIND_HELD_AUDIT_TYPE = "MEDCHRON_TASK_KIND_HELD"


def released(prev: str | None, state: str) -> bool:
    """The move is the release edge: the firm's workspace handed the job back to the lane gate's wait."""
    return (prev, state) == RELEASE_EDGE


def record_audit_type(before: dict[str, Any] | None, state: str, was_released: Callable[[], bool]) -> str | None:
    """The audit type of a chronology record when it is not the state's own, so the firm's feed shows one
    "Started" and one "Is building" line however the job moved; None keeps the state's own type.

    LANE_HELD: the lane gate's same-state note. RELEASED: the workspace handed the job back. PROGRESS: a
    later record while the workspace runs it, and the take of a job it handed back before
    (``was_released``, read only then): the firm already read that it is being built."""
    prev = (before or {}).get("state")
    if prev == state == "submitted":
        return WORK_KIND_HELD_AUDIT_TYPE
    if released(prev, state):
        return RELEASED_AUDIT_TYPE
    ours = str((before or {}).get("reason") or "").startswith(DOCUMENT_DELIVERABLES_PREFIX)
    if prev == state == "running" and ours:
        return PROGRESS_AUDIT_TYPE
    return PROGRESS_AUDIT_TYPE if (prev, state) == ("submitted", "running") and was_released() else None


#: Who delivered, on a delivered row's ``delivery_json`` (``tasks.medchron.deliver_by_smd --by workrunner``).
DOCUMENT_DELIVERABLES_BY = "workrunner"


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
    return isinstance(delivery, dict) and delivery.get("by") == DOCUMENT_DELIVERABLES_BY


class WorkspaceRelease:
    """The release edge, mixed into ``MedchronLedger`` ahead of the shared ledger."""

    def _next(self) -> dict[str, Any]:
        """The lane's table of moves plus the release edge (``work_kind_take``)."""
        return release_table(self._rules()._ALLOWED_NEXT, RELEASE_EDGE)  # type: ignore[attr-defined]

    def _guard(self, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        guard_release(task_id, cur, state, fields, RELEASE_EDGE)

    def was_released(self, task_id: str) -> bool:
        """The workspace handed this job back before: a RELEASED row of it is on the ledger (the same
        database file, ``audit_log``), so its next take is not a new start."""
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            hit = conn.execute(_RELEASED_SQL, (*both_actions(RELEASED_AUDIT_TYPE), task_id)).fetchone()
        except sqlite3.OperationalError:
            return False  # no audit table on this file yet: nothing was released
        finally:
            conn.close()
        return hit is not None


_RELEASED_SQL = f"SELECT 1 FROM audit_log WHERE action_type IN (?, ?) AND {both_names.sql('task_id')}=? LIMIT 1"  # noqa: S608 - the names are the contract's own


__all__ = [
    "DEBIT_NOW",
    "WORK_KIND_HELD_AUDIT_TYPE",
    "PROGRESS_AUDIT_TYPE",
    "RELEASED_AUDIT_TYPE",
    "RELEASE_EDGE",
    "WAITING_PREFIX",
    "DOCUMENT_DELIVERABLES_BY",
    "DOCUMENT_DELIVERABLES_PREFIX",
    "WORKSPACE_WAITING",
    "WorkspaceRelease",
    "debit_now",
    "record_audit_type",
    "released",
    "reply_in_code",
]
