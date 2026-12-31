"""A demand the firm's workspace takes, on the broker's demand ledger (workspace_broker/demand_take.py): the kind
gate's wait note and the workspace's progress each get a row of their own, the release edge is admitted only off
the workspace's own take, and every other same-state note still writes no row. Made-up values only."""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker.tests.test_demand_verbs import audit_types, call, seat, submit  # noqa: F401 - the fixture, used by name

HOLD = "task_for_workspace: demand-letter-drafter"
TAKEN = "workrunner: taken by the firm's workspace (demand-letter-drafter)"


def _record(broker, task: str, state: str, **fields):
    return call(broker, "demand_task_record", uid=0, task_id=task, state=state, fields=fields)


def _last_meta(db: str) -> dict:
    conn = sqlite3.connect(db)
    try:
        return json.loads(conn.execute("SELECT metadata FROM audit_log ORDER BY rowid DESC LIMIT 1").fetchone()[0])
    finally:
        conn.close()


def test_the_wait_the_take_its_progress_and_its_release_each_have_their_own_row(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "submitted", reason=HOLD)  # the kind gate's note (tasks/work_kind_proof.py admits)
    _record(broker, task, "running", reason=TAKEN)  # the take
    _record(broker, task, "running", stage="bills", cents=120)  # a progress note with the cost so far
    assert _last_meta(db)["stage"] == "bills" and _last_meta(db)["cents"] == 120
    out = _record(broker, task, "submitted", reason=HOLD)  # the release: back to the kind gate's wait
    assert out["job"]["state"] == "submitted"
    assert audit_types(db) == [
        "DEMAND_TASK_SUBMITTED",
        "DEMAND_TASK_KIND_HELD",
        "DEMAND_TASK_RUNNING",
        "DEMAND_TASK_PROGRESS",
        "DEMAND_TASK_RELEASED",
    ]


def test_the_release_edge_is_refused_for_a_demand_the_old_lane_runs(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "running")  # the seat's own route claimed it: no workrunner reason
    with pytest.raises(ValueError, match="illegal transition running -> submitted"):
        _record(broker, task, "submitted", reason=HOLD)
    # Its own same-state notes still write no row: only the workspace's progress does.
    before = audit_types(db)
    _record(broker, task, "running", cents=40)
    assert audit_types(db) == before


def test_a_release_must_return_the_demand_to_its_wait_note(seat) -> None:
    broker, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "running", reason=TAKEN)
    with pytest.raises(ValueError, match="task_for_workspace"):
        _record(broker, task, "submitted", reason="workspace gave it back")
