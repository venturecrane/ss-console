"""An email the Operator's turn handed over has one holder in the broker, whatever else it owes for that email
(``email_handed.hand_over_email``, 2026-12-30). The real broker on a fake mailbox. Every value is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker import handover, ops_owed, seat_note, smd_owed
from workspace_broker.email_ref import email_ref
from workspace_broker.msgraph_ops import MsGraphRefused
from workspace_broker.tests.test_promise_owed import PLAIN, PROMISE, _reply
from workspace_broker.tests.test_reply_binding import AGENT_UID, GRAPH_ID, IMID, FakeMailbox, _broker

NOTE = "She also asks which depositions are left, and that is not answered."


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.COULD_NOT_REPLY, handover.NO_REPLY}))
    box = FakeMailbox()
    return _broker(tmp_path, box), box


def _hand(broker, ref: str = IMID, text: str = NOTE, graph_id: str = GRAPH_ID) -> bool:
    request = {"kind": smd_owed.KIND_HANDED, "request_ref": ref, "request_graph_id": graph_id, "text": text}
    return smd_owed.record_verb(broker, "smd_owed_record", request, 0, AGENT_UID)["smd_told"]


def _rows(broker) -> list[sqlite3.Row]:
    conn = smd_owed._connect(broker.audit_db_path)
    try:
        return conn.execute("SELECT * FROM smd_owed ORDER BY created_at").fetchall()
    finally:
        conn.close()


def _end(broker, column: str, value: str) -> None:
    conn = sqlite3.connect(broker.audit_db_path)
    with conn:
        conn.execute(f"UPDATE smd_owed SET {column} = ?", (value,))  # noqa: S608 - the column is a name written in this test
    conn.close()


@pytest.mark.parametrize(
    ("rfc", "transport", "one"),
    [
        (IMID, GRAPH_ID, IMID),
        (IMID.strip("<>"), GRAPH_ID, IMID),
        (f" {IMID} ", "", IMID),
        ("", GRAPH_ID, GRAPH_ID),
        ("", "", ""),
        ("", IMID.strip("<>"), IMID),  # a transport whose own id is the RFC one
    ],
)
def test_the_one_id(rfc, transport, one) -> None:
    assert email_ref(rfc, transport) == one


def test_every_insert_is_under_the_one_id_with_the_mailboxs_beside_it(desk) -> None:
    broker, _box = desk
    assert smd_owed.record(
        broker.audit_db_path, broker.ledger.append, smd_owed.KIND_HELP, IMID.strip("<>"), "x", request_graph_id=GRAPH_ID
    )
    (row,) = _rows(broker)
    assert (row["request_ref"], row["request_graph_id"]) == (IMID, GRAPH_ID)


@pytest.mark.parametrize("message", [PLAIN, PROMISE])
def test_the_broker_refuses_the_seats_reply_to_an_email_handed_over(desk, message) -> None:
    """The seat's own record goes with its process; this one does not. FALSIFIER: drop the check in
    ``transmit_verbs.msgraph`` and a reply released after a restart answers the person beside the workspace."""
    broker, box = desk
    assert _hand(broker) is True
    with pytest.raises(MsGraphRefused, match="handed over"):
        _reply(broker, message)
    assert box.replies() == [] and len(_rows(broker)) == 1


def test_an_email_not_handed_over_or_whose_item_has_closed_is_replied_to(desk) -> None:
    broker, box = desk
    assert _hand(broker, "<CAanother@mail.firm.example>", graph_id="AAMkANOTHER0000000001=") is True
    _reply(broker, PLAIN)
    assert _hand(broker) is True
    _end(broker, "closed_at", "2031-01-01T00:00:00.000Z")
    _reply(broker, PLAIN)
    assert len(box.replies()) == 2


def test_a_hand_over_with_no_rfc_id_is_the_same_email_by_the_mailboxs(desk) -> None:
    broker, _box = desk
    assert _hand(broker, GRAPH_ID) is True and _hand(broker, IMID, "And the third letter.") is True
    (row,) = _rows(broker)
    said = " ".join(n["text"] for n in json.loads(row["envelope_json"])[seat_note.KEY])
    assert NOTE in said and "And the third letter." in said


def test_a_row_smd_already_has_back_keeps_the_note_and_nobody_is_told_twice(desk) -> None:
    broker, _box = desk
    assert _hand(broker, text="The first part.") is True
    (row,) = _rows(broker)
    assert handover.end_could_not(broker.audit_db_path, broker.ledger.append, row["id"], "needs_firm_input") is True
    assert _hand(broker) is True
    (row,) = _rows(broker)
    assert row["taker"] == handover.TAKER_SMD and NOTE in row["envelope_json"]


def test_the_lines_naming_smds_parts_outlive_the_cut_and_are_said_once(desk) -> None:
    broker, _box = desk
    line = f"SMD answers: {smd_owed.KIND_OPS}"
    assert smd_owed.record(broker.audit_db_path, broker.ledger.append, smd_owed.KIND_OPS, GRAPH_ID, "x")
    assert _hand(broker, text="word " * 2000) is True
    assert seat_note.keep(broker.audit_db_path, IMID, "The closing text.") is True
    row = _rows(broker)[-1]
    (note,) = json.loads(row["envelope_json"])[seat_note.KEY]
    assert note["text"].splitlines()[-1] == line and note["text"].count(line) == 1
    assert "word" not in row["detail"], "the hand-over row's line, which its deadline pages with, quotes no note"


def test_a_part_a_later_release_named_is_said_in_this_ones_word_once(desk) -> None:
    broker, _box = desk
    smd_owed.record(broker.audit_db_path, broker.ledger.append, "drafting_job_stopped", IMID, "one")
    _end(broker, "kind", "drafting_task_stopped")
    smd_owed.record(broker.audit_db_path, broker.ledger.append, "drafting_job_stopped", IMID, "two")
    assert _hand(broker) is True
    (note,) = json.loads(_rows(broker)[-1]["envelope_json"])[seat_note.KEY]
    assert note["text"].splitlines()[2:] == ["SMD answers: drafting_job_stopped"]


@pytest.mark.parametrize("kind", sorted(smd_owed.RULE_KINDS))
def test_an_item_about_a_rule_is_no_part_of_the_reply(desk, kind) -> None:
    broker, _box = desk
    smd_owed.record(broker.audit_db_path, broker.ledger.append, kind, IMID, "a rule")
    assert _hand(broker) is True
    assert "SMD answers" not in _rows(broker)[-1]["envelope_json"]


def test_a_note_that_says_nothing_hands_nothing_over(desk) -> None:
    broker, _box = desk
    assert _hand(broker, text="  ") is False and _rows(broker) == []


def test_an_operations_item_keyed_without_brackets_before_the_release_is_still_the_emails(desk) -> None:
    """A row open at release, as ``ops_owed`` wrote it. Goes with the match in ``email_ref._ids``, 8 days after."""
    broker, _box = desk
    smd_owed.record(broker.audit_db_path, broker.ledger.append, ops_owed.KIND, IMID, "x")
    _end(broker, "request_ref", IMID.strip("<>"))
    assert _hand(broker) is True
    assert "SMD answers: ops_request" in _rows(broker)[-1]["envelope_json"]
