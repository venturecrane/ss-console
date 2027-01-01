"""A change that meets a revision still running waits for it, and runs when it
ends (cause 7, 2026-12-01: the second change went to SMD with nothing queued).

The times are the saved audit's for that thread; every other value is invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import drafting_waiting, smd_owed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker

GATEWAY_PID, AGENT_UID = 4242, 10000
ADMIN = "admin@firm.example"
MATTER = {"id": "b041dd06-30a4-4c1f-912b-27724bd77a64", "number": "900201"}
YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 25
          enabled_classes: 'discovery_response'
"""
#: The thread's emails as the saved audit timed them: the first change, two
#: more while it ran, then it delivered.
FIRST, SECOND, THIRD = "<change-1@mail.firm.example>", "<change-2@mail.firm.example>", "<change-3@mail.firm.example>"
AT = {SECOND: "2026-12-01T17:45:14Z", THIRD: "2026-12-01T17:53:17Z"}


@pytest.fixture
def seat(tmp_path, monkeypatch):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(YAML)
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, tmp_path / "q"), customer_yaml=str(tmp_path / "customer.yaml"), audit_append=writer.append
    )
    delivered: list[str] = []

    def route(envelope, revise_of, _uid):
        # A change email in the thread revises the newest delivered task (the
        # route's own rule, ``drafting_route``); the broker names it when it
        # submits a waiting change.
        if envelope["request_ref"] == "<draft@mail.firm.example>":
            return None
        return {"prior_task_id": revise_of or delivered[-1], "units": []}

    monkeypatch.setattr(broker.drafting, "_route", route)
    return broker, db, tmp_path / "q", delivered


def call(broker, action, *, uid=AGENT_UID, **req):
    return broker.handle({"action": action, **req}, peer_pid=GATEWAY_PID, peer_uid=uid)


def submit(broker, ref, text="Please change response 3."):
    env = {"matter": MATTER, "file_to": None, "requested_by": ADMIN, "request_ref": ref,
           "request_text": text, "document_class": "discovery_response"}  # fmt: skip
    return call(broker, "drafting_task_submit", envelope=env)


def record(broker, task_id, *states):
    for state in states:
        fields = {"folder_id": "f", "delivery": {"files": []}} if state == "delivered" else {}
        if state == "failed":
            fields = {"reason": "audit_unfinished: x"}
        call(broker, "drafting_task_record", uid=0, task_id=task_id, state=state, fields=fields)


def queued(queue: Path) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in queue.glob("*.json") if not p.name.startswith(".")}


def first_revision_running(broker, delivered) -> str:
    draft = submit(broker, "<draft@mail.firm.example>", "Please draft the responses.")["task_id"]
    record(broker, draft, "running", "delivered")
    delivered.append(draft)
    first = submit(broker, FIRST)
    assert first["accepted"] and first["mode"] == "revise", first
    record(broker, first["task_id"], "running")
    return first["task_id"]


def at(monkeypatch, ref):
    monkeypatch.setattr(drafting_waiting, "_iso_utc", lambda: AT[ref])


def test_changes_sent_while_a_revision_runs_wait_and_run_in_order_with_nobody_involved(seat, monkeypatch) -> None:
    """FALSIFIER: refuse the second change (the old ``revision_underway``) and it
    is SMD's by hand with nothing queued; release them together and the third
    revises documents the second has not filed yet."""
    broker, db, queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    second = submit(broker, SECOND, "Also change response 4.")
    at(monkeypatch, THIRD)
    third = submit(broker, THIRD, "And response 7.")
    for got in (second, third):
        assert got["accepted"] is True and got["state"] == "waiting" and got["waiting_for"] == first
        assert got["mode"] == "revise" and "smd_told" not in got
    assert [w["request_ref"] for w in drafting_waiting.waiting_on(broker.drafting.ledger, first)] == [SECOND, THIRD]
    before = set(queued(queue))

    record(broker, first, "delivered")  # 17:54:39Z
    (started,) = set(queued(queue)) - before
    task = queued(queue)[started]
    assert task["message_ref"] == SECOND and task["revise"]["prior_task_id"] == first
    assert task["request_text"] == "Also change response 4."
    assert [w["request_ref"] for w in drafting_waiting.waiting_on(broker.drafting.ledger, started)] == [THIRD]

    before = set(queued(queue))
    record(broker, started, "running", "delivered")
    (last,) = set(queued(queue)) - before
    assert queued(queue)[last]["revise"]["prior_task_id"] == started
    assert drafting_waiting.waiting_on(broker.drafting.ledger, last) == []
    assert smd_owed.open_items(db)["owed"] == []


