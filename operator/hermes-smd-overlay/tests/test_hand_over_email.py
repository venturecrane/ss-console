"""A turn leaves its email to someone else by one call, ``hand_over_email`` (2026-12-30).

ONE HOLDER. The call opens the email's one handed request row (``email_handed``) whatever other items the email has, puts the
note on it, and closes the seat's own way to answer: a task, or an item SMD has, says that somebody is on one part of the
email, never who sends its reply. Driven through the reply plugin's hooks, the request cards' tick and one real broker.
Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from core.gatekeeper import inbound

from shared import answered_messages, whole_email
from shared import request_cards as rc
from shared import request_index as ri
from shared import smd_owed as owed_client
from tests.test_handover_row_matter import GREG, broker  # noqa: F401 - the fixture
from tests.test_reply import _draft, relay_mod  # noqa: F401 - relay_mod is a fixture
from tests.test_reply_held_notice import (  # noqa: F401 - _fresh is an autouse fixture
    _author,
    _fresh,
    _held_draft,
)
from tests.test_reply_text_delivery import gate_calls  # noqa: F401 - the fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import (
    smd_owed as broker_owed,  # noqa: E402 - after the operator tree is on the path
)

NOTE = "Moved the file to Pat. She also asks which depositions are left, and that is not answered."
RFC = "<ask-1@firm.example>"
VID = "AAMkVendorAsk1=="
SLIPS = [NOTE, f"{NOTE} [SILENT]\n", f"[SILENT]\n{NOTE}", f"{NOTE}\n[SILENT].", "Done."]


@pytest.fixture
def seat(relay_mod, gate_calls):  # noqa: F811
    mod, _d1, sent = relay_mod
    for held in (mod.turn_over._ACTED, mod.turn_over._OWED):
        held.clear()
    whole_email._reset_for_tests()
    answered_messages._reset_for_tests()
    return mod, sent


def _mail(session: str = "s-held") -> None:
    assert ri.record_inbound(vendor_message_id=VID, internet_message_id=RFC, sender=GREG)
    inbound.SESSION_INBOUND_ORIGIN.record(
        session,
        inbound.InboundOrigin(
            sender_address=GREG, message_id=VID, inbox_id="inbox_x", internet_message_id=RFC
        ),
    )
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt(session, VID)


def _call(mod, note: str = NOTE, session: str = "s-held") -> dict:
    return json.loads(mod.turn_over.hand_over({"note": note}, session_id=session))


def _end(mod, text: str, completed: bool = True) -> None:
    mod.on_post_llm_call(session_id="s-held", assistant_response=text, user_message="")
    mod.on_turn_end(session_id="s-held", completed=completed, failed=not completed)


def _rows(broker) -> list[dict]:  # noqa: F811
    conn = sqlite3.connect(broker.audit_db_path)
    conn.row_factory = sqlite3.Row
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'smd_owed'").fetchone():
            return []  # the broker makes it at the first row
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


def _held(broker) -> dict:  # noqa: F811
    """The email's one handed request row, which the firm's workspace has."""
    (row,) = [r for r in _rows(broker) if r["reason"]]
    assert (row["request_ref"], row["taker"], row["closed_at"]) == (RFC, "workspace", None)
    return row


def _note(row: dict) -> str:
    """What the row tells whoever finishes the email."""
    (note,) = json.loads(row["envelope_json"])["seat_notes"]
    assert note["request_ref"] == RFC
    return note["text"]


def _smd_has(broker, kind: str, ref: str = RFC) -> None:  # noqa: F811
    """SMD was told about a part of the email."""
    assert broker_owed.record(
        broker.audit_db_path, broker.ledger.append, kind, ref, "a part of the ask", envelope={}
    )


def _task(broker) -> None:  # noqa: F811
    """A task was accepted for a part of the email, and has yet to run."""
    conn = sqlite3.connect(broker.audit_db_path)
    now = rc._iso(datetime.now(timezone.utc))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS drafting_tasks (id TEXT, created_at TEXT, updated_at TEXT, state TEXT,"
        " reason TEXT, request_ref TEXT, matter_number TEXT, attempt INTEGER)"
    )
    conn.execute(
        "INSERT INTO drafting_tasks (id, created_at, updated_at, state, reason, request_ref, matter_number,"
        " attempt) VALUES ('j',?,?,'queued','',?,'',1)",
        (now, now, RFC),
    )
    conn.commit()
    conn.close()


def _broker_down(monkeypatch):
    down = monkeypatch.context()
    patch = down.__enter__()
    patch.setattr(owed_client, "_request", lambda _p: (_ for _ in ()).throw(TimeoutError()))
    return down


def _tick(broker, minutes: float = 2) -> list[dict]:  # noqa: F811
    """The gate's tick that long from now: the cards SMD is sent."""
    sent: list[dict] = []

    def post(_url, _headers, body, _timeout):
        sent.append(json.loads(body))
        return 200

    rc.send_due_cards(
        slug="acme",
        key="k",
        url="https://console.example/card",
        audit_db_path=broker.audit_db_path,
        post_fn=post,
        now_fn=lambda: (datetime.now(timezone.utc) + timedelta(minutes=minutes)).timestamp(),
    )
    return sent


