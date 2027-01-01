"""The litigation status task's broker verbs (litigation_verbs.py): both submit
forms and their peer pins, each submit check in order, the runner's record and
its counts-only audit, the monthly spend on root's status, and the resume
marker. Each test fails if the line it defends is removed."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.litigation_ledger import LitigationLedger
from workspace_broker.litigation_verbs import LitigationVerbs, month_window
from workspace_broker.server import Broker

GATEWAY_PID = 4242
CRON_PID = 5151
AGENT_UID = 10000
LIBRARY = "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23"
ATTORNEY_A = "11111111-2222-3333-4444-555555555555"
ATTORNEY_B = "66666666-7777-8888-9999-000000000000"
PARALEGAL_P = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
PARALEGAL_Q = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
ADMIN = "admin@firm.example"
REF = "<CA1x2y3z@mail.firm.example>"
FIXED_NOW = datetime(2026, 10, 8, 14, 0, tzinfo=timezone.utc)  # 07:00 Pacific, Oct 8

YAML = """
scope:
  admins:
    - Admin@Firm.example
    - second@firm.example
personas:
  - slug: operator
    skills:
      - name: litigation-status
        initiation:
          manual: {manual}
          scheduled: {scheduled}
          webhook: false
        enabled: {enabled}
        settings:
          folder_name: 'Litigation Status'
          file_to_matter_id: '{library}'
          scheduled_recipients: '{recipients}'
    cron:{cron}
self_initiation:
  document_library:
    operator_matter:
      number: 'OPS-OPERATOR-LIBRARY'
"""
LIVE_CRON = """
      - skill: litigation-status
        schedule: '37 6 * * 1-5'
        pre_run: pre_run.py
        wake_policy: pre_run_decides"""
FIRM = """
monthly_budget_usd: {budget}
per_job_cap_usd: 500
attorneys:
  Avery Stone: '{a}'
  Blake Stone: '{b}'
paralegals:
  Dana Field: '{p}'
  Ellis Ng: '{q}'