def test_a_change_waiting_for_a_revision_that_failed_is_owed_and_runs_when_it_is_resumed(seat, monkeypatch) -> None:
    """FALSIFIER: drop it when the first change fails and the resumed revision
    delivers without it; owe nothing and SMD resumes the first change unaware."""
    broker, db, queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    record(broker, first, "failed")
    assert [o["request_ref"] for o in smd_owed.open_items(db)["owed"]] == [SECOND]
    record(broker, first, "failed")  # a second record of the same ending owes nothing twice
    assert len(smd_owed.open_items(db)["owed"]) == 1
    before = set(queued(queue))
    assert call(broker, "drafting_task_resume", uid=0, task_id=first, reason="the audit is fixed", by="pat")["queued"]
    record(broker, first, "running", "delivered")
    (started,) = set(queued(queue)) - before
    assert queued(queue)[started]["message_ref"] == SECOND
    assert smd_owed.open_items(db)["owed"] == []  # the run answered the owed item


def test_the_same_change_sent_twice_while_waiting_is_one_change(seat, monkeypatch) -> None:
    broker, _db, _queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    a, b = submit(broker, SECOND), submit(broker, SECOND)
    assert a["task_id"] == b["task_id"]
    assert len(drafting_waiting.waiting_on(broker.drafting.ledger, first)) == 1


def test_a_waiting_change_the_submit_refuses_is_owed_never_dropped(seat, monkeypatch) -> None:
    """FALSIFIER: drop a refused change and an email the firm sent is never made."""
    broker, db, _queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    monkeypatch.setattr(broker.drafting, "_submit", lambda *_a, **_k: {"ok": True, "accepted": False, "code": "x"})
    record(broker, first, "delivered")
    assert [o["request_ref"] for o in smd_owed.open_items(db)["owed"]] == [SECOND]
    assert drafting_waiting.waiting_on(broker.drafting.ledger, first) == []


def test_a_change_owed_beside_a_task_smd_delivered_by_hand_is_never_made_twice(seat, monkeypatch) -> None:
    """Review 2026-12-02, finding 4: SMD's owed item says make the change by hand
    and record the task delivered. FALSIFIER: submit it again on that delivery and
    the same change is made twice."""
    broker, db, queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    record(broker, first, "failed")
    before = set(queued(queue))
    record(broker, first, "running", "delivered")  # deliver_by_smd's records, with no resume
    assert set(queued(queue)) == before
    assert drafting_waiting.waiting_on(broker.drafting.ledger, first) == []
    assert smd_owed.open_items(db)["owed"] == []


def test_a_change_kept_after_its_task_ended_is_released_at_once(seat, monkeypatch) -> None:
    """Review 2026-12-02, finding 1: the task ended between the broker reading it
    and keeping the change. FALSIFIER: keep it without reading the task's state in
    the same step and it waits for a release that already ran, forever."""
    broker, _db, queue, delivered = seat
    first = first_revision_running(broker, delivered)
    record(broker, first, "delivered")
    env = {"matter": MATTER, "file_to": None, "requested_by": ADMIN, "request_ref": SECOND,
           "request_text": "Also change response 4.", "document_class": "discovery_response"}  # fmt: skip
    assert drafting_waiting.add(broker.drafting.ledger, dict(env), first)[1] == "delivered"
    drafting_waiting.waiting_on(broker.drafting.ledger, first)  # the row a bare add left
    before = set(queued(queue))
    drafting_waiting.keep(broker.drafting, env, first)
    (started,) = set(queued(queue)) - before
    assert queued(queue)[started]["revise"]["prior_task_id"] == first
    assert drafting_waiting.waiting_on(broker.drafting.ledger, first) == []


