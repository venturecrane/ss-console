"""A queued drafting task held at its kind gate writes an audit row (2026-12-02).

The kind gate (``runners/tasks/tasks/work_kind_proof.py``) notes ``task_for_workspace: <key>``
on the task row in the same state, and a same-state record wrote no audit row, so
the hourly miss collector, which reads only the ledger, never saw a held task.
Each test fails if the line it defends is removed.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drafting_verbs import call, seat, submit  # noqa: F401 - seat is the fixture these tests take


def _held_rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type='DRAFTING_TASK_KIND_HELD'").fetchall()
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows]


def test_a_work_kind_hold_note_writes_one_audit_row_with_the_kind_of_task(seat) -> None:
    """FALSIFIER: drop the same-state audit and the held task leaves no row."""
    broker, db, _yaml, _queue = seat
    jid = submit(broker)["task_id"]
    state = broker.drafting.ledger.read(jid)["state"]
    reason = "task_for_workspace: document-drafter.revise_discovery_response"
    call(broker, "drafting_task_record", uid=0, task_id=jid, state=state, fields={"reason": reason})
    (row,) = _held_rows(db)
    assert row["task_id"] == jid and row["reason"] == reason and row["state"] == state
    assert set(row) == {"task_id", "state", "document_class", "reason"}


def test_the_work_kind_hold_row_names_no_matter_so_the_matter_record_never_lists_it(seat) -> None:
    """FALSIFIER: write it with the task's matter and the firm's per-matter audit
    record (object-audit-record.ts scopeToRef keys on matter_ref) lists it."""
    broker, db, _yaml, _queue = seat
    jid = submit(broker)["task_id"]
    state = broker.drafting.ledger.read(jid)["state"]
    call(broker, "drafting_task_record", uid=0, task_id=jid, state=state, fields={"reason": "lane_unproven: memo"})
    conn = sqlite3.connect(db)
    try:
        refs = conn.execute("SELECT matter_ref FROM audit_log WHERE action_type='DRAFTING_TASK_KIND_HELD'").fetchall()
    finally:
        conn.close()
    assert refs == [(None,)]


def test_clearing_the_note_or_any_other_same_state_record_writes_none(seat) -> None:
    broker, db, _yaml, _queue = seat
    jid = submit(broker)["task_id"]
    state = broker.drafting.ledger.read(jid)["state"]
    call(broker, "drafting_task_record", uid=0, task_id=jid, state=state, fields={"reason": ""})
    call(broker, "drafting_task_record", uid=0, task_id=jid, state=state, fields={"reason": "waiting: x"})
    assert _held_rows(db) == []