""".format(budget="{budget}", a=ATTORNEY_A, b=ATTORNEY_B, p=PARALEGAL_P, q=PARALEGAL_Q)


def _yaml(manual="true", scheduled="true", enabled="true", recipients=ADMIN, cron=" []", library=LIBRARY) -> str:
    return YAML.format(
        manual=manual, scheduled=scheduled, enabled=enabled, recipients=recipients, cron=cron, library=library
    )


def _env(**over):
    env = {
        "trigger": "request",
        "requester": ADMIN,
        "message_ref": REF,
        "request_text": "Send me a fresh litigation status list.",
        "scope": {"all": True},
        "asked": {"report": "status", "report_words": "litigation status list"},
    }
    env.update(over)
    return env


@pytest.fixture
def seat(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(_yaml())
    firm = tmp_path / "litigation-broker-firm.yaml"
    firm.write_text(FIRM.format(budget=750))
    queue = tmp_path / "litigation-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.ledger = writer
    broker.litigation = LitigationVerbs(
        LitigationLedger(db, queue),
        customer_yaml=str(yaml_path),
        audit_append=writer.append,
        firm_config_path=str(firm),
        now=lambda: FIXED_NOW,
    )
    return broker, db, yaml_path, queue, firm


def call(broker, action, *, pid=GATEWAY_PID, uid=AGENT_UID, **req):
    return broker.handle({"action": action, **req}, peer_pid=pid, peer_uid=uid)


def submit(broker, *, pid=GATEWAY_PID, uid=AGENT_UID, **over):
    return call(broker, "litigation_task_submit", pid=pid, uid=uid, envelope=_env(**over))


def scheduled(broker, *, pid=CRON_PID, uid=AGENT_UID):
    return call(broker, "litigation_task_submit", pid=pid, uid=uid, envelope={"trigger": "scheduled"})


def audit_rows(db: str) -> list[tuple[str, dict]]:
    conn = sqlite3.connect(db)
    try:
        return [
            (r[0], json.loads(r[1] or "{}"))
            for r in conn.execute("SELECT action_type, metadata FROM audit_log ORDER BY rowid")
        ]
    finally:
        conn.close()


def queued(queue: Path) -> list[Path]:
    return sorted(queue.glob("*.json")) if queue.exists() else []


# -- the request form ---------------------------------------------------------


def test_an_admin_request_is_queued_in_the_runners_shape_and_audited(seat) -> None:
    broker, db, _, queue, _ = seat
    out = submit(broker)
    assert out["accepted"] is True and out["state"] == "queued"
    (task_file,) = queued(queue)
    task = json.loads(task_file.read_text())
    assert task == {
        "kind": "litigation",
        "task_id": out["task_id"],
        "trigger": "request",
        "requester": ADMIN,
        "message_ref": REF,
        "request_text": "Send me a fresh litigation status list.",
        "scope": {"all": True},
        "file_to_matter_id": LIBRARY,
        "file_to_matter_number": "OPS-OPERATOR-LIBRARY",
        "folder_name": "Litigation Status",
    }
    ((kind, meta),) = audit_rows(db)
    assert kind == "LITIGATION_TASK_SUBMITTED"
    assert meta["task_id"] == out["task_id"] and meta["trigger"] == "request"
    assert "request_text" not in meta


def _people(names, requester=None):
    return {"people": {"names": names, "requester": requester}}


def test_named_attorneys_resolve_to_roster_names_by_full_or_unique_name(seat) -> None:
    broker, _, _, queue, _ = seat
    out = submit(broker, scope={"attorneys": ["avery stone"]})
    assert out["accepted"] is True
    assert json.loads(queued(queue)[0].read_text())["scope"] == _people(["Avery Stone"])
    out = submit(broker, scope={"attorneys": ["Blake"]}, message_ref="<two@mail.firm.example>")
    assert out["accepted"] is True


def test_my_cases_is_the_requesters_own_files_never_the_whole_firm(seat) -> None:
    """2026-10-23: "my cases" ran firm-wide (230 matters). ``mine`` carries the
    verified sender to the runner, which finds them in the staff list by email."""
    broker, db, _, queue, _ = seat
    out = submit(broker, scope={"mine": True})
    assert out["accepted"] is True, out
    scope = json.loads(queued(queue)[0].read_text())["scope"]
    assert scope == _people([], ADMIN) and scope != {"all": True}
    out = submit(broker, scope={"mine": True, "paralegals": ["Dana"]}, message_ref="<plus@mail.firm.example>")
    assert out["accepted"] is True, out
    scopes = [json.loads(p.read_text())["scope"] for p in queued(queue)]
    assert _people(["Dana Field"], ADMIN) in scopes
    metas = [m for k, m in audit_rows(db) if k == "LITIGATION_TASK_SUBMITTED"]
    assert [(m["scope"], m["people_count"], m["mine"]) for m in metas] == [("people", 0, True), ("people", 1, True)]


def test_mine_with_all_or_with_both_sides_is_refused(seat) -> None:
    broker, _, _, queue, _ = seat
    out = submit(broker, scope={"mine": True, "all": True})
    assert out["accepted"] is False and "not both" in out["reason"]
    out = submit(broker, scope={"mine": True, "attorneys": ["Avery"], "paralegals": ["Dana"]})
    assert out["accepted"] is False and "cannot be combined" in out["reason"]
    out = submit(broker, scope={"mine": True, "attorneys": ["Nobody"]})
    assert out["accepted"] is False and "not an attorney" in out["reason"]
    assert queued(queue) == []


def test_a_turn_may_not_pass_a_people_scope_itself(seat) -> None:
    """The requester in a people scope is the broker's verified sender; a turn
    naming another address would read someone else's files."""
    broker, _, _, _, _ = seat
    with pytest.raises(PermissionError):
        submit(broker, scope=_people([], "second@firm.example"))
    out = submit(broker, pid=1, uid=0, scope=_people(["Avery Stone"]))
    assert out["accepted"] is True