@pytest.mark.parametrize("closing", SLIPS)
def test_a_handed_over_turns_text_is_never_sent(seat, broker, closing) -> None:  # noqa: F811
    """This seat sends a turn's final text as its reply. FALSIFIER: do not set the ``whole_email`` record at the
    call, and each of these is emailed to the person."""
    mod, sent = seat
    _mail()
    assert _call(mod)["handed_over"] is True
    assert _note(_held(broker)) == NOTE, "the note is on the row at the call"
    _end(mod, closing)
    assert sent == []
    assert _note(_held(broker)).startswith(NOTE)
    _tick(broker), _tick(broker, 45)
    assert len(_rows(broker)) == 1, "one row for the email, however often the check looks"


def test_the_same_text_with_no_call_is_the_reply(seat, broker) -> None:  # noqa: F811
    """The control: only the call tells a note from an answer."""
    mod, sent = seat
    _mail()
    _end(mod, "The hearing is set for the ninth.")
    assert len(sent) == 1 and _rows(broker) == []


# The review's six faults, each a test.


@pytest.mark.parametrize("kind", [broker_owed.KIND_OPS, broker_owed.KIND_RECORDS])
def test_an_item_smd_has_never_swallows_the_hand_over(seat, broker, kind) -> None:  # noqa: F811
    """Fault 1. FALSIFIER: write the row through ``owe_not_fulfilled``, whose first rule is "any open item: write
    nothing", and the call answers handed with no row anywhere."""
    mod, sent = seat
    _mail()
    _smd_has(broker, kind)
    assert _call(mod)["handed_over"] is True
    _end(mod, "")
    row = _held(broker)
    assert row["kind"] == "email_handed" and NOTE in _note(row)
    assert sent == [] and len(_rows(broker)) == 2


@pytest.mark.parametrize("ref", [RFC, RFC.strip("<>"), VID], ids=["rfc", "no brackets", "graph"])
def test_the_part_smd_has_is_named_on_the_note_whatever_id_its_item_is_under(
    seat,
    broker,  # noqa: F811
    ref,
) -> None:
    """Fault 2, and the note's fixed line. FALSIFIER: compare one spelling of the email's id, and whoever finishes the
    email is not told that SMD answers a part of it."""
    mod, _sent = seat
    _mail()
    _smd_has(broker, broker_owed.KIND_OPS, ref)
    _call(mod)
    assert _note(_held(broker)).splitlines()[-1] == "SMD answers: ops_request"


