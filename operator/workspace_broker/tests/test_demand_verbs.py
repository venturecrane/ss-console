"""The demand job's broker verbs (demand_verbs.py): each submit check, the
peer gates, the runner's record, the cents the runner budgets against, and the
resume marker. Each test fails if the line it defends is removed."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.demand_verbs import DemandVerbs
from workspace_broker.server import Broker

GATEWAY_PID = 4242
AGENT_UID = 10000
MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
OTHER_MATTER = "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23"
ADMIN = "admin@firm.example"

YAML = """
scope:
  admins:
    - Admin@Firm.example
personas:
  - slug: operator
    skills:
      - name: medical-chronology-maintainer
        enabled: true
        settings:
          chronology_package_page_allowance_per_month: 1000
      - name: demand-letter-drafter
        enabled: true
        settings:
          demand_allowance_per_cycle: {allowance}
          rehearsal_matter_id: '1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23'
self_initiation:
  document_library:
    operator_matter:
      number: 'OPS-OPERATOR-LIBRARY'
"""
NO_SKILL_YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: medical-chronology-maintainer
        enabled: true
"""


def _envelope(**over):
    env = {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": ADMIN,
        "request_ref": "<CA1x2y3z@mail.firm.example>",
        "request_text": "Gap audit and draft demand, please.",
        "deliverables": ["gap_audit", "demand"],
    }
    env.update(over)
    return env