def test_two_requesters_my_cases_do_not_block_each_other(seat) -> None:
    broker, _, _, queue, _ = seat
    assert submit(broker, scope={"mine": True})["accepted"] is True
    out = submit(
        broker, scope={"mine": True}, requester="second@firm.example", message_ref="<second@mail.firm.example>"
    )
    assert out["accepted"] is True, out
    out = submit(broker, scope={"mine": True}, message_ref="<again@mail.firm.example>")
    assert out["accepted"] is False and "already underway" in out["reason"]
    assert len(queued(queue)) == 2


def test_an_ambiguous_or_unknown_attorney_is_refused(seat) -> None:
    broker, _, _, queue, _ = seat
    out = submit(broker, scope={"attorneys": ["Stone"]})
    assert out["accepted"] is False and "more than one" in out["reason"]
    out = submit(broker, scope={"attorneys": ["Nobody"]})
    assert out["accepted"] is False and "not an attorney" in out["reason"]
    assert queued(queue) == []


def test_a_named_paralegal_alone_and_with_attorneys_resolves(seat) -> None:
    broker, db, _, queue, _ = seat
    out = submit(broker, scope={"paralegals": ["Dana's"]})
    assert out["accepted"] is True
    assert json.loads(queued(queue)[0].read_text())["scope"] == _people(["Dana Field"])
    out = submit(
        broker,
        scope={"paralegals": ["Dana"], "attorneys": ["Avery", "Blake"]},
        message_ref="<both@mail.firm.example>",
    )
    assert out["accepted"] is True
    scopes = [json.loads(p.read_text())["scope"] for p in queued(queue)]
    assert {"attorney_staff_ids": sorted([ATTORNEY_A, ATTORNEY_B]), "paralegal_staff_ids": [PARALEGAL_P]} in scopes
    metas = [m for k, m in audit_rows(db) if k == "LITIGATION_TASK_SUBMITTED"]
    assert [(m["scope"], m["attorney_count"], m["paralegal_count"]) for m in metas] == [
        ("people", 0, 0),
        ("attorneys+paralegals", 2, 1),
    ]


def test_a_name_on_only_the_other_roster_lands_on_that_side(seat) -> None:
    broker, _, _, queue, _ = seat
    out = submit(broker, scope={"attorneys": ["Dana"]})
    assert out["accepted"] is True
    out = submit(broker, scope={"paralegals": ["Avery"]}, message_ref="<swapped@mail.firm.example>")
    assert out["accepted"] is True
    scopes = sorted(json.dumps(json.loads(p.read_text())["scope"]) for p in queued(queue))
    assert scopes == sorted([json.dumps(_people(["Dana Field"])), json.dumps(_people(["Avery Stone"]))])


def test_an_unknown_paralegal_is_refused_in_a_sentence(seat) -> None:
    broker, _, _, queue, _ = seat
    out = submit(broker, scope={"paralegals": ["Irma"], "attorneys": ["Avery"]})
    assert out["accepted"] is False
    assert out["reason"].startswith('"Irma" is not a paralegal on the firm\'s list (the list: Dana Field, Ellis Ng)')
    assert queued(queue) == []


def test_a_firm_wide_task_underway_does_not_block_a_paralegal_scope(seat) -> None:
    broker, _, _, queue, _ = seat
    assert submit(broker)["accepted"] is True
    out = submit(broker, scope={"paralegals": ["Dana"]}, message_ref="<para@mail.firm.example>")
    assert out["accepted"] is True, out
    out = submit(
        broker, scope={"paralegals": ["Dana"], "attorneys": ["Avery"]}, message_ref="<paraatty@mail.firm.example>"
    )
    assert out["accepted"] is True
    out = submit(broker, scope={"paralegals": ["Dana Field"]}, message_ref="<paratwo@mail.firm.example>")
    assert out["accepted"] is False and "already underway" in out["reason"]
    assert len(queued(queue)) == 3


def test_a_turn_may_not_name_staff_ids_but_root_may(seat) -> None:
    broker, _, _, _, _ = seat
    with pytest.raises(PermissionError):
        submit(broker, scope={"paralegal_staff_ids": [PARALEGAL_P]})
    with pytest.raises(PermissionError):
        submit(broker, scope={"attorney_staff_ids": [ATTORNEY_A]})
    out = submit(broker, pid=1, uid=0, scope={"attorney_staff_ids": [ATTORNEY_A]})
    assert out["accepted"] is True


