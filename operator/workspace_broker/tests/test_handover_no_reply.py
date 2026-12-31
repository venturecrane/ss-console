"""A request nothing answered goes to the firm's workspace (reason ``no_reply``), seat side.

``workspace_broker/handover.py`` (``KIND_NO_REPLY``), ``smd_owed.hand_over_no_reply`` and the late-reply guard
in ``handover_return.HandedLedger``. Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from workspace_broker import bound_replies, handover, handover_return, smd_owed, thread_answered
from workspace_broker.tests.test_handover import ledger, proofs  # noqa: F401 - pytest finds the imported fixtures by name
from workspace_broker.tests.test_reply_binding import ledger_at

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


def test_an_email_with_a_part_smd_owes_is_handed_over_and_says_so(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs(handover.NO_REPLY)
    smd_owed.record(db, append, smd_owed.KIND_HELP, OTHER, "a question")  # unfamiliar_request is off: by hand
    assert smd_owed.hand_over_no_reply(db, OTHER) is True
    _question, handed = _rows(db)
    assert handed["kind"] == handover.KIND_NO_REPLY
    (note,) = json.loads(handed["envelope_json"])["seat_notes"]
    assert note["text"] == f"SMD answers: {smd_owed.KIND_HELP}"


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


RECEIVED = "2030-01-01T09:00:00Z"
#: A reply sent after the request arrived and before its row opened (a hand reply in Outlook, or the seat's
#: own a moment before the ticker read the index).
REPLIED = "2030-01-01T09:20:00Z"


def test_any_reply_since_the_request_arrived_refuses_the_workspaces_answer(ledger, proofs, monkeypatch) -> None:
    """Counted from the request's arrival, not from the row: a reply in the thread before the row opened,
    or after it, refuses the workspace's answer, so the firm never gets two. A could-not-reply row still
    counts from its delivery. FALSIFIER: count a no_reply row from its delivery or its opening and the
    reply at REPLIED is missed."""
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
    book = handover_return.HandedLedger(db)
    no_reply, could_not = book.read(rows[REQUEST]["id"]), book.read(rows[OTHER]["id"])
    assert no_reply is not None and could_not is not None
    assert no_reply["since_request"] is True and could_not["since_request"] is False

    monkeypatch.setattr(
        thread_answered.msgraph_lookup, "sent_in_conversation_since", lambda _ops, _conv, since: since <= REPLIED
    )
    monkeypatch.setattr(
        thread_answered.msgraph_lookup,
        "sent_ids_in_conversation_since",
        lambda _ops, _conv, since: frozenset({"HAND"} if since <= REPLIED else ()),
    )
    counted = thread_answered.since_request(no_reply, RECEIVED)
    assert counted is not None and counted["updated_at"] == RECEIVED
    refused = thread_answered.after_finish(None, "Hand-over", "handover_job", no_reply["id"], counted, "conv-1")
    assert "second completion reply is refused" in refused
    other = thread_answered.since_request(could_not, RECEIVED)
    assert other == could_not
    assert thread_answered.after_finish(None, "Hand-over", "handover_job", could_not["id"], other, "conv-2") == ""
    # An arrival time the mailbox could not give keeps the row's own opening (never "no check at all").
    unread = thread_answered.since_request(no_reply, "")
    assert unread is not None and unread["updated_at"] == rows[REQUEST]["created_at"]


def test_once_the_workspace_answered_a_late_plain_reply_of_the_seats_is_refused(tmp_path) -> None:
    """The other direction: the workspace's bound reply claims the request email, and the broker's plain
    reply path refuses any later reply to that email (``transmit_verbs.msgraph`` ``reply_unless_bound``)."""
    db = ledger_at(tmp_path)
    assert bound_replies.claimed_for_graph_id(db, "graph-request-1") is False
    assert bound_replies.claim(db, "handover_job:01J0000000000000000000000A", "graph-request-1", REQUEST, "")
    assert bound_replies.claimed_for_graph_id(db, "graph-request-1") is True


MATTER = {"id": "5e6f7a8b-9c0d-4e1f-8a2b-3c4d5e6f7a8b", "number": ""}


def test_the_matter_the_seat_settled_is_on_the_row_and_read_by_the_workspace(ledger, proofs) -> None:
    """Both hand-over kinds the seat opens carry the matter it sent, apart, as the seat's guess: the workspace
    confirms it before anything is prepared from or filed on it."""
    db, append, _pages = ledger
    proofs(handover.NO_REPLY, handover.COULD_NOT_REPLY)
    broker = SimpleNamespace(audit_db_path=db, ledger=SimpleNamespace(append=append))
    for kind, ref in ((handover.KIND_NO_REPLY, REQUEST), (smd_owed.KIND_NOT_FULFILLED, OTHER)):
        request = {"kind": kind, "request_ref": ref, "code": "looking_into", "matter": MATTER}
        smd_owed.record_verb(broker, "smd_owed_record", request, 0, None)
    rows = _rows(db)
    assert [r["kind"] for r in rows] == [handover.KIND_NO_REPLY, smd_owed.KIND_NOT_FULFILLED]
    for row in rows:
        read = handover_return.read_row(db, row["id"])
        assert (read["matter_id"], read["inferred_matter_id"]) == ("", MATTER["id"])


def test_a_malformed_matter_opens_the_row_with_no_matter(ledger, proofs) -> None:
    """The person was already told the Operator will reply in the thread: a matter in a shape the seat cannot
    use never loses the owed row, it only leaves it without a matter. FALSIFIER: raise on the shape and the
    row is never written (the review's reproduction)."""
    db, append, _pages = ledger
    proofs(handover.NO_REPLY, handover.COULD_NOT_REPLY)
    broker = SimpleNamespace(audit_db_path=db, ledger=SimpleNamespace(append=append))
    bad = ({"id": ""}, {"id": "x y"}, {"id": "m1", "number": "a/b"}, {"id": "m1", "other": 1}, ["m1"], "m1")
    for n, matter in enumerate(bad):
        for kind, ref in (
            (handover.KIND_NO_REPLY, f"<CAbadshape{n}@mail.firm.example>"),
            (smd_owed.KIND_NOT_FULFILLED, f"AAMkBADSHAPE{n}="),
        ):
            request = {"kind": kind, "request_ref": ref, "code": "looking_into", "matter": matter}
            smd_owed.record_verb(broker, "smd_owed_record", request, 0, None)
    rows = _rows(db)
    assert len(rows) == 2 * len(bad)
    assert all(handover_return.read_row(db, r["id"])["matter_id"] == "" for r in rows)


def test_no_matter_sent_opens_the_row_as_before(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.NO_REPLY)
    assert smd_owed.hand_over_no_reply(db, REQUEST) is True
    (row,) = _rows(db)
    assert (row["envelope_json"], row["matter_number"]) == (None, "")
    assert handover_return.read_row(db, row["id"])["matter_id"] == ""