@pytest.fixture
def seat(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(YAML.format(allowance=25))
    queue = tmp_path / "demand-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.ledger = writer
    broker.demand = DemandVerbs(DemandLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    return broker, db, yaml_path, queue


def call(broker, action, *, pid=GATEWAY_PID, uid=AGENT_UID, **req):
    return broker.handle({"action": action, **req}, peer_pid=pid, peer_uid=uid)


def submit(broker, **over):
    # One request email per matter unless a test says otherwise: request_ref is
    # the idempotency key, so two jobs need two emails.
    if "request_ref" not in over and "matter" in over:
        over["request_ref"] = f"<{over['matter']['number']}@mail.firm.example>"
    return call(broker, "demand_task_submit", envelope=_envelope(**over))


def audit_types(db: str) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [r[0] for r in conn.execute("SELECT action_type FROM audit_log ORDER BY rowid")]
    finally:
        conn.close()


# -- submit -----------------------------------------------------------------


def test_an_admin_request_is_queued_and_audited(seat) -> None:
    broker, db, _, queue = seat
    out = submit(broker)
    assert out["accepted"] is True
    assert (queue / f"{out['task_id']}.json").is_file()
    assert audit_types(db) == ["DEMAND_TASK_SUBMITTED"]
    # The audit row never carries the request text.
    conn = sqlite3.connect(db)
    meta = conn.execute("SELECT metadata FROM audit_log").fetchone()[0]
    conn.close()
    assert "Gap audit and draft demand, please." not in meta


def test_a_seat_without_the_skill_queues_nothing(seat) -> None:
    broker, _db, yaml_path, queue = seat
    yaml_path.write_text(NO_SKILL_YAML)
    out = submit(broker)
    assert out["accepted"] is False and "not enabled" in out["reason"]
    assert not queue.exists() or not list(queue.glob("*.json"))


def test_an_unauthored_allowance_refuses(seat) -> None:
    broker, _db, yaml_path, _q = seat
    yaml_path.write_text(
        YAML.replace("          demand_allowance_per_cycle: {allowance}\n", "").replace('settings:\n"""', "")
    )
    out = submit(broker)
    assert out["accepted"] is False and "demand_allowance_per_cycle" in out["reason"]


def test_a_non_admin_requester_refuses(seat) -> None:
    broker, *_ = seat
    out = submit(broker, requested_by="staff@firm.example")
    assert out["accepted"] is False and "Named Administrators" in out["reason"]


def test_a_second_task_on_the_same_matter_refuses(seat) -> None:
    broker, *_ = seat
    first = submit(broker)
    out = submit(broker, request_ref="<another@mail.firm.example>")
    assert out["accepted"] is False and out["task_id"] == first["task_id"]
    assert "already underway" in out["reason"]
    again = submit(broker)  # the same email twice
    assert again["accepted"] is False and "request email" in again["reason"]
    assert submit(broker, matter={"id": OTHER_MATTER, "number": "900202"})["accepted"] is True


def test_a_spent_allowance_refuses(seat) -> None:
    broker, _db, yaml_path, _q = seat
    yaml_path.write_text(YAML.format(allowance=1))
    first = submit(broker)
    # Only a job that paid counts against the allowance.
    call(broker, "demand_task_record", uid=0, task_id=first["task_id"], state="running", fields={"cents": 500})
    out = submit(broker, matter={"id": OTHER_MATTER, "number": "900202"})
    assert out["accepted"] is False and "spent" in out["reason"]


def test_a_malformed_envelope_refuses_by_field(seat) -> None:
    broker, *_ = seat
    out = submit(broker, request_ref="not a message id")
    assert out["accepted"] is False and "request_ref" in out["reason"]


# -- gates --------------------------------------------------------------------


@pytest.mark.parametrize("action", ["demand_task_record", "demand_task_resume"])
def test_the_runner_verbs_are_root_only(seat, action) -> None:
    broker, *_ = seat
    with pytest.raises(PermissionError):
        call(broker, action, task_id="x", state="running", fields={}, reason="r")


def test_submit_is_not_reachable_from_an_agent_uid_child(seat) -> None:
    broker, *_ = seat
    with pytest.raises(PermissionError):
        call(broker, "demand_task_submit", pid=9999, envelope=_envelope())


def test_the_agent_sees_the_projection_and_root_the_row(seat) -> None:
    broker, *_ = seat
    task = submit(broker)["task_id"]
    agent = call(broker, "demand_task_status", pid=9999, task_id=task)["job"]
    root = call(broker, "demand_task_status", pid=9999, uid=0, task_id=task)["job"]
    assert "request_ref" not in agent and root["request_ref"] == "<CA1x2y3z@mail.firm.example>"


# -- record, allowance cents, resume -------------------------------------------


def test_record_moves_the_row_and_pins_the_audit_type(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={})
    out = call(
        broker,
        "demand_task_record",
        uid=0,
        task_id=task,
        state="delivered",
        fields={"cents": 712, "folder_id": "F1", "delivery": {"files": [{"name": "Demand.X.docx", "size": 10}]}},
    )
    assert out["job"]["state"] == "delivered" and out["job"]["files"][0]["name"] == "Demand.X.docx"
    assert audit_types(db)[-2:] == ["DEMAND_TASK_RUNNING", "DEMAND_TASK_DELIVERED"]
    with pytest.raises(ValueError):
        call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={})


def test_allowance_reports_cents_used_without_the_excluded_task(seat) -> None:
    broker, *_ = seat
    a = submit(broker)["task_id"]
    b = submit(broker, matter={"id": OTHER_MATTER, "number": "900202"})["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=a, state="running", fields={"cents": 300})
    call(broker, "demand_task_record", uid=0, task_id=b, state="running", fields={"cents": 450})
    full = call(broker, "demand_allowance", uid=0)
    assert full["cents_used"] == 750 and full["used"] == 2 and full["remaining"] == 23
    assert call(broker, "demand_allowance", uid=0, exclude_task_id=b)["cents_used"] == 300


def test_resume_writes_the_marker_for_a_failed_task_only(seat) -> None:
    broker, _db, _y, queue = seat
    task = submit(broker)["task_id"]
    with pytest.raises(ValueError):
        call(broker, "demand_task_resume", uid=0, task_id=task, reason="fixed the cap")
    call(broker, "demand_task_record", uid=0, task_id=task, state="failed", fields={"reason": "cap"})
    with pytest.raises(ValueError):
        call(broker, "demand_task_resume", uid=0, task_id=task, reason="")
    assert call(broker, "demand_task_resume", uid=0, task_id=task, reason="cap raised")["queued"] is True
    marker = json.loads((queue / f".resume-{task}.json").read_text())
    assert marker == {"task_id": task, "reason": "cap raised"}
    # A request, not a transition: its own audit type, never RUNNING.
    assert audit_types(_db)[-1] == "DEMAND_TASK_RESUME_REQUESTED"


def test_the_runners_check_excludes_its_own_task(seat) -> None:
    """FALSIFIER: drop exclude from the count and remaining reads 0 for the
    job holding the cycle's last slot, which then fails before paying."""
    broker, _db, yaml_path, _q = seat
    yaml_path.write_text(YAML.format(allowance=1))
    task = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={})
    assert call(broker, "demand_allowance", uid=0)["remaining"] == 0
    assert call(broker, "demand_allowance", uid=0, exclude_task_id=task)["remaining"] == 1


def test_a_new_request_after_a_held_task_is_accepted(seat) -> None:
    broker, *_ = seat
    task = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=task, state="held", fields={"reason": "premise"})
    out = submit(broker, request_ref="<followup@mail.firm.example>")
    assert out["accepted"] is True and out["task_id"] != task
    assert submit(broker)["accepted"] is False  # the first email, again


