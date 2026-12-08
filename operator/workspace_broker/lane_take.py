"""A job the firm's workspace took, on any lane's ledger (2026-12-07).

The seat's job runner takes a waiting job for the firm's workspace
(``jobs.workspace_take``, bound per lane by ``jobs.<lane>.workspace_job``): the row
moves from the lane's waiting state to ``running`` with a reason that starts
``workrunner``, which is how the ops machine's pickup and every reader tell a
workspace job from one the seat's own route runs. When the workspace gives it back
(``release``), the row goes back to the lane's waiting state with its
``lane_unproven: <key>`` note, as it stood before the take.

That one move (each lane's ``RELEASE_EDGE``: the chronology's ``running ->
submitted``, the records lane's ``running -> queued``) is off the lane's table of
moves, and it stays illegal, word for word, for any row the workspace did not take:
the old route's running row carries no ``workrunner`` reason. Codes and states only;
nothing here reads a document.

Lifted from ``medchron_take`` when the records kind moved onto the work runner, so
both lanes share one rule (no copies); ``medchron_take`` keeps only what is the
chronology's.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

#: Every row of an open take carries a reason starting with this.
WORKRUNNER_PREFIX = "workrunner"
#: The waiting note a release returns the row to (``jobs.lane_proof.HOLD_PREFIX``).
WAITING_PREFIX = "lane_unproven: "

#: A record field (root's lane record only): date the row's debit now.
#:
#: WHY (2026-12-07). A chronology row's pages and cents debit the cycle of its
#: ``created_at`` (``medchron_ledger._DEBITS_SQL``). A work-runner job submitted in one
#: cycle can be taken, held and run in the next, so its cost and pages would land in a
#: cycle that never saw the work. A work-runner job's records of spend and its
#: delivery carry this, and the row is dated at that record. A lane that dates each
#: cents increase when it is written (the records lane's ``records_spend``) never
#: needs it. An old-route row never carries it.
DEBIT_NOW = "debit_now"


def debit_now(fields: dict[str, Any], state: str, row: dict[str, Any] | None) -> None:
    """Refuse ``debit_now`` off a work-runner job's own records (ValueError)."""
    if DEBIT_NOW not in fields:
        return
    cur = row or {}
    ours = cur.get("state") == "running" and str(cur.get("reason") or "").startswith(WORKRUNNER_PREFIX)
    if fields[DEBIT_NOW] is not True or not ours or state not in ("running", "delivered", "failed"):
        raise ValueError(f"{DEBIT_NOW} dates only a running work-runner job's spend, delivery or ending")


def release_table(table: Mapping[str, Any], edge: tuple[str, str]) -> dict[str, Any]:
    """A lane's table of moves plus its release edge, which ``guard_release`` admits
    only off a workspace take."""
    out = dict(table)
    src, dst = edge
    out[src] = set(out[src]) | {dst}
    return out


def guard_release(job_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], edge: tuple[str, str]) -> None:
    """The release edge, refused for any row the workspace did not take (in the very
    words the table gave before the edge existed), and refused unless it returns the
    row to its waiting note."""
    if (cur["state"], state) != edge:
        return
    if not str(cur["reason"] or "").startswith(WORKRUNNER_PREFIX):
        raise ValueError(f"illegal transition {edge[0]} -> {edge[1]}")
    if not str(fields.get("reason") or "").startswith(WAITING_PREFIX):
        raise ValueError(f"job {job_id} released goes back to waiting with its lane_unproven note as its reason")


__all__ = ["DEBIT_NOW", "WAITING_PREFIX", "WORKRUNNER_PREFIX", "debit_now", "guard_release", "release_table"]
