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

#: Every row of an open take carries a reason starting with this.
WORKRUNNER_PREFIX = "workrunner"
#: A taken job waiting on SMD's approval of pages past the allowance: still ``running``
#: (``jobs.medchron.allowance.WORKSPACE_WAITING``).
WORKSPACE_WAITING = "workrunner: waiting on page allowance approval"
#: The waiting note a release returns the row to (``jobs.lane_proof.HOLD_PREFIX``).
WAITING_PREFIX = "lane_unproven: "
#: The one move off the table: a taken job released by the workspace.
RELEASE_EDGE = ("running", "submitted")


#: A record field (root's ``medchron_job_record`` only): date the row's debit now.
#:
#: WHY (2026-12-07). A row's pages and cents debit the cycle of its ``created_at``
#: (``medchron_ledger._DEBITS_SQL``). A work-runner job submitted in one cycle can be
#: taken, held and run in the next, so its cost and pages would land in a cycle
#: that never saw the work, and the reply's "remain" figure would be the wrong
#: cycle's. A work-runner job's records of spend (``progress --cents``, ``end
#: --cents``) and its delivery carry this, and the row is dated at that record, so
#: its running cost counts in the cycle it is spent in and its pages and final cost
#: in the cycle it is DELIVERED in. The console reads the same ``created_at``, so the
#: two surfaces still agree. An old-route row never carries it.
DEBIT_NOW = "debit_now"


def debit_now(fields: dict[str, Any], state: str, row: dict[str, Any] | None) -> None:
    """Refuse ``debit_now`` off a work-runner job's own records (ValueError)."""
    if DEBIT_NOW not in fields:
        return
    cur = row or {}
    ours = cur.get("state") == "running" and str(cur.get("reason") or "").startswith(WORKRUNNER_PREFIX)
    if fields[DEBIT_NOW] is not True or not ours or state not in ("running", "delivered", "failed"):
        raise ValueError(f"{DEBIT_NOW} dates only a running work-runner job's spend, delivery or ending")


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
        """The lane's table of moves plus the release edge, which ``_guard``
        admits only off a workspace take."""
        table = dict(self._rules()._ALLOWED_NEXT)  # type: ignore[attr-defined]
        src, dst = RELEASE_EDGE
        table[src] = set(table[src]) | {dst}
        return table

    def _guard(self, job_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        if (cur["state"], state) != RELEASE_EDGE:
            return
        if not str(cur["reason"] or "").startswith(WORKRUNNER_PREFIX):
            # Word for word the refusal the table gave before the edge existed.
            raise ValueError("illegal transition running -> submitted")
        if not str(fields.get("reason") or "").startswith(WAITING_PREFIX):
            raise ValueError(f"job {job_id} released goes back to waiting with its lane_unproven note as its reason")


__all__ = [
    "DEBIT_NOW",
    "RELEASE_EDGE",
    "WAITING_PREFIX",
    "WORKRUNNER_BY",
    "WORKRUNNER_PREFIX",
    "WORKSPACE_WAITING",
    "WorkspaceRelease",
    "debit_now",
    "reply_in_code",
]
