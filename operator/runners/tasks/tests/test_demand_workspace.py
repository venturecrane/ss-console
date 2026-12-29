"""The demand on the firm's workspace, the seat's side (tasks/demand/workspace_task.py, workspace_delivery.py):
the take of a demand waiting under its lane-hold note, its release, the read-only inputs with the firm's own
cap, and the work runner's delivery, which records only its own take.

Driven against the REAL broker (the demand verbs and ledger, its release edge and audit rows) with Smokeball a
fake listing serving invented bytes. Every name, id and address here is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from demand_testkit import make_inputs
from test_demand_deliver_by_smd import ADMIN, FOLDER, GATEWAY_PID, AGENT_UID, _MatterSeat, _envelope, seat  # noqa: F401 - pytest finds the imported fixture by name

from tasks.demand import cost_approval, deliver_by_smd as dbs, workspace_task as wj
from tasks.hand_delivery import Refused
from tasks.work_kind_proof import HOLD_PREFIX
from tasks.workspace_plan import PlanRefused

KEY = "demand-letter-drafter"
WORKRUNNER_FILED = ["file-demand:demand", "file-audit:gap_audit"]


def _waiting(seat) -> str:
    """A demand submitted as the gateway submits one and noted by the lane gate (its proof revoked)."""
    broker, _client, work_kind, _db, queue = seat
    out = broker.handle(
        {"action": "demand_job_submit", "envelope": _envelope()}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID
    )
    assert out["accepted"], out
    jid = out["job_id"]
    (queue / f"{jid}.json").replace(work_kind.queue / f"{jid}.json")  # the broker's queue is the lane's on a seat
    _record(seat, jid, "submitted", {"reason": f"{HOLD_PREFIX}{KEY}"})
    return jid


def _record(seat, jid: str, state: str, fields: dict) -> None:
    broker, *_ = seat
    broker.handle(
        {"action": "demand_job_record", "job_id": jid, "state": state, "fields": fields}, peer_pid=1, peer_uid=0
    )


def _types(db: str) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [r[0] for r in conn.execute("SELECT action_type FROM audit_log ORDER BY rowid")]
    finally:
        conn.close()


def _deliver_plan(lane, jid: str):
    filed = dbs.parse_filed(WORKRUNNER_FILED, need_demand=False)
    return dbs.plan(lane, jid, filed, by="workrunner", notify=True, seat_factory=lambda: _MatterSeat())


def test_a_waiting_demand_is_taken_released_and_taken_again(seat) -> None:
    broker, _client, work_kind, db, queue = seat
    jid = _waiting(seat)
    wj.take(work_kind, jid, by="workrunner")
    row = broker.demand.ledger.read(jid)
    assert row["state"] == "running" and row["reason"] == f"workrunner: taken by the firm's workspace ({KEY})"
    assert (work_kind.queue / f"{jid}.json").is_file()  # the envelope still read where the waiting job's was
    wj.progress(work_kind, jid, by="workrunner", marker="bills", cents=250)
    wj.release(work_kind, jid, by="workrunner")
    assert broker.demand.ledger.read(jid)["state"] == "submitted"
    # The stage note and the cost each write a progress row; never a second submission.
    assert _types(db)[1:] == [
        "DEMAND_TASK_KIND_HELD", "DEMAND_TASK_RUNNING", "DEMAND_TASK_PROGRESS", "DEMAND_TASK_PROGRESS", "DEMAND_TASK_RELEASED"
    ]  # fmt: skip
    wj.take(work_kind, jid, by="workrunner")
    assert broker.demand.ledger.read(jid)["state"] == "running"


def test_the_workspaces_delivery_records_its_own_take_and_sets_its_envelope_aside(seat) -> None:
    broker, _client, work_kind, db, _queue = seat
    jid = _waiting(seat)
    wj.take(work_kind, jid, by="workrunner")
    p = _deliver_plan(work_kind, jid)
    assert [s for s, _f in p["records"]] == ["delivered"]  # running -> delivered: no resume first
    assert p["email"].startswith("the Operator WILL email the requester")
    dbs.apply(work_kind, p)
    row = broker.demand.ledger.read(jid)
    assert row["state"] == "delivered" and row["folder_id"] == FOLDER
    assert json.loads(row["delivery_json"])["delivered_by"] == "workrunner"
    assert work_kind._daemon_state(jid)["delivered_by"] == "workrunner"
    assert not (work_kind.queue / f"{jid}.json").exists()  # the take's queued copy set aside: the job has ended
    assert "DEMAND_TASK_DELIVERED" in _types(db)


@pytest.mark.parametrize("how", ["old_lane_running", "old_lane_failed", "old_lane_held"])
def test_a_demand_the_old_work_kind_touched_is_never_taken_nor_recorded_by_the_workspace(seat, how: str) -> None:
    """The hard rule: the workspace never claims or re-drives a demand the seat's own route ran, held or ended."""
    broker, _client, work_kind, _db, queue = seat
    jid = _waiting(seat)
    jd = work_kind.job_dir(jid)
    jd.mkdir(parents=True)
    (work_kind.queue / f"{jid}.json").replace(jd / "envelope.json")  # the old lane's claim
    _record(seat, jid, "running", {})
    if how == "old_lane_failed":
        _record(seat, jid, "failed", {"cents": 90, "reason": "stage_unfinished: compose"})
    if how == "old_lane_held":
        _record(seat, jid, "held", {"cents": 90, "reason": "review_held: one finding"})
    (jd / "daemon.json").write_text(json.dumps({"claimed": True, "state": "running", "attempts": 1}))
    with pytest.raises(Refused):
        wj.take(work_kind, jid, by="workrunner")
    with pytest.raises(Refused):
        _deliver_plan(work_kind, jid)
    assert broker.demand.ledger.read(jid)["state"] == {"old_lane_running": "running"}.get(how, how.split("_")[-1])


