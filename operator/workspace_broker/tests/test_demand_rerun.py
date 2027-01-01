"""A re-run of a finished demand task (demand_task_rerun, root only; 2026-10-06).

A NEW task with the same envelope (digest-checked against the old task), naming
the task it supersedes, so its completion reply binds afresh in the requester's
thread. Every submit check still applies.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_demand_verbs import call, seat, submit  # noqa: F401 - pytest finds the shared seat fixture by this import

REF = "<CA1x2y3z@mail.firm.example>"


def _queued_envelope(queue: Path, task_id: str) -> dict:
    """What root reads back (the queued file; the runner's envelope.json)."""
    return json.loads((queue / f"{task_id}.json").read_text())


def _rerun(broker, task_id, envelope, **kw):
    return call(broker, "demand_task_rerun", task_id=task_id, envelope=envelope, **kw)


def test_a_delivered_task_reruns_as_a_new_task(seat) -> None:
    broker, db, _y, queue = seat
    old = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=old, state="running", fields={})
    call(broker, "demand_task_record", uid=0, task_id=old, state="delivered", fields={"cents": 500})
    out = _rerun(broker, old, _queued_envelope(queue, old), uid=0)
    assert out["accepted"] is True and out["task_id"] != old
    conn = sqlite3.connect(db)
    supersedes, ref = conn.execute(
        "SELECT supersedes, request_ref FROM demand_tasks WHERE id=?", (out["task_id"],)
    ).fetchone()
    conn.close()
    assert supersedes == old and ref == REF
    assert _queued_envelope(queue, out["task_id"])["supersedes"] == old
    # Once per superseded task; and the same email still cannot submit afresh.
    assert _rerun(broker, old, _queued_envelope(queue, old), uid=0)["accepted"] is False
    assert submit(broker)["accepted"] is False


def test_a_rerun_is_root_only(seat) -> None:
    broker, *_ = seat
    with pytest.raises(PermissionError):
        _rerun(broker, "x", {})


def test_a_rerun_while_the_matter_has_an_active_task_is_refused(seat) -> None:
    broker, _db, _y, queue = seat
    old = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=old, state="failed", fields={"reason": "x"})
    other = submit(broker, request_ref="<another@mail.firm.example>")["task_id"]
    out = _rerun(broker, old, _queued_envelope(queue, old), uid=0)
    assert out["accepted"] is False and other in out["reason"]


def test_a_rerun_must_carry_the_original_envelope(seat) -> None:
    """FALSIFIER: drop the digest check and root can queue any text under an old task."""
    broker, _db, _y, queue = seat
    old = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=old, state="failed", fields={"reason": "x"})
    env = _queued_envelope(queue, old)
    env["request_text"] = "something else entirely"
    out = _rerun(broker, old, env, uid=0)
    assert out["accepted"] is False and "original envelope" in out["reason"]


def test_an_unfinished_task_does_not_rerun(seat) -> None:
    broker, _db, _y, queue = seat
    old = submit(broker)["task_id"]
    out = _rerun(broker, old, _queued_envelope(queue, old), uid=0)
    assert out["accepted"] is False and "finished" in out["reason"]


def test_a_seat_db_with_the_old_unique_index_upgrades(tmp_path) -> None:
    """Live seats hold uq_demand_tasks_request_ref on request_ref alone, which
    would refuse every re-run. FALSIFIER: drop the DROP INDEX on upgrade."""
    from workspace_broker.demand_ledger import DemandLedger

    db = str(tmp_path / "audit.db")
    DemandLedger(db, tmp_path / "q")
    conn = sqlite3.connect(db)
    conn.execute("DROP INDEX IF EXISTS uq_demand_tasks_request_ref_rerun")
    conn.execute("CREATE UNIQUE INDEX uq_demand_tasks_request_ref ON demand_tasks(request_ref)")
    conn.commit()
    conn.close()
    ledger = DemandLedger(db, tmp_path / "q")
    env = {
        "matter": {"id": "b041dd06-30a4-4c1f-912b-27724bd77a64", "number": "900201"},
        "file_to": None,
        "requested_by": "admin@firm.example",
        "request_ref": REF,
        "request_text": "Gap audit and draft demand.",
        "deliverables": ["gap_audit", "demand"],
    }
    old = ledger.submit(env)
    ledger.record(old, "failed", {"reason": "x"})
    assert ledger.submit(env, supersedes=old) != old