def test_a_same_state_note_writes_no_audit_row(seat) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={})
    before = audit_types(db)
    out = call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={"reason": "wake lost"})
    assert out["job"]["reason"] == "wake lost"
    assert audit_types(db) == before


def test_the_note_that_a_demand_waits_has_a_row_of_its_own(seat) -> None:
    """The hourly work-health reads the wait from it. A second DEMAND_TASK_SUBMITTED would read as a second start."""
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    held = {"reason": "task_for_workspace: demand-letter-drafter"}
    call(broker, "demand_task_record", uid=0, task_id=task, state="submitted", fields=held)
    call(broker, "demand_task_record", uid=0, task_id=task, state="submitted", fields={"reason": "wake lost"})
    assert audit_types(db) == ["DEMAND_TASK_SUBMITTED", "DEMAND_TASK_KIND_HELD"]


@pytest.mark.parametrize("reason", ["", "workrunner: taken by the firm's workspace (demand-letter-drafter)"])
def test_a_running_demand_never_goes_back_to_waiting_and_its_progress_writes_no_row(seat, reason) -> None:
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={"reason": reason})
    before = audit_types(db)
    call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={"cents": 40})
    with pytest.raises(ValueError, match="illegal transition running -> submitted"):
        held = {"reason": "task_for_workspace: demand-letter-drafter"}
        call(broker, "demand_task_record", uid=0, task_id=task, state="submitted", fields=held)
    assert audit_types(db) == before


def test_file_to_is_the_matter_or_the_authored_library(seat) -> None:
    """FALSIFIER: drop the file_to check and a demand files on any matter."""
    broker, _db, yaml_path, _q = seat
    elsewhere = {"id": OTHER_MATTER, "number": "900202"}
    out = submit(broker, file_to=elsewhere)
    assert out["accepted"] is False and "filing target" in out["reason"]
    same = submit(broker, file_to={"id": MATTER, "number": "900201"})
    assert same["accepted"] is True
    library = {"id": "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23", "number": "OPS-OPERATOR-LIBRARY"}
    rehearsal = submit(broker, matter={"id": OTHER_MATTER, "number": "900202"}, file_to=library)
    assert rehearsal["accepted"] is True
    # The right number with a wrong id: refused. FALSIFIER: compare numbers only.
    wrong_id = {"id": "9dad2f6b-7c5b-4cee-a06d-aab9e1e91a99", "number": "OPS-OPERATOR-LIBRARY"}
    out = submit(broker, matter={"id": "3dad2f6b-7c5b-4cee-a06d-aab9e1e91a25", "number": "900204"}, file_to=wrong_id)
    assert out["accepted"] is False and "filing target" in out["reason"]
    yaml_path.write_text(YAML.format(allowance=25).split("self_initiation:")[0])
    out = submit(
        broker,
        matter={"id": "2dad2f6b-7c5b-4cee-a06d-aab9e1e91a24", "number": "900203"},
        file_to=library,
    )
    assert out["accepted"] is False  # no library authored: no rehearsal target


def test_an_unconfigured_broker_refuses(seat) -> None:
    broker, *_ = seat
    broker.demand = None
    with pytest.raises(ValueError):
        submit(broker)