def test_a_waiting_change_nothing_will_run_is_on_smds_list(seat, monkeypatch) -> None:
    """Finding 1, the other half: a row whose task ended unreleased, or one past
    ``STALE``, is listed with SMD's owed items. FALSIFIER: read only smd_owed and
    the change the firm was told would be made is invisible."""
    from datetime import datetime, timezone

    broker, db, _queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    soon = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)  # 15 m after it was kept
    late = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)  # 12 h 15 m after it was kept
    conn = broker.drafting.ledger._connect()
    try:
        assert drafting_waiting.stranded(conn, soon) == []  # waiting on a running task, inside STALE
        (row,) = drafting_waiting.stranded(conn, late)
    finally:
        conn.close()
    assert row["kind"] == drafting_waiting.KIND and row["request_ref"] == SECOND and first in row["detail"]
    monkeypatch.setattr(drafting_waiting, "run_after", lambda *_a: None)  # a release cut short
    record(broker, first, "delivered")
    assert [o["kind"] for o in smd_owed.open_items(db)["owed"]] == [drafting_waiting.KIND]


def test_a_waiting_change_whose_email_queued_its_own_task_is_done_not_owed(seat, monkeypatch) -> None:
    """Review finding 3: the same email was also submitted as its own task. FALSIFIER:
    owe the ``already_queued`` refusal and SMD is told of a change a task makes."""
    broker, db, _queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    refused = {"ok": True, "accepted": False, "code": drafting_waiting.ALREADY_QUEUED}
    monkeypatch.setattr(broker.drafting, "_submit", lambda *_a, **_k: refused)
    record(broker, first, "delivered")
    assert smd_owed.open_items(db)["owed"] == []
    assert drafting_waiting.waiting_on(broker.drafting.ledger, first) == []


def test_a_waiting_change_refused_when_it_runs_is_owed_by_name(seat, monkeypatch) -> None:
    """Low finding: refused at release after the firm heard the acknowledgment.
    FALSIFIER: owe it with no note and SMD's line does not say the firm was told."""
    broker, db, _queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    refused = {"ok": True, "accepted": False, "code": "allowance_spent"}
    monkeypatch.setattr(broker.drafting, "_submit", lambda *_a, **_k: refused)
    record(broker, first, "delivered")
    (owed,) = smd_owed.open_items(db)["owed"]
    assert "allowance_spent" in owed["detail"] and f"waiting for task {first}" in owed["detail"]


def test_a_release_that_raises_after_the_record_is_finished_by_a_retried_record(seat, monkeypatch) -> None:
    """Low finding: FALSIFIER: let the raise reach the record and a retry of the
    same ending never releases the change."""
    broker, _db, queue, delivered = seat
    first = first_revision_running(broker, delivered)
    at(monkeypatch, SECOND)
    assert submit(broker, SECOND)["state"] == "waiting"
    real = drafting_waiting.release

    def boom(*_a, **_k):
        raise RuntimeError("disk")

    monkeypatch.setattr(drafting_waiting, "release", boom)
    record(broker, first, "delivered")  # the record stands, nothing raised to the runner
    monkeypatch.setattr(drafting_waiting, "release", real)
    before = set(queued(queue))
    record(broker, first, "delivered")
    (started,) = set(queued(queue)) - before
    assert queued(queue)[started]["message_ref"] == SECOND
