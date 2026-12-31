"""The litigation status ledger (litigation_ledger.py, litigation_envelope.py): the envelope's exact
shape, the queue file, the transitions, spend, the projection's counts-only
view and the once-per-outcome reply mark."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.litigation_envelope import validate_envelope
from workspace_broker.litigation_ledger import AUDIT_TYPE, LitigationLedger, SubmitRefused
from workspace_broker.litigation_report import EnvelopeError
from workspace_broker.litigation_scope import scope_key

LIBRARY = "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23"
STAFF = "11111111-2222-3333-4444-555555555555"


def _env(**over):
    env = {
        "trigger": "request",
        "requester": "Admin@Firm.example",
        "message_ref": "<abc1@mail.firm.example>",
        "request_text": "status list please",
        "scope": {"all": True},
        "file_to_matter_id": LIBRARY,
        "file_to_matter_number": "OPS-OPERATOR-LIBRARY",
        "folder_name": "Litigation Status",
    }
    env.update(over)
    return env


@pytest.fixture
def ledger(tmp_path):
    return LitigationLedger(str(tmp_path / "audit.db"), tmp_path / "queue")


def test_the_audit_vocabulary_is_the_frozen_set() -> None:
    assert sorted(AUDIT_TYPE.values()) == sorted(
        f"LITIGATION_TASK_{s}" for s in ("SUBMITTED", "RUNNING", "HELD", "DELIVERED", "FAILED")
    )


def test_the_envelope_normalizes_and_refuses_anything_else() -> None:
    env = validate_envelope(_env())
    assert env["requester"] == "admin@firm.example"
    with pytest.raises(EnvelopeError):
        validate_envelope({**_env(), "extra": 1})
    with pytest.raises(EnvelopeError):
        validate_envelope(_env(trigger="webhook"))
    with pytest.raises(EnvelopeError):
        validate_envelope(_env(trigger="scheduled"))  # a scheduled ref is scheduled:<date>
    assert validate_envelope(_env(trigger="scheduled", message_ref="scheduled:2026-10-08"))
    with pytest.raises(EnvelopeError):
        validate_envelope(_env(scope={"attorney_staff_ids": []}))
    with pytest.raises(EnvelopeError):
        validate_envelope(_env(scope={"attorneys": ["Name"]}))  # names are resolved before the ledger


def test_scope_keys_are_order_free() -> None:
    a = validate_envelope(_env(scope={"attorney_staff_ids": [STAFF, LIBRARY]}))["scope"]
    b = validate_envelope(_env(scope={"attorney_staff_ids": [LIBRARY, STAFF]}))["scope"]
    assert scope_key(a) == scope_key(b) != "all"
    assert scope_key(a) == "staff:" + ",".join(sorted([STAFF, LIBRARY]))  # the key earlier rows carry


def test_a_paralegal_scope_validates_and_keys_apart() -> None:
    p = validate_envelope(_env(scope={"paralegal_staff_ids": [STAFF.upper()]}))["scope"]
    assert p == {"paralegal_staff_ids": [STAFF.lower()]}
    both = validate_envelope(_env(scope={"paralegal_staff_ids": [STAFF], "attorney_staff_ids": [LIBRARY]}))["scope"]
    atty = validate_envelope(_env(scope={"attorney_staff_ids": [LIBRARY]}))["scope"]
    keys = {scope_key(p), scope_key(both), scope_key(atty), scope_key({"all": True})}
    assert len(keys) == 4 and scope_key(both) == f"staff:{LIBRARY.lower()}|paralegal:{STAFF.lower()}"
    for bad in ({"paralegal_staff_ids": []}, {"paralegals": ["Irma"]}, {"all": True, "paralegal_staff_ids": [STAFF]}):
        with pytest.raises(EnvelopeError):
            validate_envelope(_env(scope=bad))


def test_submit_writes_the_row_then_the_queue_file(ledger) -> None:
    task = ledger.submit(_env())
    record = json.loads((ledger.queue_dir / f"{task}.json").read_text())
    assert record["kind"] == "litigation" and record["task_id"] == task
    assert ledger.read(task)["state"] == "queued"


def test_a_held_task_frees_its_scope(ledger) -> None:
    task = ledger.submit(_env())
    with pytest.raises(SubmitRefused):
        ledger.submit(_env(message_ref="<abc2@mail.firm.example>"))
    ledger.record(task, "held", {"reason": "scope_empty: nothing open"})
    assert ledger.submit(_env(message_ref="<abc2@mail.firm.example>"))


def test_a_failed_request_frees_its_email_but_a_live_or_held_one_does_not(ledger) -> None:
    """A&P 2026-10-13: a requested run died (-9) with nothing delivered and
    nothing told; the same email asked again with a narrower scope was refused
    as already queued. FALSIFIER: the old full unique index and unfiltered dup
    lookup refuse the resubmission below."""
    task = ledger.submit(_env())
    with pytest.raises(SubmitRefused):  # queued: still holds the email
        ledger.submit(_env(scope={"paralegal_staff_ids": [STAFF]}))
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "no_verdict: exited -9"})
    again = ledger.submit(_env(scope={"paralegal_staff_ids": [STAFF]}))
    assert again != task and ledger.read(again)["state"] == "queued"
    assert ledger.live_for_ref("<abc1@mail.firm.example>", task) == again
    # The new one holds the email again (held too: held is an answer).
    ledger.record(again, "held", {"reason": "scope_empty: nothing open"})
    with pytest.raises(SubmitRefused):
        ledger.submit(_env(scope={"all": True}))


def test_a_failed_scheduled_run_still_holds_its_date(ledger) -> None:
    """The cron's pre_run may tick again the same day; one scheduled job per
    Pacific date stays the rule even after a failure."""
    ref = "scheduled:2026-10-13"
    task = ledger.submit(_env(trigger="scheduled", message_ref=ref))
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "no_verdict"})
    with pytest.raises(SubmitRefused):
        ledger.submit(_env(trigger="scheduled", message_ref=ref))


def test_an_upgraded_db_drops_the_old_full_index(tmp_path) -> None:
    import sqlite3

    db = str(tmp_path / "audit.db")
    conn = sqlite3.connect(db)
    LitigationLedger(db, tmp_path / "q")  # schema
    conn.execute("DROP INDEX uq_litigation_tasks_request_ref_live")
    conn.execute("CREATE UNIQUE INDEX uq_litigation_tasks_request_ref ON litigation_tasks(request_ref)")
    conn.commit()
    conn.close()
    led = LitigationLedger(db, tmp_path / "q")
    task = led.submit(_env())
    led.record(task, "running", {})
    led.record(task, "failed", {"reason": "x"})
    assert led.submit(_env(scope={"paralegal_staff_ids": [STAFF]})) != task


def test_spend_is_the_delta_and_files_are_metadata_only(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "running", {"cents": 100})
    ledger.record(task, "running", {"cents": 250})
    assert ledger.spend_between("2000-01-01", "2999-01-01") == 250
    files = [{"role": "workbook", "name": "x.xlsx", "size": 9, "sha256": "b" * 64, "file_id": "f", "rows": [1]}]
    row = ledger.record(task, "delivered", {"files": files})
    assert json.loads(row["delivery_json"])["files"][0] == {
        "role": "workbook",
        "name": "x.xlsx",
        "size": 9,
        "sha256": "b" * 64,
        "file_id": "f",
    }
    with pytest.raises(ValueError):
        ledger.record(task, "delivered", {"files": [{"name": "x", "size": -1, "sha256": "b" * 64}]})


def test_the_projection_omits_the_ref_and_scope(ledger) -> None:
    task = ledger.submit(_env())
    out = LitigationLedger.project(ledger.read(task))
    assert out["task_id"] == task and out["file"] is None
    assert "request_ref" not in out and "scope_json" not in out


def test_the_reply_mark_is_once_per_key(ledger) -> None:
    task = ledger.submit(_env())
    assert ledger.mark_replied(task, "1:delivered") is True
    assert ledger.mark_replied(task, "1:delivered") is False
    ledger.unmark_replied(task, "1:delivered")
    assert ledger.mark_replied(task, "1:delivered") is True