def test_a_reply_drafted_after_the_hand_over_is_not_sent(seat, broker) -> None:  # noqa: F811
    """Fault 3, and the design's example 6: the turn hands the email and then drafts "On it". Refused before the call, and
    by the relay for a draft that was made all the same. FALSIFIER: keep the handed request in a record of its own."""
    mod, sent = seat
    _mail()
    _call(mod)
    on_it = {
        "tool_name": "mcp_agentmail_create_draft",
        "args": _draft([GREG], text="On it."),
        "session_id": "s-held",
        "tool_call_id": "c-late",
    }
    mod.on_post_tool_call(**on_it)
    assert sent == []
    assert mod.on_pre_tool_call(**on_it)["action"] == "block"
    _end(mod, "")
    assert sent == [] and len(_rows(broker)) == 1


@pytest.mark.parametrize("beside", ["an item SMD has", "a task", "a reply", "nothing"])
def test_a_hand_over_the_broker_never_took_is_made_at_the_next_tick(
    seat,
    broker,  # noqa: F811
    monkeypatch,
    beside,
) -> None:
    """Faults 4, 5 and 6: the broker is down at the call and at the turn's end, and something else stands beside the
    email. FALSIFIER: read any of the three as the email being dealt with, and the part left is never handed."""
    mod, _sent = seat
    _mail()
    if beside == "an item SMD has":
        _smd_has(broker, broker_owed.KIND_OPS)
    elif beside == "a task":
        _task(broker)
    elif beside == "a reply":
        conn = sqlite3.connect(broker.audit_db_path)
        conn.execute(
            "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES ('r1',?,'REPLY_SENT','x',?)",
            (rc._iso(datetime.now(timezone.utc)), json.dumps({"in_reply_to": VID})),
        )
        conn.commit()
        conn.close()
    down = _broker_down(monkeypatch)
    assert _call(mod)["handed_over"] is True
    _end(mod, "")
    down.__exit__(None, None, None)
    assert not [r for r in _rows(broker) if r["reason"]]
    cards = _tick(broker)
    assert "no_reply" not in [c["kind"] for c in cards]
    assert NOTE in _note(_held(broker))
    before = len(_rows(broker))
    _tick(broker, 45)
    assert len(_rows(broker)) == before


# The design's examples.


def test_a_document_and_a_question_are_one_row_and_nothing_from_the_seat(
    seat,
    broker,  # noqa: F811
    tmp_path,
) -> None:
    """Example 3: "draft the notice and tell me why Tuesday's filing bounced". The notice went at intake; the question
    joins the same row, at the call. FALSIFIER: keep the note for the turn's end, which a dead turn never has."""
    mod, sent = seat
    _mail()
    proofs = tmp_path / "proofs" / "kind-proofs.yaml"
    proofs.write_text(proofs.read_text() + "  - request\n")
    assert broker_owed.record(
        broker.audit_db_path,
        None,
        "job_request",
        RFC,
        "passed on at intake",
        page=False,
        envelope={"work_kind": "drafting", "request_text": "Invented words."},
    )
    _call(mod)
    row = _held(broker)
    assert row["kind"] == "job_request" and _note(row) == NOTE
    _end(mod, "I could not tell why it bounced.")
    assert sent == [] and len(_rows(broker)) == 1


def test_an_allowance_for_smd_and_a_question_for_the_workspace(seat, broker) -> None:  # noqa: F811
    """Example 4: SMD's decision answers the allowance; the fax number is the workspace's, once, and its note says what
    SMD answers."""
    mod, sent = seat
    _mail()
    _smd_has(broker, broker_owed.KIND_OPS, VID)
    _call(mod, note="They also ask for our fax number, which I do not have.")
    _end(mod, "[SILENT]")
    note = _note(_held(broker))
    assert "fax number" in note and "SMD answers: ops_request" in note
    assert sent == []


def test_papers_with_smd_and_a_question_left_over(seat, broker) -> None:  # noqa: F811
    """Example 5."""
    mod, sent = seat
    _mail()
    _smd_has(broker, broker_owed.KIND_RECORDS)
    _call(mod, note="They also ask when the hearing is, and the calendar does not say.")
    _end(mod, "")
    note = _note(_held(broker))
    assert "the hearing" in note and "SMD answers: records_not_handed" in note
    assert sent == []


