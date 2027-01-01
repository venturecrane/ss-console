"""A task the firm's workspace took, on any kind's ledger (2026-12-07).

The runner takes a waiting task for the firm's workspace
(``tasks.workspace_take``, bound per kind of work by ``tasks.<kind>.workspace_task``): the row
moves from the kind's waiting state to ``running`` with a reason that starts
``workrunner``, which is how the ops machine's pickup and every reader tell a
workspace task from one the seat's own route runs. When the workspace gives it back
(``release``), the row goes back to the kind's waiting state with its
``task_for_workspace: <key>`` note, as it stood before the take.

That one move (each kind's ``RELEASE_EDGE``: the chronology's ``running ->
submitted``, for one) is off the kind's table of
moves, and it stays illegal, word for word, for any row the workspace did not take:
the old route's running row carries no ``workrunner`` reason. Codes and states only;
nothing here reads a document.

Lifted from ``medchron_take`` so every kind of work the workspace takes shares one rule (no copies); ``medchron_take``
keeps only what is the chronology's.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

#: Every row of an open take carries a reason starting with this.
DOCUMENT_DELIVERABLES_PREFIX = "workrunner"
#: The waiting note a release returns the row to (``tasks.work_kind_proof.HOLD_PREFIX``).
WAITING_PREFIX = "task_for_workspace: "
#: Both words of it: the one above, and the one on rows noted before 2026-12-30.
WAITING_PREFIXES = (WAITING_PREFIX, "lane_unproven: ")
#: How old a kind's heartbeat may be and still say whether the seat is paused; the daemon writes one every poll.
HEARTBEAT_FRESH_S = 600

#: A record field (root's kind record only): date the row's debit now.
#:
#: WHY (2026-12-07). A chronology row's pages and cents debit the cycle of its
#: ``created_at`` (``medchron_ledger._DEBITS_SQL``). A workspace task submitted in one
#: cycle can be taken, held and run in the next, so its cost and pages would land in a
#: cycle that never saw the work. A workspace task's records of spend and its
#: delivery carry this, and the row is dated at that record. An old-route row never carries it.
DEBIT_NOW = "debit_now"


def debit_now(fields: dict[str, Any], state: str, row: dict[str, Any] | None) -> None:
    """Refuse ``debit_now`` off a workspace task's own records (ValueError)."""
    if DEBIT_NOW not in fields:
        return
    cur = row or {}
    ours = cur.get("state") == "running" and str(cur.get("reason") or "").startswith(DOCUMENT_DELIVERABLES_PREFIX)
    if fields[DEBIT_NOW] is not True or not ours or state not in ("running", "delivered", "failed"):
        raise ValueError(
            f"{DEBIT_NOW} dates only a running Document Deliverables System task's spend, delivery or ending"
        )


#: The two same-state notes on a kind of work the workspace takes that get audit rows of their own
#: (:func:`note_kind`).
WORK_KIND_HELD, PROGRESS = "lane_held", "progress"


def seat_paused(queue_dir: Path, heartbeat: str) -> bool:
    """Whether the client has the Operator paused, as the root kind daemon last said in ``heartbeat`` beside this
    queue (runners/tasks/tasks/daemon.py; an unreadable stop file is a pause there). The broker cannot ask the stop file:
    it lies under the gateway's home, which is closed to the broker's uid. No fresh heartbeat is no pause."""
    path = queue_dir.parent / heartbeat
    try:
        fresh = time.time() - path.stat().st_mtime < HEARTBEAT_FRESH_S
        said = json.loads(path.read_text(encoding="utf-8")) if fresh else {}
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get("seat_paused") is True


def note_kind(waiting: str, state: str, fields: dict[str, Any], row: dict[str, Any]) -> str | None:
    """Which same-state record this is, when it gets an audit row of its own, else None: the kind gate's
    note on a waiting task (the kind's ``waiting`` state, reason ``task_for_workspace: <key>``), or a note while the
    firm's workspace runs it (``running``, a ``workrunner`` reason: its stage or its cost so far). The ops
    machine's pickup and the hourly work-health read a task's wait and progress from these rows (2026-12-08,
    the negotiation watch)."""
    reason = str(row.get("reason") or "")
    if state == waiting and "reason" in fields and reason.startswith(WAITING_PREFIXES):
        return WORK_KIND_HELD
    if state == "running" and reason.startswith(DOCUMENT_DELIVERABLES_PREFIX) and ({"stage", "cents"} & set(fields)):
        return PROGRESS
    return None


def release_table(table: Mapping[str, Any], edge: tuple[str, str]) -> dict[str, Any]:
    """A kind's table of moves plus its release edge, which ``guard_release`` admits
    only off a workspace take."""
    out = dict(table)
    src, dst = edge
    out[src] = set(out[src]) | {dst}
    return out


def guard_release(task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], edge: tuple[str, str]) -> None:
    """The release edge, refused for any row the workspace did not take (in the very
    words the table gave before the edge existed), and refused unless it returns the
    row to its waiting note."""
    if (cur["state"], state) != edge:
        return
    if not str(cur["reason"] or "").startswith(DOCUMENT_DELIVERABLES_PREFIX):
        raise ValueError(f"illegal transition {edge[0]} -> {edge[1]}")
    if not str(fields.get("reason") or "").startswith(WAITING_PREFIXES):
        raise ValueError(f"task {task_id} released goes back to waiting with its task_for_workspace note as its reason")


__all__ = [
    "DEBIT_NOW",
    "WORK_KIND_HELD",
    "PROGRESS",
    "WAITING_PREFIX",
    "WAITING_PREFIXES",
    "DOCUMENT_DELIVERABLES_PREFIX",
    "debit_now",
    "seat_paused",
    "guard_release",
    "note_kind",
    "release_table",
]
