"""A reply that promises a follow-up is sent only with its owed row written (promise_owed.py, 2026-12-23).

Every value is invented. The broker here is the real one (``test_reply_binding._broker``) on a fake mailbox; the
owed store is the real ``smd_owed``; the no-reply check is the seat's real ``shared.request_answers`` read.
"""

from __future__ import annotations

import sqlite3

import pytest

from shared import reply_could_not, request_answers
from workspace_broker import handover, promise_owed, smd_owed
from workspace_broker.tests.test_reply_binding import (
    YAML,
    AGENT_UID,
    GATEWAY_PID,
    GRAPH_ID,
    IMID,
    FakeMailbox,
    _broker,
    _rows,
)

PROMISE = reply_could_not.LOOK_INTO
#: A could-not reply in other words than the owner's sentence: the variation the incident did not have.
DECLINE = "I could not open the file you named, so nothing is attached yet."
PLAIN = "Here is the summary you asked for."


def _reply(broker, comment: str, **extra) -> dict:
    payload = {"message_id": GRAPH_ID, "comment": comment}
    anchor = {"kind": "graph_message", "graph_message_id": GRAPH_ID}
    return broker.handle(
        {"action": "msgraph_reply", "payload": payload, "anchor": anchor, **extra},
        peer_pid=GATEWAY_PID,
        peer_uid=AGENT_UID,
    )


def _owed(broker) -> list[tuple[str, str, str]]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        return conn.execute("SELECT kind, request_ref, COALESCE(reason, '') FROM smd_owed").fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _break_the_owed_store(monkeypatch) -> None:
    def broken(_db_path: str) -> sqlite3.Connection:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(smd_owed, "_connect", broken)


def _answered(broker) -> set[str]:
    conn = sqlite3.connect(f"file:{broker.audit_db_path}?mode=ro", uri=True)
    try:
        return request_answers.broker_answered(conn, "2000-01-01T00:00:00")
    finally:
        conn.close()


def test_the_classifier_reads_both_promise_forms() -> None:
    assert reply_could_not.metadata(PROMISE).get(reply_could_not.METADATA_KEY)
    assert reply_could_not.metadata(DECLINE).get(reply_could_not.METADATA_KEY)
    assert not reply_could_not.metadata(PLAIN)


def test_only_the_look_into_sentence_opens_a_row_for_a_request_no_tool_took(tmp_path) -> None:
    """Review, 2026-12-30: the router had the Operator write the second sentence when the records tool was missing.
    It opened nothing, so nobody held the promise. The router says the first now
    (tests/matter-records-procedure.test.ts)."""
    broker = _broker(tmp_path, FakeMailbox())
    promised = "We have your request for these records, and they will be sent to you in this thread."
    assert promise_owed.code_of({"comment": promised}) == ""
    _reply(broker, promised)
    assert _owed(broker) == []
    said = "Let me look into that. I'll reply in this thread."
    assert promise_owed.code_of({"comment": said}) == "looking_into"
    _reply(broker, said)
    assert [(k, r) for k, r, _why in _owed(broker)] == [(smd_owed.KIND_NOT_FULFILLED, GRAPH_ID)]


@pytest.mark.parametrize("words", [PROMISE, DECLINE])
def test_a_promising_reply_is_sent_with_its_owed_row_written_first(tmp_path, words) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _reply(broker, words)
    assert len(box.replies()) == 1
    assert [(k, r) for k, r, _why in _owed(broker)] == [(smd_owed.KIND_NOT_FULFILLED, GRAPH_ID)]
    assert GRAPH_ID in _answered(broker)