@pytest.mark.parametrize("died", ["with the gateway", "by itself"])
@pytest.mark.parametrize("beside", ["an item SMD has", "a task"])
def test_a_turn_that_died_after_one_part_is_handed_over(seat, broker, beside, died) -> None:  # noqa: F811
    """Example 7: an operations request is recorded and the gateway dies. Nobody judged the rest of the email, so the
    next tick hands it over, naming what SMD has. The variation this was not built from: the turn failed without the
    gateway, with a task accepted. FALSIFIER: read the item, or the task, as the email being dealt with."""
    mod, _sent = seat
    _mail()
    _smd_has(broker, broker_owed.KIND_OPS, VID) if beside == "an item SMD has" else _task(broker)
    if died == "with the gateway":
        ri.mark_turns_lost([VID])
    else:
        mod.on_turn_end(session_id="s-held", completed=False, failed=True)
    _tick(broker)
    row = _held(broker)
    assert row["kind"] == "request_no_reply"
    if beside == "an item SMD has":
        assert _note(row) == "SMD answers: ops_request"


@pytest.mark.parametrize("beside", [VID, RFC, RFC.strip("<>"), "a task"])
def test_a_turn_that_ended_itself_left_the_email_to_what_it_started(seat, broker, beside) -> None:  # noqa: F811
    """The control: the turn finished, said nothing was left, and SMD or a task has the ask."""
    mod, _sent = seat
    _mail()
    _task(broker) if beside == "a task" else _smd_has(broker, broker_owed.KIND_OPS, beside)
    _end(mod, "[SILENT]")
    assert _tick(broker) == [] and _tick(broker, 45) == []
    assert not [r for r in _rows(broker) if r["reason"]]


def test_an_ask_smd_decided_is_not_answered_again(seat, broker) -> None:  # noqa: F811
    """SMD's decision is its own letter, not a reply to the email. FALSIFIER: count only an open item, and the firm's
    workspace answers the ask the moment SMD has decided it."""
    mod, _sent = seat
    _mail()
    _smd_has(broker, broker_owed.KIND_OPS)
    _end(mod, "[SILENT]")
    conn = sqlite3.connect(broker.audit_db_path)
    conn.execute("UPDATE smd_owed SET closed_at = ?", (rc._iso(datetime.now(timezone.utc)),))
    conn.commit()
    conn.close()
    assert _tick(broker) == [] and len(_rows(broker)) == 1


def test_a_broker_that_did_not_answer_the_call_is_asked_again_at_the_end(
    seat,
    broker,  # noqa: F811
    monkeypatch,
) -> None:
    mod, _sent = seat
    _mail()
    down = _broker_down(monkeypatch)
    assert _call(mod)["handed_over"] is True
    down.__exit__(None, None, None)
    assert _rows(broker) == []
    _end(mod, "")
    assert NOTE in _note(_held(broker))


def test_a_held_draft_then_a_hand_over_sends_no_failure_line(seat, broker) -> None:  # noqa: F811
    """A seat with ``held_notice``: the failure line is not the email's answer."""
    mod, sent = seat
    _author(mod, held_notice=True)
    _mail()
    mod.on_pre_llm_call(session_id="s-held", user_message="(prompt)")
    _held_draft(mod, "c1")
    _call(mod)
    _end(mod, "")
    assert sent == [] and len(_rows(broker)) == 1


def test_a_second_call_adds_to_the_first(seat, broker) -> None:  # noqa: F811
    mod, _sent = seat
    _mail()
    _call(mod), _call(mod, note="And the third letter could not be opened.")
    assert _note(_held(broker)) == f"{NOTE}\n\nAnd the third letter could not be opened."