def test_a_request_from_a_bare_agent_uid_is_refused(seat) -> None:
    broker, _, _, _, _ = seat
    with pytest.raises(PermissionError):
        submit(broker, pid=CRON_PID)


def test_an_unlisted_or_disabled_skill_refuses(seat) -> None:
    broker, _, yaml_path, queue, _ = seat
    yaml_path.write_text(_yaml(enabled="false"))
    out = submit(broker)
    assert out["accepted"] is False and "not switched on" in out["reason"]
    assert queued(queue) == []


def test_manual_initiation_off_refuses_a_request(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(manual="false"))
    out = submit(broker)
    assert out["accepted"] is False and "on request" in out["reason"]


def test_a_non_admin_requester_is_refused(seat) -> None:
    broker, _, _, queue, _ = seat
    out = submit(broker, requester="paralegal@firm.example")
    assert out["accepted"] is False and "Named Administrators" in out["reason"]
    assert queued(queue) == []


def test_an_unauthored_filing_target_refuses(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(library=""))
    out = submit(broker)
    assert out["accepted"] is False and "filed" in out["reason"]


def test_no_firm_budget_refuses(seat) -> None:
    broker, _, _, _, firm = seat
    firm.unlink()
    out = submit(broker)
    assert out["accepted"] is False and "budget is not authored" in out["reason"]


def test_a_spent_month_refuses(seat) -> None:
    broker, _, _, _, firm = seat
    # The ledger stamps rows with the wall clock, so the month is read on it too:
    # a clock pinned to October read a $0 month from November on.
    broker.litigation._now = lambda: datetime.now(timezone.utc)
    firm.write_text(FIRM.format(budget=1))
    task = submit(broker)["task_id"]
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="failed", fields={"cents": 100})
    out = submit(broker, message_ref="<again@mail.firm.example>")
    assert out["accepted"] is False and "budget is spent" in out["reason"]


def test_the_same_scope_twice_and_the_same_email_twice_refuse(seat) -> None:
    broker, _, _, queue, _ = seat
    first = submit(broker)["task_id"]
    out = submit(broker, message_ref="<other@mail.firm.example>")
    assert out["accepted"] is False and out["task_id"] == first
    out = submit(broker, scope={"attorneys": ["Avery Stone"]})
    assert out["accepted"] is False and out["task_id"] == first
    assert len(queued(queue)) == 1


def test_an_extra_envelope_key_refuses(seat) -> None:
    broker, _, _, _, _ = seat
    env = _env()
    env["file_to_matter_id"] = LIBRARY
    out = call(broker, "litigation_task_submit", envelope=env)
    assert out["accepted"] is False and "exactly" in out["reason"]


# -- the scheduled form -------------------------------------------------------


def test_a_scheduled_run_from_the_gateway_is_refused(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(cron=LIVE_CRON))
    with pytest.raises(PermissionError):
        scheduled(broker, pid=GATEWAY_PID)


def test_a_scheduled_run_from_the_cron_needs_the_row_live(seat) -> None:
    broker, _, yaml_path, queue, _ = seat
    out = scheduled(broker)
    assert out["accepted"] is False and "not enabled" in out["reason"]
    assert queued(queue) == []
    yaml_path.write_text(_yaml(cron=LIVE_CRON))
    out = scheduled(broker)
    assert out["accepted"] is True


def test_a_scheduled_run_fills_the_requester_and_the_pacific_date(seat) -> None:
    broker, _, yaml_path, queue, _ = seat
    yaml_path.write_text(_yaml(cron=LIVE_CRON, recipients=f"{ADMIN}, second@firm.example"))
    out = scheduled(broker)
    task = json.loads(queued(queue)[0].read_text())
    assert task["trigger"] == "scheduled" and task["requester"] == ADMIN
    assert task["message_ref"] == "scheduled:2026-10-08" and task["scope"] == {"all": True}
    assert out["trigger"] == "scheduled"