@pytest.mark.parametrize("words", [PROMISE, DECLINE])
def test_a_promise_whose_row_cannot_be_written_is_not_sent(tmp_path, monkeypatch, words) -> None:
    """FALSIFIER: drop the owe from ``promise_owed.guarded`` and the reply is POSTed with nobody behind it."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _break_the_owed_store(monkeypatch)
    with pytest.raises(promise_owed.PromiseUnrecorded):
        _reply(broker, words)
    assert box.replies() == []
    assert _rows(broker, "CONFIRM_SEND_DISPATCHED") == []
    failed = _rows(broker, "CONFIRM_SEND_FAILED")
    assert [r["outcome"] for r in failed] == ["refused"]


def test_after_the_refusal_the_no_reply_hand_over_still_offers_the_email(tmp_path, monkeypatch) -> None:
    """The real ``broker_answered`` read the no-reply check uses: no dispatch row, so the email is not answered
    and stays due for the hand-over. (A dispatch row, as the incident had, takes it off.)"""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    with monkeypatch.context() as mp:
        _break_the_owed_store(mp)
        with pytest.raises(promise_owed.PromiseUnrecorded):
            _reply(broker, PROMISE)
    assert GRAPH_ID not in _answered(broker)
    # The control: a sent reply is answered, which is what kept the incident's emails off the hand-over.
    _reply(broker, PLAIN)
    assert GRAPH_ID in _answered(broker)


def _no_reply_offers(broker, tmp_path, monkeypatch) -> list[str]:
    """One tick of the seat's real request-card leg over this broker's ledger: the refs it hands over."""
    import time

    from shared import request_cards, request_index
    from shared import smd_owed as seat_owed

    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "requests.db"))
    monkeypatch.setenv("SMD_REQUEST_CARDS_DB_PATH", str(tmp_path / "cards.db"))
    request_index.record_inbound(
        vendor_message_id=GRAPH_ID,
        internet_message_id=IMID,
        sender="admin@firm.example",
        subject="Invented request",
        received_at=time.time() - 45 * 60,
    )
    asked: list[str] = []
    monkeypatch.setattr(seat_owed, "hand_over_no_reply", lambda ref: asked.append(ref) or True)
    request_cards.send_due_cards(
        slug="firm",
        key="k3y",
        url=request_cards.card_url("https://smd.example/api/internal/heartbeat"),
        audit_db_path=broker.audit_db_path,
        post_fn=lambda *_a, **_k: 200,
        store=request_cards.CardStore(),
    )
    return asked


def test_the_seats_request_cards_hand_the_refused_email_over(tmp_path, monkeypatch) -> None:
    """End to end on the seat's own read: after the refusal the NO REPLY leg offers the email to the workspace."""
    broker = _broker(tmp_path, FakeMailbox())
    with monkeypatch.context() as mp:
        _break_the_owed_store(mp)
        with pytest.raises(promise_owed.PromiseUnrecorded):
            _reply(broker, PROMISE)
    assert _no_reply_offers(broker, tmp_path, monkeypatch) == [IMID]


def test_the_seats_request_cards_skip_an_email_the_broker_sent(tmp_path, monkeypatch) -> None:
    """The control (the incident's shape): a dispatch row and no REPLY_SENT, and nothing is offered."""
    broker = _broker(tmp_path, FakeMailbox())
    _reply(broker, PLAIN)
    assert _no_reply_offers(broker, tmp_path, monkeypatch) == []


def test_the_error_code_the_seat_reads_is_the_class_name() -> None:
    from workspace_broker import request_errors

    response = request_errors.error_response_for(promise_owed.PromiseUnrecorded("x"))
    # The seat's ``shared.workspace_broker.request`` reads ``error`` as BrokerError.code; relay.reply_failure maps it.
    assert response["error"] == "PromiseUnrecorded"


def test_a_plain_reply_goes_even_with_the_owed_store_broken(tmp_path, monkeypatch) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _break_the_owed_store(monkeypatch)
    _reply(broker, PLAIN)
    assert len(box.replies()) == 1


def test_on_a_switched_seat_the_promise_is_the_emails_hand_over_row(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.COULD_NOT_REPLY}))
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _reply(broker, PROMISE)
    ((kind, ref, why),) = _owed(broker)
    assert (kind, ref, why) == (smd_owed.KIND_NOT_FULFILLED, GRAPH_ID, handover.COULD_NOT_REPLY)


def test_on_an_unswitched_seat_the_promise_is_smds_owed_item(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset())
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _reply(broker, PROMISE)
    assert _owed(broker) == [(smd_owed.KIND_NOT_FULFILLED, GRAPH_ID, "")]


def _seat_owe(broker) -> bool:
    """The seat's later owe from its REPLY_SENT row (``shared.smd_owed.owe_reply``'s broker verb)."""
    request = {"action": "smd_owed_record", "kind": smd_owed.KIND_NOT_FULFILLED, "request_ref": GRAPH_ID}
    return smd_owed.record_verb(broker, "smd_owed_record", {**request, "code": "looking_into"}, 0, AGENT_UID)[
        "smd_told"
    ]


