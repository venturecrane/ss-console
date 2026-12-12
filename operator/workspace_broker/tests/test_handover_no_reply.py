"""A request nothing answered goes to the firm's workspace (reason ``no_reply``), seat side.

``workspace_broker/handover.py`` (``KIND_NO_REPLY``), ``smd_owed.hand_over_no_reply`` and the late-reply guard
in ``handover_return.HandoverLedger``. Every value is invented.
"""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from workspace_broker import handover, handover_return, smd_owed, thread_answered
from workspace_broker.tests.test_handover import ledger, proofs  # noqa: F401 - pytest finds the imported fixtures by name

REQUEST = "<CAnoreply1@mail.firm.example>"
OTHER = "<CAnoreply2@mail.firm.example>"


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


def test_a_no_reply_request_is_handed_over_once(ledger, proofs) -> None:
    """FALSIFIER: drop the ``request_no_reply`` row from ``ADMITS`` and nothing is handed over."""
    db, _append, pages = ledger
    proofs(handover.NO_REPLY)
    assert smd_owed.hand_over_no_reply(db, REQUEST) is True
    assert smd_owed.hand_over_no_reply(db, REQUEST) is True  # the next tick: already the workspace's
    (row,) = _rows(db)
    assert (row["kind"], row["taker"], row["reason"]) == (handover.KIND_NO_REPLY, "workspace", "no_reply")
    assert row["deadline_at"]
    assert pages == []  # its opening pages nobody; its could-not and deadline do


def test_off_nothing_is_written_and_the_caller_alarms_smd(ledger, proofs) -> None:
    db, _append, pages = ledger
    proofs("could_not_reply")  # every other reason on, this one off
    assert smd_owed.hand_over_no_reply(db, REQUEST) is False
    assert _rows(db) == [] and pages == []


def test_an_email_smd_already_owes_by_hand_is_not_handed_over(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs(handover.NO_REPLY)
    smd_owed.record(db, append, smd_owed.KIND_HELP, OTHER, "a question")  # unfamiliar_request is off: by hand
    assert smd_owed.hand_over_no_reply(db, OTHER) is False
    assert [r["kind"] for r in _rows(db)] == [smd_owed.KIND_HELP]


def test_a_failed_write_is_not_handed_over(tmp_path, proofs) -> None:
    proofs(handover.NO_REPLY)
    assert smd_owed.hand_over_no_reply(str(tmp_path / "missing" / "audit.db"), REQUEST) is False
    assert smd_owed.hand_over_no_reply(None, REQUEST) is False


def test_the_record_verb_answers_handed(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs(handover.NO_REPLY)
    broker = SimpleNamespace(audit_db_path=db, ledger=SimpleNamespace(append=append))
    request = {"kind": handover.KIND_NO_REPLY, "request_ref": REQUEST}
    got = smd_owed.record_verb(broker, "smd_owed_record", request, 0, None)
    assert got == {"ok": True, "smd_told": False, "handed": True}
    with pytest.raises(ValueError):
        smd_owed.record_verb(broker, "smd_owed_record", {**request, "request_ref": "not-an-id"}, 0, None)


def test_a_late_seat_reply_refuses_the_workspaces_answer(ledger, proofs, monkeypatch) -> None:
    """The seat answered after the row opened: the workspace's delivered answer is refused at send, counted
    from the row's opening, so the firm never gets two answers. FALSIFIER: count from the delivery (as
    every other reason does) and a reply between the opening and the delivery is missed."""
    db, append, _pages = ledger
    proofs(handover.NO_REPLY, handover.COULD_NOT_REPLY)
    smd_owed.hand_over_no_reply(db, REQUEST)
    smd_owed.owe_not_fulfilled(db, append, OTHER, "looking_into")
    rows = {r["request_ref"]: r for r in _rows(db)}
    conn = sqlite3.connect(db)
    with conn:
        conn.execute(handover_return.CREATE_SQL)
        for ref in (REQUEST, OTHER):
            conn.execute(
                "INSERT INTO handover_deliveries (owed_id, delivered_at, form, files_json, text) VALUES (?,?,?,?,?)",
                (rows[ref]["id"], "2999-01-01T00:00:00.000Z", "answer", "[]", "An invented answer."),
            )
    conn.close()
    book = handover_return.HandoverLedger(db)
    no_reply, could_not = book.read(rows[REQUEST]["id"]), book.read(rows[OTHER]["id"])
    assert no_reply is not None and could_not is not None
    assert no_reply["updated_at"] == rows[REQUEST]["created_at"]
    assert could_not["updated_at"] == "2999-01-01T00:00:00.000Z"  # other reasons: unchanged

    seen: list[str] = []

    def sent_since(_ops, _conversation, since):  # the seat's late reply sits between opening and delivery
        seen.append(since)
        return rows[REQUEST]["created_at"] <= since < "2999-01-01T00:00:00.000Z"

    monkeypatch.setattr(thread_answered.msgraph_lookup, "sent_in_conversation_since", sent_since)
    refused = thread_answered.after_finish(None, "Hand-over", "handover_job", no_reply["id"], no_reply, "conv-1")
    assert "second completion reply is refused" in refused
    assert thread_answered.after_finish(None, "Hand-over", "handover_job", could_not["id"], could_not, "conv-2") == ""