def test_the_inputs_carry_the_firms_own_cap_and_what_smd_approved_past_it(seat, tmp_path) -> None:
    _broker, _client, work_kind, _db, _queue = seat
    jid = _waiting(seat)
    work_kind.inputs_dir = str(make_inputs(tmp_path / "firm-inputs"))
    from tasks.demand import firm as firm_mod

    cap = float(firm_mod.load(work_kind.inputs_dir).data["budget"]["per_job_cap_usd"])
    got = wj.inputs(work_kind, jid, seat_factory=lambda: _FactsSeat())
    assert got["limits"]["cap_usd"] == cap and got["facts"]["client_name"] == "Alpha Example"
    assert "demand-firm.yaml" in got["firm"] and got["roster"] is None
    work_kind.job_dir(jid).mkdir(parents=True, exist_ok=True)
    cost_approval.write_approval(work_kind.job_dir(jid), usd=5.0, by="smd", attempt=1)
    assert wj.inputs(work_kind, jid, seat_factory=lambda: _FactsSeat())["limits"]["cap_usd"] == cap + 5.0


class _FactsSeat:
    """The seat's matter record read, as the lane reads it (``facts.read``)."""

    def matter_facts(self, matter_id: str) -> dict:
        return {"client_name": "Alpha Example", "client_emails": [ADMIN], "errors": []}


def test_a_dry_read_of_an_ended_demand_reads_its_inputs_and_a_plain_read_refuses(seat, tmp_path) -> None:
    """A past demand replayed at $0 (the readiness sweep's dry sitting) is no waiting one: ``dry`` reads its
    inputs whatever its state, read only; a plain read refuses it, as the take's own reads do."""
    broker, _client, work_kind, _db, _queue = seat
    jid = _waiting(seat)
    work_kind.inputs_dir = str(make_inputs(tmp_path / "firm-inputs"))
    _record(seat, jid, "failed", {"cents": 0, "reason": "stage_unfinished: compose"})
    with pytest.raises(Refused, match="only a waiting demand"):
        wj.inputs(work_kind, jid, seat_factory=lambda: _FactsSeat())
    got = wj.inputs(work_kind, jid, seat_factory=lambda: _FactsSeat(), dry=True)
    assert got["ok"] and got["facts"]["client_name"] == "Alpha Example"
    assert broker.demand.ledger.read(jid)["state"] == "failed"  # read only


def test_a_dry_read_of_a_demand_whose_envelope_was_wiped_takes_the_matter_from_its_ledger_row(seat, tmp_path) -> None:
    """A delivered demand's envelope goes with its job dir; the readiness sweep's dry read takes the matter from
    the ledger row instead. A plain read still refuses with no envelope: only the dry sitting reads the row."""
    broker, _client, work_kind, _db, _queue = seat
    jid = _waiting(seat)
    work_kind.inputs_dir = str(make_inputs(tmp_path / "firm-inputs"))
    (work_kind.queue / f"{jid}.json").unlink()  # wiped, as the seat wipes a finished job's files
    asked: list[str] = []

    class _Seat(_FactsSeat):
        def matter_facts(self, matter_id: str) -> dict:
            asked.append(matter_id)
            return super().matter_facts(matter_id)

    with pytest.raises(PlanRefused, match="no envelope"):
        wj.inputs(work_kind, jid, seat_factory=lambda: _Seat())
    got = wj.inputs(work_kind, jid, seat_factory=lambda: _Seat(), dry=True)
    assert got["ok"] and asked == [broker.demand.ledger.read(jid)["matter_id"]]
