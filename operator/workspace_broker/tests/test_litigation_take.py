"""A litigation task the firm's workspace takes, on the broker's litigation ledger (workspace_broker/
litigation_take.py): the kind gate's wait note and the workspace's progress each get a row of their own, the
release edge is admitted only off the workspace's own take, the take's run record rides its row, and every
other same-state note still writes no row (the lost-wake note keeps its own). Made-up values only."""

from __future__ import annotations

import pytest

from workspace_broker.tests.test_litigation_verbs import audit_rows, call, seat, submit  # noqa: F401 - the fixture, used by name

HOLD = "task_for_workspace: litigation-status"
TAKEN = "workrunner: taken by the firm's workspace (litigation-status)"


def _record(broker, task: str, state: str, **fields):
    return call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state=state, fields=fields)


def _types(db: str) -> list[str]:
    return [t for t, _m in audit_rows(db)]


def test_the_wait_the_take_its_progress_and_its_release_each_have_their_own_row(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "queued", reason=HOLD)  # the kind gate's note (tasks/work_kind_proof.py admits)
    run = {"v": 1, "event": "start", "by": "code"}
    _record(broker, task, "running", reason=TAKEN, run=run)  # the take, with its run record
    _record(broker, task, "running", stage="running_3")  # a progress note
    assert audit_rows(db)[-1][1]["stage"] == "running_3"
    out = _record(broker, task, "queued", reason=HOLD)  # the release: back to the kind gate's wait
    assert out["job"]["state"] == "queued"
    assert _types(db) == [
        "LITIGATION_TASK_SUBMITTED",
        "LITIGATION_TASK_KIND_HELD",
        "LITIGATION_TASK_RUNNING",
        "LITIGATION_TASK_PROGRESS",
        "LITIGATION_TASK_RELEASED",
    ]
    # Taken again and delivered: the ending is the state's own row, as on the seat's route.
    _record(broker, task, "running", reason=TAKEN)
    _record(broker, task, "delivered", cents=250, matters_total=4)
    _record(broker, task, "delivered", reason="")  # the take's reason cleared: a note, no row
    assert _types(db)[-2:] == ["LITIGATION_TASK_RUNNING", "LITIGATION_TASK_DELIVERED"]


def test_the_release_edge_is_refused_for_a_job_the_old_lane_runs(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "running")  # the seat's own route claimed it: no workrunner reason
    with pytest.raises(ValueError, match="illegal transition running -> queued"):
        _record(broker, task, "queued", reason=HOLD)
    before = _types(db)
    _record(broker, task, "running", stage="read1")  # the old route's own stage note writes no row
    assert _types(db) == before


def test_a_release_must_return_the_task_to_its_wait_note(seat) -> None:
    broker, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "running", reason=TAKEN)
    with pytest.raises(ValueError, match="task_for_workspace"):
        _record(broker, task, "queued", reason="the workspace gave it back")


def test_a_lost_wake_note_still_writes_its_row(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    _record(broker, task, "running")
    _record(broker, task, "delivered", cents=10)
    _record(broker, task, "delivered", wake={"wake_failed": True, "outcome": "lost"})
    assert _types(db)[-1] == "LITIGATION_TASK_DELIVERED" and audit_rows(db)[-1][1]["wake"]["wake_failed"] is True
