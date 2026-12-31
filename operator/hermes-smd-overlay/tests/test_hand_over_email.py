"""A turn leaves its email to someone else by one call, ``hand_over_email`` (2026-12-30).

The turn's silence was the signal for a day, and three things went wrong with it in review: a closing note whose mark was
one character off went to the person as the reply; an email with one part answered or queued read as answered, and its
other part was lost; and an email only SMD can decide was answered twice. The call owes the email when it is made.
Driven through the reply plugin's hooks, the request cards' tick and one real broker. Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from workspace_broker import smd_owed as broker_owed

from shared import answered_messages, handed_cards, inbound
from shared import request_cards as rc
from shared import request_index as ri
from shared import smd_owed as owed_client
from tests.test_handover_row_matter import GREG, broker  # noqa: F401 - the fixture
from tests.test_reply import relay_mod  # noqa: F401 - the fixture
from tests.test_reply_held_notice import (  # noqa: F401 - _fresh is an autouse fixture
    _author,
    _fresh,
    _held_draft,
)
from tests.test_reply_text_delivery import gate_calls  # noqa: F401 - the fixture

NOTE = "Moved the file to Pat. She also asks which depositions are left, and that is not answered."
RFC = "<ask-1@firm.example>"
VID = "AAMkVendorAsk1=="
SLIPS = [NOTE, f"{NOTE} [SILENT]\n", f"[SILENT]\n{NOTE}", f"{NOTE}\n[SILENT].", "Done."]


@pytest.fixture
def seat(relay_mod, gate_calls):  # noqa: F811
    mod, _d1, sent = relay_mod
    for held in (mod.turn_over._ACTED, mod.turn_over._LEFT, mod.turn_over._OWED):
        held.clear()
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


def _end(mod, text: str) -> None:
    mod.on_post_llm_call(session_id="s-held", assistant_response=text, user_message="")
    mod.on_turn_end(session_id="s-held", completed=True, failed=False)


def _rows(broker) -> list[dict]:  # noqa: F811
    conn = sqlite3.connect(broker.audit_db_path)
    conn.row_factory = sqlite3.Row
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'smd_owed'").fetchone():
            return []  # the broker makes it at the first row
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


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
    """This seat sends a turn's final text as its reply. FALSIFIER: drop ``turn_over.left`` from
    ``_deliver_text_reply`` and each of these is emailed to the person."""
    mod, sent = seat
    _mail()
    assert _call(mod)["handed_over"] is True
    _end(mod, closing)
    assert sent == []
    (row,) = _rows(broker)
    assert (row["request_ref"], row["reason"]) == (RFC, "could_not_reply")
    assert json.loads(row["envelope_json"])["seat_notes"] == [{"request_ref": RFC, "text": NOTE}]
    _tick(broker), _tick(broker, 45)
    assert len(_rows(broker)) == 1, "one row for the email, however often the check looks"


def test_the_same_text_with_no_call_is_the_reply(seat, broker) -> None:  # noqa: F811
    """The control: only the call tells a note from an answer."""
    mod, sent = seat
    _mail()
    _end(mod, "The hearing is set for the ninth.")
    assert len(sent) == 1 and _rows(broker) == []


@pytest.mark.parametrize("done", ["a reply went", "a task was accepted"])
def test_the_part_left_is_owed_whatever_the_turn_sent_or_queued(seat, broker, done) -> None:  # noqa: F811
    """FALSIFIER: leave the hand-over to the NO REPLY check, which reads either email as dealt with."""
    mod, _sent = seat
    _mail()
    conn = sqlite3.connect(broker.audit_db_path)
    now = rc._iso(datetime.now(timezone.utc))
    if done == "a reply went":
        meta = json.dumps({"in_reply_to": VID, "session_id": "s-held"})
        conn.execute(
            "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES ('r1',?,'REPLY_SENT','x',?)",
            (now, meta),
        )
    else:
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
    _call(mod)
    _end(mod, "Done.")
    (row,) = _rows(broker)
    assert (row["request_ref"], row["taker"]) == (RFC, "workspace") and NOTE in row["envelope_json"]


def test_the_row_is_written_before_anything_the_turns_end_sends(seat, broker) -> None:  # noqa: F811
    """An act question code sends at the turn's end is not the email's answer, and makes no second row."""
    mod, _sent = seat
    _mail()
    _call(mod)
    assert len(_rows(broker)) == 1, "owed at the call"
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-held")
    stamp = mod.turn_over.owing(origin, {})
    assert stamp == {"could_not": "looking_into"}
    sent = {"in_reply_to": VID, "recipient": GREG, **stamp}
    mod.turn_over.owe_reply("REPLY_SENT", sent, matter=None)
    assert len(_rows(broker)) == 1
    _end(mod, "")
    assert mod.turn_over.owing(origin, {}) == {}, "the next turn on the email is its own"


def test_a_broker_that_did_not_answer_the_call_is_asked_again_at_the_end(
    seat,
    broker,  # noqa: F811
    monkeypatch,
) -> None:
    mod, _sent = seat
    _mail()
    with monkeypatch.context() as down:
        down.setattr(owed_client, "_request", lambda _p: (_ for _ in ()).throw(TimeoutError()))
        assert _call(mod)["handed_over"] is True
    assert _rows(broker) == []
    _end(mod, "")
    assert [r["request_ref"] for r in _rows(broker)] == [RFC]


def test_a_held_draft_then_a_hand_over_sends_no_failure_line(seat, broker) -> None:  # noqa: F811
    """A seat with ``held_notice``. FALSIFIER: drop ``turn_over.left`` from ``_send_held_line``."""
    mod, sent = seat
    _author(mod, held_notice=True)
    _mail()
    mod.on_pre_llm_call(session_id="s-held", user_message="(prompt)")
    _held_draft(mod, "c1")
    _call(mod)
    _end(mod, "")
    assert sent == [] and len(_rows(broker)) == 1


@pytest.mark.parametrize("key", [VID.strip("<>"), RFC.strip("<>")], ids=["graph id", "rfc id"])
def test_an_email_only_smd_can_decide_goes_to_nobody_else(seat, broker, key) -> None:  # noqa: F811
    """The broker keys that row on whichever of the email's ids sorts first (``ops_owed._pass``). FALSIFIER: match
    the row by one id, and the workspace answers an ask SMD then decides."""
    mod, _sent = seat
    _mail()
    assert broker_owed.record(
        broker.audit_db_path, broker.ledger.append, broker_owed.KIND_OPS, key, "an ask", envelope={}
    )
    _end(mod, "[SILENT]")
    assert _tick(broker) == [] and _tick(broker, 45) == []
    assert [r["kind"] for r in _rows(broker)] == [broker_owed.KIND_OPS]
    assert handed_cards.KIND_OPS == broker_owed.KIND_OPS


def test_on_a_seat_with_no_workspace_smds_card_carries_the_note(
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
    assert row["taker"] != "workspace" and sent == []
    (card,) = _tick(broker)
    assert (card["kind"], card["reply_text"]) == ("no_reply", NOTE)


def test_a_call_that_names_nothing_left_or_answers_no_email_hands_nothing_over(
    seat,
    broker,  # noqa: F811
) -> None:
    mod, _sent = seat
    _mail()
    assert _call(mod, note="  ")["handed_over"] is False
    assert _call(mod, session="s-a-schedule")["handed_over"] is False
    assert _rows(broker) == [] and not mod.turn_over.left(VID)