def test_one_scheduled_task_per_pacific_date(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(cron=LIVE_CRON))
    first = scheduled(broker)["task_id"]
    call(
        broker, "litigation_task_record", pid=1, uid=0, task_id=first, state="held", fields={"reason": "scope_empty: x"}
    )
    out = scheduled(broker)
    assert out["accepted"] is False and out["task_id"] == first


def test_root_may_run_a_scheduled_task_with_the_row_still_commented(seat) -> None:
    broker, _, _, _, _ = seat
    assert scheduled(broker, pid=1, uid=0)["accepted"] is True


def test_a_scheduled_recipient_who_is_not_an_admin_refuses(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(cron=LIVE_CRON, recipients="paralegal@firm.example"))
    out = scheduled(broker)
    assert out["accepted"] is False and "scheduled_recipients" in out["reason"]


def test_scheduled_initiation_off_refuses(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(cron=LIVE_CRON, scheduled="false"))
    out = scheduled(broker, pid=1, uid=0)
    assert out["accepted"] is False and "on a schedule" in out["reason"]


def test_a_scheduled_envelope_names_nothing_else(seat) -> None:
    broker, _, _, _, _ = seat
    out = call(broker, "litigation_task_submit", pid=1, uid=0, envelope={"trigger": "scheduled", "requester": ADMIN})
    assert out["accepted"] is False


def test_root_may_author_a_scheduled_runs_text_and_the_requester_stays_the_recipient(seat) -> None:
    """2026-10-29: SMD sends the firm a court-only list nobody emailed for. The
    text narrows what is read; the person told is still the authored recipient."""
    broker, _, _, queue, _ = seat
    text = "Litigation status list: complaint filed, served, answers, and every court date."
    asked = {
        "report": "status",
        "report_words": "Litigation status list",
        "columns": "court",
        "columns_words": "complaint filed, served, answers",
    }
    env = {"trigger": "scheduled", "request_text": text, "asked": asked}
    out = call(broker, "litigation_task_submit", pid=1, uid=0, envelope=env)
    assert out["accepted"] is True and (out["report"], out["columns"]) == ("status", "court")
    task = json.loads(queued(queue)[0].read_text())
    assert task["request_text"] == text and task["requester"] == ADMIN and task["trigger"] == "scheduled"


def test_only_root_authors_a_scheduled_runs_text(seat) -> None:
    broker, _, yaml_path, _, _ = seat
    yaml_path.write_text(_yaml(cron=LIVE_CRON))
    out = call(broker, "litigation_task_submit", pid=CRON_PID, uid=AGENT_UID,
               envelope={"trigger": "scheduled", "request_text": "complaint filed only", "asked": {}})  # fmt: skip
    assert out["accepted"] is False
    blank = call(
        broker,
        "litigation_task_submit",
        pid=1,
        uid=0,
        envelope={"trigger": "scheduled", "request_text": " ", "asked": {}},
    )
    assert blank["accepted"] is False


# -- status, record, resume ---------------------------------------------------


def test_status_is_counts_only_and_root_sees_the_month(seat) -> None:
    broker, _, _, _, _ = seat
    # The ledger stamps rows with the wall clock, so the month is read on it too:
    # a clock pinned to October read a $0 month from November on.
    broker.litigation._now = lambda: datetime.now(timezone.utc)
    task = submit(broker)["task_id"]
    root = {"pid": 1, "uid": 0}
    call(broker, "litigation_task_record", **root, task_id=task, state="running", fields={})
    files = [{"role": "workbook", "name": "status.xlsx", "size": 1234, "sha256": "a" * 64, "file_id": "f1"}]
    call(
        broker,
        "litigation_task_record",
        **root,
        task_id=task,
        state="delivered",
        fields={
            "cents": 4200,
            "stage": "report",
            "matters_total": 60,
            "matters_reread": 7,
            "flags_new": 3,
            "files": files,
            "folder_id": "fold",
        },
    )
    got = call(broker, "litigation_task_status", task_id=task)["job"]
    assert got["state"] == "delivered" and got["matters_total"] == 60 and got["flags_new"] == 3
    assert got["file"] == {"name": "status.xlsx", "size": 1234, "sha256": "a" * 64}
    assert "row" not in got and "request_ref" not in got
    listing = call(broker, "litigation_task_status")
    assert "month_cents" not in listing
    root_listing = call(broker, "litigation_task_status", **root)
    assert root_listing["month_cents"] == 4200 and root_listing["monthly_budget_cents"] == 75000