def test_cents_used_is_the_pacific_calendar_month(seat) -> None:
    """The spend budget's window is the calendar month in America/Los_Angeles,
    not the billing cycle, dated when the cents were WRITTEN. 2026-11-01T05:00Z is still October in Pacific (22:00
    Oct 31, PDT); 2026-11-01T08:00Z is November. FALSIFIER: bound the month in
    UTC and the first job moves months."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    broker, db, *_ = seat
    a = submit(broker)["task_id"]
    b = submit(broker, matter={"id": OTHER_MATTER, "number": "900202"})["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=a, state="running", fields={"cents": 300})
    call(broker, "demand_task_record", uid=0, task_id=b, state="running", fields={"cents": 450})
    conn = sqlite3.connect(db)
    conn.execute("UPDATE demand_spend SET at=? WHERE task_id=?", ("2026-11-01T05:00:00.000Z", a))
    conn.execute("UPDATE demand_spend SET at=? WHERE task_id=?", ("2026-11-01T08:00:00.000Z", b))
    conn.commit()
    conn.close()
    verbs = broker.demand
    october = datetime(2026, 10, 20, 12, tzinfo=timezone.utc)
    november = datetime(2026, 11, 15, 12, tzinfo=timezone.utc)
    assert verbs._cents_this_month("", october) == ("2026-10", 300)
    assert verbs._cents_this_month("", november) == ("2026-11", 450)
    assert verbs._cents_this_month(b, november) == ("2026-11", 0)
    this_month = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
    assert call(broker, "demand_allowance", uid=0)["cents_month"] == this_month


def test_a_review_holds_every_finding_reaches_the_audit_row_and_the_reason_stays_one_line(seat) -> None:
    """2026-11-07: the ledger keeps 500 characters of a reason, and a hold with
    five must-fix findings showed work health one and a half of them. The
    runner now sends a one-line reason and every finding beside it; the row
    never stores the findings, the transition's audit row carries all of them."""
    broker, db, *_ = seat
    task = submit(broker)["task_id"]
    call(broker, "demand_task_record", uid=0, task_id=task, state="running", fields={})
    findings = [
        {"code": f"{n} invented check", "finding": f"finding {n}: " + "x" * 400, "cite": f"p. {n}", "by": "model"}
        for n in range(1, 6)
    ]
    summary = "review_held: the pre-delivery review found 5 must-fix finding(s) (invented check x5); nothing was filed"
    out = call(
        broker,
        "demand_task_record",
        uid=0,
        task_id=task,
        state="failed",
        fields={"reason": summary, "cents": 100, "findings": findings},
    )
    assert out["job"]["reason"] == summary.removeprefix("review_held: ")  # the projection drops the code
    conn = sqlite3.connect(db)
    try:
        row = conn.execute("SELECT reason FROM demand_tasks WHERE id=?", (task,)).fetchone()
        meta = json.loads(
            conn.execute(
                "SELECT metadata FROM audit_log WHERE action_type='DEMAND_TASK_FAILED' ORDER BY rowid DESC"
            ).fetchone()[0]
        )
    finally:
        conn.close()
    assert row[0] == summary and "finding 5" not in row[0]
    assert [f["code"] for f in meta["findings"]] == [f["code"] for f in findings]
    assert meta["findings"][4]["finding"] == findings[4]["finding"]  # whole, not cut at 500
    assert meta["reason"] == summary


@pytest.mark.parametrize("proceeds", [True, False])
def test_the_allowance_read_says_whether_the_seat_proceeds_past_it(seat, monkeypatch, proceeds) -> None:
    """The Operator's read of a spent allowance carries what the submit will do
    (task_measures.overage): 'proceed' on a seat whose limits are lifted, so a
    remainder of 0 is never taken for a stop only SMD can lift; None elsewhere."""
    from workspace_broker import task_measures

    monkeypatch.setattr(task_measures, "lifted", lambda path=None: proceeds)
    out = call(seat[0], "demand_allowance", uid=0)
    assert out["overage"] == ("proceed" if proceeds else None)