def test_the_broker_owe_then_the_seats_owe_is_one_row(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    _reply(broker, PROMISE)
    assert _seat_owe(broker) is True
    assert len(_owed(broker)) == 1


def test_the_seats_owe_then_the_broker_owe_is_one_row(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    assert _seat_owe(broker) is True
    _reply(broker, PROMISE)
    assert len(_owed(broker)) == 1 and len(box.replies()) == 1


def test_agentmail_reply_is_guarded_and_other_verbs_are_not(tmp_path, monkeypatch) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    _break_the_owed_store(monkeypatch)
    went: list[dict] = []
    send = promise_owed.guarded(broker, "agentmail_reply", {}, went.append)
    with pytest.raises(promise_owed.PromiseUnrecorded):
        send({"message_id": "<am-1@agentmail.example>", "text": PROMISE})
    assert went == []
    for verb in ("msgraph_send", "agentmail_send"):
        assert promise_owed.guarded(broker, verb, {}, went.append) == went.append


def test_a_promise_with_no_email_to_owe_is_not_sent(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    went: list[dict] = []
    send = promise_owed.guarded(broker, "msgraph_reply", {}, went.append)
    with pytest.raises(promise_owed.PromiseUnrecorded):
        send({"message_id": "", "comment": PROMISE})
    assert went == []


# -- reply_dispatched: the seat asks whether a reply whose answer was lost went


REF = "0123456789abcdef0123456789abcdef"


def _dispatched(broker, ref: str = REF) -> dict:
    return broker.handle({"action": "reply_dispatched", "dispatch_ref": ref}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID)


def test_a_dispatched_reply_is_found_by_its_nonce(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    assert _dispatched(broker)["dispatched"] is False
    _reply(broker, PLAIN, audit_extra={"dispatch_ref": REF})
    answer = _dispatched(broker)
    assert answer["dispatched"] is True
    assert _dispatched(broker, "f" * 32)["dispatched"] is False


def test_only_a_sent_dispatch_of_a_reply_verb_counts(tmp_path) -> None:
    """The same read the seat's ``request_answers.broker_answered`` makes: a row of another verb, or one whose
    outcome is not ``sent``, is no reply that went."""
    import json

    broker = _broker(tmp_path, FakeMailbox())
    for verb, outcome in (("msgraph_send", "sent"), ("msgraph_reply", "refused")):
        meta = {"verb": verb, "outcome": outcome, "dispatch_ref": REF}
        broker.ledger.append(
            {"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "operator", "metadata": json.dumps(meta)}
        )
    assert _dispatched(broker)["dispatched"] is False


def test_a_refused_promise_is_not_found_dispatched(tmp_path, monkeypatch) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    with monkeypatch.context() as mp:
        _break_the_owed_store(mp)
        with pytest.raises(promise_owed.PromiseUnrecorded):
            _reply(broker, PROMISE, audit_extra={"dispatch_ref": REF})
    assert _dispatched(broker)["dispatched"] is False


def test_a_malformed_nonce_is_refused(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    with pytest.raises(Exception):
        _dispatched(broker, "not-a-nonce")


def test_only_the_gateway_may_ask(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    with pytest.raises(PermissionError):
        broker.handle({"action": "reply_dispatched", "dispatch_ref": REF}, peer_pid=7, peer_uid=AGENT_UID)


# -- who is owed: one rule, shared.smd_addresses.owed_to, read by the seat and the broker (review of #4864)

SMD_SENDER = "someone@smd.services"


def _from(address: str) -> FakeMailbox:
    return FakeMailbox(**{"from": {"emailAddress": {"address": address}}})


def _switch_on(monkeypatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda *_a, **_k: True, raising=False)


def test_a_promise_to_smds_own_address_is_sent_and_owes_nothing(tmp_path, monkeypatch) -> None:
    """SMD writing to a switched seat and getting the promise: no owed row, so no hand-over row the workspace
    would work as firm work. The seat's owe_reply skips the same reply by the same rule."""
    _switch_on(monkeypatch)
    box = _from(SMD_SENDER)
    broker = _broker(
        tmp_path, box, YAML.replace("    - '@firm.example'", "    - '@firm.example'\n    - '@smd.services'")
    )
    _reply(broker, PROMISE)
    assert len(box.replies()) == 1
    assert _owed(broker) == []
    from shared import smd_owed as seat_owed

    sent = []
    seat_owed.owe_reply(
        "REPLY_SENT",
        {"could_not": "look_into", "in_reply_to": IMID, "recipient": SMD_SENDER},
        send=lambda p: sent.append(p) or {"ok": True, "smd_told": True},
    )
    assert sent == []


def test_both_sides_read_the_one_rule(tmp_path, monkeypatch) -> None:
    """FALSIFIER of a second copy: the rule turned to "nobody is owed" in its one home changes both sides."""
    from shared import smd_addresses
    from shared import smd_owed as seat_owed

    monkeypatch.setattr(smd_addresses, "owed_to", lambda _r: False)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _reply(broker, PROMISE)
    assert len(box.replies()) == 1 and _owed(broker) == []
    sent = []
    seat_owed.owe_reply(
        "REPLY_SENT",
        {"could_not": "look_into", "in_reply_to": IMID, "recipient": "paralegal@firm.example"},
        send=lambda p: sent.append(p) or {"ok": True, "smd_told": True},
    )
    assert sent == []


def test_the_rule_itself() -> None:
    from shared import smd_addresses

    assert not smd_addresses.owed_to(" Team@SMD.Services ")
    assert not smd_addresses.owed_to("scott@smdurgan.com")
    for owed in ("paralegal@firm.example", "x@smd.services.example", "", None, "@smd.services", "a@b@smd.services"):
        assert smd_addresses.owed_to(owed), owed


def test_a_sender_that_cannot_be_read_is_owed(tmp_path, monkeypatch) -> None:
    from workspace_broker.participant_fence import FenceRefused

    def unreadable(_broker, _channel):
        def resolve(_anchor):
            raise FenceRefused("participants_unverifiable", "invented: the mailbox did not answer")

        return resolve

    monkeypatch.setattr(promise_owed.participant_lookup, "resolver", unreadable)
    box = _from(SMD_SENDER)
    broker = _broker(
        tmp_path, box, YAML.replace("    - '@firm.example'", "    - '@firm.example'\n    - '@smd.services'")
    )
    _reply(broker, PROMISE)
    assert [k for k, _r, _w in _owed(broker)] == [smd_owed.KIND_NOT_FULFILLED]


def test_a_plain_reply_reads_no_sender(tmp_path, monkeypatch) -> None:
    def never(*_a, **_k):
        raise AssertionError("read")

    monkeypatch.setattr(promise_owed, "answers_owed", never)
    box = FakeMailbox()
    _reply(_broker(tmp_path, box), PLAIN)
    assert len(box.replies()) == 1


# -- a promise that did not land says so on its row (review of #4864)


def _details(broker) -> list[str]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        return [r[0] for r in conn.execute("SELECT detail FROM smd_owed")]
    finally:
        conn.close()


def _failed_outcomes(broker) -> list[str]:
    return [r.get("outcome") for r in _rows(broker, "CONFIRM_SEND_FAILED")]


def test_a_promise_whose_answer_was_lost_says_it_may_not_have_reached_them(tmp_path) -> None:
    box = FakeMailbox()
    box.post_status = 503
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _reply(broker, PROMISE)
    assert _failed_outcomes(broker) == ["transport_error"]
    (detail,) = _details(broker)
    assert detail.endswith(promise_owed.UNDELIVERED_UNKNOWN) and detail.count(";") == 1


def test_a_promise_the_vendor_refused_says_it_was_not_sent(tmp_path) -> None:
    """The variation: refused inside the send (a sender this seat may not answer), after the row was written."""
    box = _from("stranger@elsewhere.example")
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _reply(broker, PROMISE)
    assert _failed_outcomes(broker) == ["refused"] and box.replies() == []
    (detail,) = _details(broker)
    assert detail.endswith(promise_owed.UNDELIVERED_SENT)


def test_a_refused_and_a_lost_send_are_told_apart() -> None:
    assert promise_owed.UNDELIVERED_SENT != promise_owed.UNDELIVERED_UNKNOWN
    assert "not sent" in promise_owed.UNDELIVERED_SENT and "may not have reached" in promise_owed.UNDELIVERED_UNKNOWN


def test_a_failed_send_leaves_an_earlier_delivered_promise_as_it_was(tmp_path) -> None:
    """The email was already owed by a promise that went out: a second promise that fails marks nothing."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _reply(broker, PROMISE)
    before = _details(broker)
    box.post_status = 503
    with pytest.raises(Exception):
        _reply(broker, DECLINE)
    assert _details(broker) == before


def test_a_promise_that_went_is_not_marked(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _reply(broker, PROMISE)
    (detail,) = _details(broker)
    assert promise_owed.UNDELIVERED_SENT not in detail and promise_owed.UNDELIVERED_UNKNOWN not in detail