def test_the_record_audit_carries_counts_and_never_a_file_list(seat) -> None:
    broker, db, _, _, _ = seat
    task = submit(broker)["task_id"]
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})
    call(
        broker,
        "litigation_task_record",
        pid=1,
        uid=0,
        task_id=task,
        state="held",
        fields={"reason": "gate_refused: a value cites no document", "matters_total": 4},
    )
    kinds = [k for k, _ in audit_rows(db)]
    assert kinds == ["LITIGATION_TASK_SUBMITTED", "LITIGATION_TASK_RUNNING", "LITIGATION_TASK_HELD"]
    assert audit_rows(db)[-1][1]["matters_total"] == 4


def test_a_discovery_breakdowns_delivered_record_with_its_counts_lands(seat) -> None:
    """2026-10-30: the broker refused these counts, so a filed discovery run's
    row stayed ``running`` and its DELIVERED audit row was never written."""
    broker, db, _, _, _ = seat
    task = submit(broker)["task_id"]
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})
    counts = {"d12_read_chunks": 350, "d12_verify_chunks": 346, "d12_audit_chunks": 344, "d12_declined": 3}
    out = call(
        broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="delivered",
        fields={"stage": "report", "cents": 100, "counts": counts},
    )  # fmt: skip
    assert out["job"]["state"] == "delivered" and out["job"]["counts"] == counts
    assert [k for k, _ in audit_rows(db)][-1] == "LITIGATION_TASK_DELIVERED"


def test_a_lost_wake_on_a_delivered_task_is_audited_never_refused(seat) -> None:
    """2026-10-30: the runner daemon's lost-wake note on a delivered
    litigation task was refused ("carries only ..."), so no record of it landed."""
    broker, db, _, _, _ = seat
    task = submit(broker)["task_id"]
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="delivered", fields={"cents": 100})
    wake = {"wake_failed": True, "outcome": "http 503"}
    out = call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="delivered", fields={"wake": wake})
    assert out["job"]["state"] == "delivered" and "wake" not in out["job"]
    kind, meta = audit_rows(db)[-1]
    assert kind == "LITIGATION_TASK_DELIVERED" and meta["wake"] == wake


def test_record_refuses_an_unknown_field_and_an_illegal_move(seat) -> None:
    broker, _, _, _, _ = seat
    task = submit(broker)["task_id"]
    with pytest.raises(ValueError):
        call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={"matter": "x"})
    with pytest.raises(ValueError):
        call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="delivered", fields={})


def test_record_and_resume_are_root_only(seat) -> None:
    broker, _, _, _, _ = seat
    task = submit(broker)["task_id"]
    with pytest.raises(PermissionError):
        call(broker, "litigation_task_record", task_id=task, state="running", fields={})
    with pytest.raises(PermissionError):
        call(broker, "litigation_task_resume", task_id=task, reason="x")


def test_resume_writes_the_marker_for_a_failed_task_only(seat) -> None:
    broker, db, _, queue, _ = seat
    task = submit(broker)["task_id"]
    root = {"pid": 1, "uid": 0}
    with pytest.raises(ValueError):
        call(broker, "litigation_task_resume", **root, task_id=task, reason="fixed")
    call(broker, "litigation_task_record", **root, task_id=task, state="failed", fields={"reason": "unexpected: x"})
    with pytest.raises(ValueError):
        call(broker, "litigation_task_resume", **root, task_id=task, reason="")
    out = call(broker, "litigation_task_resume", **root, task_id=task, reason="the extractor is fixed")
    assert out["queued"] is True and (queue / f".resume-{task}.json").is_file()
    assert audit_rows(db)[-1][0] == "LITIGATION_TASK_RESUME_REQUESTED"
    # failed -> running bumps the attempt (the reply binding's key).
    call(broker, "litigation_task_record", **root, task_id=task, state="running", fields={})
    assert broker.litigation.ledger.read(task)["attempt"] == 2


