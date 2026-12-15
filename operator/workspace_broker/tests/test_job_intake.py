"""A firm person's job request goes straight to the firm's workspace at intake (``job_intake.py``, reason
``request``): the email's hand-over row opens and no lane job starts; root's and the scheduled lanes' submits,
and a plain question (which calls no submit), take today's path. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from workspace_broker import handover, job_intake, verbs
from workspace_broker.tests.test_handover import ledger, proofs  # noqa: F401 - pytest finds the imported fixtures by name

GATEWAY = 4242
EMAIL = "<CAjobrequest1@mail.firm.example>"


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='smd_owed'").fetchone():
            return []  # nothing was ever written
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


def _broker(db: str) -> SimpleNamespace:
    return SimpleNamespace(audit_db_path=db, gateway_pid=GATEWAY)


def _submit(lane_calls: list, broker: SimpleNamespace, action: str, pid: int, envelope: dict) -> dict:
    def lane(_broker, act, _request, _pid, _uid):
        lane_calls.append(act)
        return {"ok": True, "accepted": True, "job_id": "JOB-INVENTED"}

    return job_intake.straight_to_workspace(lane)(broker, action, {"action": action, "envelope": envelope}, pid, 1000)


def _envelope(**extra: str) -> dict:
    return {"request_ref": EMAIL, "matter": {"number": "9999-INV"}, "document_class": "memo", **extra}


@pytest.mark.parametrize("action", sorted(job_intake.LANES))
def test_a_job_email_opens_the_row_and_starts_no_lane_job(ledger, proofs, action) -> None:
    """FALSIFIER: drop the wrapper from the submit verb and the lane queues its own job."""
    db, _append, pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    got = _submit(calls, _broker(db), action, GATEWAY, _envelope())
    assert got == {
        "ok": True,
        "accepted": False,
        "code": "handed_to_workspace",
        "handed_to_workspace": True,
        "smd_told": False,
    }
    assert calls == []
    (row,) = _rows(db)
    assert (row["kind"], row["taker"], row["reason"]) == (handover.KIND_JOB_REQUEST, "workspace", "request")
    assert row["request_ref"] == EMAIL and row["deadline_at"]
    # The workspace reads the lane back with the row (its kind and cap there); a matter with no id is not kept.
    assert json.loads(row["envelope_json"]) == {"lane": job_intake.LANES[action]}
    assert pages == []
    # The same email again (a redelivery): still the workspace's, one row, still no lane job.
    assert _submit(calls, _broker(db), action, GATEWAY, _envelope())["handed_to_workspace"] is True
    assert len(_rows(db)) == 1 and calls == []


def test_switch_off_the_lane_takes_it_as_today(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.NO_REPLY)  # every other reason may be on; this one is off
    calls: list = []
    got = _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope())
    assert got["accepted"] is True and calls == ["drafting_job_submit"] and _rows(db) == []


def test_root_and_an_email_with_no_message_id_take_todays_path(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    _submit(calls, _broker(db), "drafting_job_submit", 1, _envelope())  # root, not the gateway
    _submit(calls, _broker(db), "records_job_submit", GATEWAY, _envelope(request_ref=""))
    assert calls == ["drafting_job_submit", "records_job_submit"] and _rows(db) == []


def test_only_the_four_email_submits_are_passed_on() -> None:
    """A plain question calls no submit; the scheduled lanes (negotiation, litigation) are never wrapped."""
    wrapped = {
        v.name
        for v in verbs.VERBS
        if getattr(v.handler, "__wrapped__", None) is not None and v.name.endswith("_job_submit")
    }
    assert (
        wrapped
        == set(job_intake.LANES)
        == {
            "drafting_job_submit",
            "demand_job_submit",
            "records_job_submit",
            "medchron_job_submit",
        }
    )
    for name in ("litigation_job_submit", "negotiation_job_submit", "smd_owed_record"):
        assert getattr(verbs.TABLE[name].handler, "__wrapped__", None) is None


def test_the_firm_seat_has_the_switch_on() -> None:
    from pathlib import Path

    import yaml

    seat = Path(__file__).resolve().parents[2] / "customers" / "ashton-price" / "lane-proofs.yaml"
    assert handover.REQUEST in handover.REASONS
    assert handover.REQUEST in yaml.safe_load(seat.read_text())[handover.SWITCH_KEY]


def test_the_row_keeps_the_matter_the_turn_named_and_the_request_words(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    env = _envelope(matter={"id": "mat-invented-1", "number": "9999-INV"}, request_text="Invented words.")
    _submit([], _broker(db), "demand_job_submit", GATEWAY, env)
    (row,) = _rows(db)
    kept = json.loads(row["envelope_json"])
    want = {
        "lane": "demand",
        "matter": {"id": "mat-invented-1", "number": "9999-INV"},
        "request_text": "Invented words.",
    }
    assert kept == want