def test_an_email_whose_hand_over_has_ended_goes_to_smd_with_the_note(seat, broker) -> None:  # noqa: F811
    """One handed request per email: what is left after it ended is SMD's, told once, never dropped."""
    mod, _sent = seat
    _mail()
    _call(mod, note="The first part.")
    conn = sqlite3.connect(broker.audit_db_path)
    conn.execute(
        "UPDATE smd_owed SET closed_at = '2031-01-01T00:00:00.000Z', closed_why = 'delivered'"
    )
    conn.commit()
    conn.close()
    _call(mod)
    _call(mod)
    (left,) = [r for r in _rows(broker) if not r["closed_at"]]
    assert (left["kind"], left["reason"], left["taker"]) == ("email_handed", "", "")
    assert NOTE in _note(left)


def test_on_a_seat_with_no_workspace_smd_has_the_email_with_the_note_and_is_told_once(
    seat,
    broker,  # noqa: F811
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(tmp_path / "none"))
    mod, sent = seat
    _mail()
    _call(mod)
    _end(mod, "")
    (row,) = _rows(broker)
    assert (row["kind"], row["taker"]) == ("email_handed", "") and NOTE in _note(row)
    assert NOTE[:40] in row["detail"] and sent == []
    conn = sqlite3.connect(broker.audit_db_path)
    paged = conn.execute(
        "SELECT metadata FROM audit_log WHERE action_type = 'DELIVERY_PROOF_FAILED'"
    )
    (told,) = [m for (m,) in paged]
    conn.close()
    assert "Pat" not in told, "the audit log keeps no words of the email"
    assert _tick(broker) == [] and _tick(broker, 45) == [], "no second alert"


def test_a_call_that_names_nothing_left_or_answers_no_email_hands_nothing_over(
    seat,
    broker,  # noqa: F811
) -> None:
    mod, sent = seat
    _mail()
    assert _call(mod, note="  ")["handed_over"] is False
    assert _call(mod, session="s-a-schedule")["handed_over"] is False
    assert _rows(broker) == []
    _end(mod, "The hearing is set for the ninth.")
    assert len(sent) == 1


def test_an_email_with_no_rfc_id_is_handed_over_under_the_mailboxs(seat, broker) -> None:  # noqa: F811
    """FALSIFIER: hold the email by its RFC id alone, and one without it is neither held nor given its note."""
    mod, sent = seat
    origin = inbound.InboundOrigin(sender_address=GREG, message_id=VID, inbox_id="inbox_x")
    assert ri.record_inbound(vendor_message_id=VID, sender=GREG)
    inbound.SESSION_INBOUND_ORIGIN.record("s-held", origin)
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt("s-held", VID)
    _call(mod)
    _end(mod, "The closing words.")
    (row,) = _rows(broker)
    (note,) = json.loads(row["envelope_json"])["seat_notes"]
    assert row["request_ref"] == VID and NOTE in note["text"] and "closing words" in note["text"]
    assert sent == []


def test_a_look_into_reply_and_the_hand_over_after_it_are_one_row(seat, broker) -> None:  # noqa: F811
    """The reply's row was keyed on the mailbox's id and the handed request's on the RFC id: two rows for one email.
    FALSIFIER: send no RFC id from ``turn_over.owe_reply``."""
    mod, _sent = seat
    _mail()
    said = {"could_not": "looking_into", "in_reply_to": VID, "recipient": GREG}
    mod.turn_over.owe_reply("REPLY_SENT", said, matter=None)
    (row,) = _rows(broker)
    assert (row["request_ref"], row["request_graph_id"]) == (RFC, VID)
    _call(mod)
    assert len(_rows(broker)) == 1 and NOTE in _note(_held(broker))


def test_the_one_id_is_the_brokers() -> None:
    from workspace_broker import email_ref as brokers

    for rfc, transport in ((RFC, VID), (RFC.strip("<>"), ""), ("", VID), ("", RFC), ("", "")):
        assert owed_client.email_ref(rfc, transport) == brokers.email_ref(rfc, transport)