def test_the_month_window_is_pacific() -> None:
    month, start, end = month_window(datetime(2026, 11, 1, 5, 0, tzinfo=timezone.utc))
    assert month == "2026-10"
    assert start == "2026-10-01T07:00:00.000Z" and end == "2026-11-01T07:00:00.000Z"


def test_a_held_task_carries_its_firm_safe_hold_class(seat) -> None:
    """2026-10-13: a gate hold is ours; the agent reads smd_finishing, never the gate."""
    broker, _, _, _, _ = seat
    task = submit(broker)["task_id"]
    root = {"pid": 1, "uid": 0}
    call(broker, "litigation_task_record", **root, task_id=task, state="running", fields={})
    reason = "gate_refused: the gates refused the list: save date (1526)"
    call(
        broker,
        "litigation_task_record",
        **root,
        task_id=task,
        state="held",
        fields={"stage": "gates", "reason": reason},
    )
    got = call(broker, "litigation_task_status", task_id=task)["job"]
    assert got["state"] == "held" and got["hold_class"] == "smd_finishing"


# -- SMD's close of a held task it finished by hand (2026-10-14) -----------------

VFY = "vfy_01K7ABCDEFGHJKMNPQRSTVWXYZ"
CLOSE_WHY = "SMD filed the status list by hand on 10-14 and told the requester in her thread"


def _held(broker) -> str:
    task = submit(broker)["task_id"]
    root = {"pid": 1, "uid": 0}
    call(broker, "litigation_task_record", **root, task_id=task, state="running", fields={})
    call(broker, "litigation_task_record", **root, task_id=task, state="held", fields={"reason": "gate_refused: x"})
    return task


def close(broker, task, **over):
    req = {"task_id": task, "reason": CLOSE_WHY, "source_ref": VFY, **over}
    return call(broker, "litigation_task_close", pid=1, uid=0, **req)


def test_close_moves_a_held_task_to_failed_once_with_an_ids_only_audit_row(seat) -> None:
    """FALSIFIER: before this verb a held task SMD finished by hand stayed held
    (replyable, open work) forever; nothing on the seat could end it."""
    broker, db, _, queue, _ = seat
    task = _held(broker)
    before = len(audit_rows(db))
    files_before = sorted(p.name for p in queue.iterdir())
    out = close(broker, task)
    assert out["ok"] is True and out["dry_run"] is False and out["job"]["state"] == "failed"
    row = broker.litigation.ledger.read(task)
    assert row["state"] == "failed" and row["reason"] == "closed"
    assert row["close_reason"] == CLOSE_WHY and row["close_ref"] == VFY
    rows = audit_rows(db)[before:]
    assert [k for k, _ in rows] == ["LITIGATION_TASK_FAILED"]
    meta = rows[0][1]
    assert meta == {
        "task_id": task,
        "state": "failed",
        "prev_state": "held",
        "trigger": "request",
        "reason": "closed",
        "closed_by": "smd",
        "source_ref": VFY,
    }
    # No prose in the audit row: SMD's sentence stays on the task row.
    assert CLOSE_WHY not in json.dumps(meta)
    # Nothing for the daemon: no new queue file, no resume marker, so no wake.
    assert sorted(p.name for p in queue.iterdir()) == files_before
    assert not list(queue.glob(".resume-*"))
    # Exactly once: a second close is refused and writes nothing.
    with pytest.raises(ValueError, match="only a held task"):
        close(broker, task)
    assert len(audit_rows(db)) == before + 1


def test_close_refuses_every_state_but_held(seat) -> None:
    broker, db, _, _, _ = seat
    root = {"pid": 1, "uid": 0}
    task = submit(broker)["task_id"]
    with pytest.raises(ValueError, match="is queued"):
        close(broker, task)
    call(broker, "litigation_task_record", **root, task_id=task, state="running", fields={})
    with pytest.raises(ValueError, match="is running"):
        close(broker, task)
    call(broker, "litigation_task_record", **root, task_id=task, state="failed", fields={"reason": "unexpected: x"})
    with pytest.raises(ValueError, match="is failed"):
        close(broker, task)
    with pytest.raises(ValueError, match="no such task"):
        close(broker, "01K7ZZZZZZZZZZZZZZZZZZZZZZ")
    assert broker.litigation.ledger.read(task)["close_ref"] is None


def test_close_needs_a_reason_and_an_evidence_id(seat) -> None:
    broker, _, _, _, _ = seat
    task = _held(broker)
    with pytest.raises(ValueError, match="reason"):
        close(broker, task, reason="  ")
    for bad in ("", "see the thread", "vfy_short", "vfy_" + "u" * 26):
        with pytest.raises(ValueError, match="source_ref"):
            close(broker, task, source_ref=bad)
    # An audit row id (a bare ULID) is evidence too.
    assert close(broker, task, source_ref="01K7ABCDEFGHJKMNPQRSTVWXYZ")["job"]["state"] == "failed"


def test_close_dry_run_checks_and_writes_nothing(seat) -> None:
    broker, db, _, _, _ = seat
    task = _held(broker)
    before = len(audit_rows(db))
    out = close(broker, task, dry_run=True)
    assert out["dry_run"] is True and out["from_state"] == "held" and out["audit"]["source_ref"] == VFY
    assert broker.litigation.ledger.read(task)["state"] == "held" and len(audit_rows(db)) == before


def test_close_is_root_only(seat) -> None:
    broker, _, _, _, _ = seat
    task = _held(broker)
    for pid, uid in ((GATEWAY_PID, AGENT_UID), (CRON_PID, AGENT_UID)):
        with pytest.raises(PermissionError):
            call(broker, "litigation_task_close", pid=pid, uid=uid, task_id=task, reason=CLOSE_WHY, source_ref=VFY)
    assert broker.litigation.ledger.read(task)["state"] == "held"


def test_a_closed_task_never_resumes_or_moves(seat) -> None:
    """FALSIFIER: a closed task is failed, and failed resumes; without the guard
    a resume would re-run a spend and deliver a second answer."""
    broker, _, _, queue, _ = seat
    task = _held(broker)
    close(broker, task)
    with pytest.raises(ValueError, match="closed by SMD"):
        call(broker, "litigation_task_resume", pid=1, uid=0, task_id=task, reason="try again")
    assert not (queue / f".resume-{task}.json").exists()
    with pytest.raises(ValueError, match="closed by SMD"):
        call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})


def test_an_older_ledger_gains_the_close_columns(tmp_path) -> None:
    """A seat's litigation_tasks table predates close_reason/close_ref."""
    from workspace_broker.litigation_ledger import CREATE_SQL

    db = str(tmp_path / "old.db")
    old = CREATE_SQL.replace(
        "reply_key TEXT, close_reason TEXT, close_ref TEXT, report TEXT, counts_json TEXT, reassign_json TEXT, "
        "over_allowance_ref TEXT, folder_name TEXT, handed INTEGER, plan_json TEXT, ask_id TEXT, ask_until REAL, "
        "answers_ask TEXT, asked_json TEXT)",
        "reply_key TEXT)",
    )
    conn = sqlite3.connect(db)
    conn.execute(old)
    conn.commit()
    assert "close_ref" not in {r[1] for r in conn.execute("PRAGMA table_info(litigation_tasks)")}
    conn.close()
    LitigationLedger(db, tmp_path / "q")
    conn = sqlite3.connect(db)
    have = {r[1] for r in conn.execute("PRAGMA table_info(litigation_tasks)")}
    assert {
        "close_reason",
        "close_ref",
        "report",
        "counts_json",
        "reassign_json",
        "over_allowance_ref",
        "folder_name",
    } <= have
    conn.close()
