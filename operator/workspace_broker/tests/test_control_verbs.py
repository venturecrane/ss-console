"""The request control's broker verbs, on the real broker with a fake mailbox."""

from __future__ import annotations

import base64
import json
import sqlite3
from hashlib import sha256

import pytest

from workspace_broker import bound_replies, control_operator, control_verbs, smd_owed
from workspace_broker.msgraph_ops import MsGraphRefused, MsGraphTransportError

from .test_msgraph_reply_files import PDF, DraftGraph
from .test_reply_binding import (
    ADMIN,
    AGENT_UID,
    GATEWAY_PID,
    GRAPH_ID,
    IMID,
    STRANGER,
    YAML,
    FakeMailbox,
    _broker,
    _rows,
)

ROOT_PID = 7
VERBS = (
    "control_answered",
    "control_file",
    "control_listed",
    "control_mail",
    "control_reply",
    "control_rows",
    "control_sent",
    "control_settle",
)


def ask(broker, action, **request):
    uid = AGENT_UID if action == "control_listed" else 0
    return broker.handle({"action": action, **request}, peer_pid=ROOT_PID, peer_uid=uid)


def listed(broker, control="live", graph_id=GRAPH_ID):
    return ask(
        broker, "control_listed", graph_id=graph_id, internet_message_id=IMID, conversation_id="CONV-1", control=control
    )["said"]


def reply(broker, **over):
    request = {"request_id": "R1", "graph_id": GRAPH_ID, "to": ADMIN, "text": "Filed.\nIt is in the matter.", **over}
    return ask(broker, "control_reply", **request)


@pytest.fixture
def box():
    return FakeMailbox(
        toRecipients=[{"emailAddress": {"address": "operator@firm.example"}}],
        subject="A request",
        body={"contentType": "text", "content": "Please draft it."},
        attachments=[],
        internetMessageHeaders=[{"name": "Auto-Submitted", "value": "no"}],
    )


@pytest.fixture
def broker(tmp_path, box):
    return _broker(tmp_path, box)


def tables(broker):
    with sqlite3.connect(broker.audit_db_path) as conn:
        return {n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_only_the_poller_lists_and_only_root_does_the_rest(broker):
    for verb in VERBS:
        with pytest.raises(PermissionError):
            broker.handle({"action": verb}, peer_pid=GATEWAY_PID, peer_uid=0 if verb == "control_listed" else 1000)


def test_a_seat_that_never_listed_an_email_opens_the_older_paths_row_and_holds_no_table(broker):
    assert smd_owed.record(broker.audit_db_path, broker.ledger.append, "reply_not_fulfilled", IMID, "why")
    assert not {"control_emails", "control_replies"} & tables(broker)


def test_a_live_email_waits_and_a_shadow_one_goes_on(broker):
    assert listed(broker) == "hold"
    assert listed(broker) == "hold"
    assert listed(broker, "shadow", "SHADOW1") == "forward"
    emails = {e["graph_id"]: e for e in ask(broker, "control_rows")["emails"]}
    assert (emails[GRAPH_ID]["control"], emails["SHADOW1"]["control"]) == ("live", "shadow")


def test_an_email_no_loop_looks_at_is_let_go_for_good(broker, monkeypatch):
    assert listed(broker) == "hold"
    late = control_verbs._now() + control_verbs.UNCLAIMED_S + 1
    monkeypatch.setattr(control_verbs, "_now", lambda: late)
    assert listed(broker) == "forward"
    assert ask(broker, "control_rows")["emails"] == []


def test_an_email_the_loop_has_seen_is_not_let_go(broker, monkeypatch):
    listed(broker)
    ask(broker, "control_rows")
    late = control_verbs._now() + control_verbs.UNCLAIMED_S + 1
    monkeypatch.setattr(control_verbs, "_now", lambda: late)
    assert listed(broker) == "hold"


def test_settle_answers_what_was_said_before(broker):
    listed(broker)
    assert ask(broker, "control_settle", graph_id=GRAPH_ID, said="taken", taken_in=True)["was"] == "hold"
    assert listed(broker) == "taken"
    assert ask(broker, "control_settle", graph_id=GRAPH_ID, control="")["was"] == "taken"
    assert ask(broker, "control_rows")["emails"] == []
    assert ask(broker, "control_settle", graph_id="NOBODY", said="forward")["was"] == ""


@pytest.mark.parametrize(("control", "opens"), [("shadow", True), ("live", False)])
def test_the_older_path_opens_no_row_for_a_live_record(broker, monkeypatch, control, opens):
    monkeypatch.setattr(smd_owed.handover, "reason_for", lambda _kind, _code: "could_not_reply")
    listed(broker, control)
    assert smd_owed.record(broker.audit_db_path, broker.ledger.append, "reply_not_fulfilled", IMID, "why")
    with sqlite3.connect(broker.audit_db_path) as conn:
        assert conn.execute("SELECT count(*) FROM smd_owed").fetchone()[0] == int(opens)
    held = [e for e in ask(broker, "control_rows")["emails"] if e["outgrew"]]
    assert bool(held) is not opens


def test_the_conversation_is_read_whole_with_the_words_and_the_people(broker):
    [message] = ask(broker, "control_mail", conversation_id="CONV-1")["messages"]
    assert (message["sender"], message["text"], message["ours"]) == (ADMIN, "Please draft it.", False)
    assert message["recipients"] == ["operator@firm.example"]
    assert ask(broker, "control_mail", graph_id=GRAPH_ID)["headers"] == {"auto-submitted": "no"}


def test_one_reply_goes_with_one_send_record_and_the_next_ask_gets_its_id(broker, box):
    first = reply(broker)["sent_id"]
    assert first
    assert reply(broker)["sent_id"] == first
    assert ask(broker, "control_sent", request_id="R1")["sent_id"] == first
    assert len(box.replies()) == 1
    assert len(_rows(broker, "CONFIRM_SEND_DISPATCHED")) == 1
    assert "<br>" in box.bodies[0]["message"]["body"]["content"]
    assert bound_replies.claimed_for_graph_id(broker.audit_db_path, GRAPH_ID)


def test_the_operators_own_reply_is_refused_after_it(broker, box):
    reply(broker)
    with pytest.raises(MsGraphRefused, match="twice"):
        broker.handle(
            {
                "action": "msgraph_reply",
                "payload": {"message_id": GRAPH_ID, "comment": "Hello."},
                "anchor": {"kind": "graph_message", "graph_message_id": GRAPH_ID},
            },
            peer_pid=GATEWAY_PID,
            peer_uid=AGENT_UID,
        )
    assert len(box.replies()) == 1


def test_a_reply_to_anyone_but_the_sender_is_refused_and_claims_nothing(broker, box):
    with pytest.raises(MsGraphRefused):
        reply(broker, to=STRANGER)
    assert box.replies() == []
    assert ask(broker, "control_sent", request_id="R1")["sent_id"] == ""


def test_a_send_that_did_not_say_but_landed_is_found_and_not_repeated(broker, box):
    box.post_status, box.post_lands_anyway = 503, True
    with pytest.raises(MsGraphTransportError):
        reply(broker)
    box.post_status = None
    assert reply(broker)["sent_id"] == "S"
    assert len(box.sent) == 1


def test_a_send_that_did_not_land_is_sent_again_only_once_settled(broker, box, monkeypatch):
    box.post_status = 503
    with pytest.raises(MsGraphTransportError):
        reply(broker)
    box.post_status = None
    with pytest.raises(MsGraphTransportError, match="settled"):
        reply(broker)
    assert box.sent == []
    late = control_verbs._now() + control_verbs.UNSETTLED_S + 1
    monkeypatch.setattr(control_verbs, "_now", lambda: late)
    assert reply(broker)["sent_id"]
    assert len(box.sent) == 1


def test_a_reply_the_operator_sent_is_seen_and_a_could_not_is_not(broker):
    listed(broker)
    assert ask(broker, "control_answered", graph_id=GRAPH_ID)["sent_id"] == ""
    for could_not, sent_id in ((True, "NO"), (False, "YES")):
        meta = {"in_reply_to": GRAPH_ID, "sent_message_id": sent_id, **({"could_not": "x"} if could_not else {})}
        broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": json.dumps(meta)})
        assert ask(broker, "control_answered", graph_id=GRAPH_ID)["sent_id"] == ("" if could_not else "YES")


def test_what_the_older_path_waits_to_hear_on_is_told_of_the_person_it_asked(broker):
    from workspace_broker.send_as_acts import SendAsStore

    def waiting(sender):
        return ask(broker, "control_answered", graph_id=GRAPH_ID, sender=sender)["waiting"]

    assert waiting(ADMIN) is False
    SendAsStore(broker.audit_db_path)
    with sqlite3.connect(broker.audit_db_path) as conn:
        conn.execute(
            "INSERT INTO send_as_acts (id, created_at, expires_at, status, approver, instructed_by, payload_json, "
            "digest) VALUES ('0a0a0a0a', 0, ?, 'open', ?, ?, '{}', 'd')",
            (control_verbs._now() + 60, ADMIN, ADMIN),
        )
    assert waiting(ADMIN) is True and waiting(STRANGER) is False
    assert "waiting" not in ask(broker, "control_answered", graph_id=GRAPH_ID)


# -- what the older path did, and what it would have written ---------------------------------------------------------


def _own_reply(broker):
    meta = json.dumps({"in_reply_to": GRAPH_ID, "sent_message_id": "OWN"})
    broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": meta})


def test_an_email_the_operator_has_answered_gets_no_second_reply_unless_that_is_known(broker, box):
    listed(broker)
    _own_reply(broker)
    with pytest.raises(control_operator.AnsweredByOperator):
        reply(broker)
    assert not box.replies() and not _rows(broker, "CONFIRM_SEND_DISPATCHED")
    assert reply(broker, also=True)["sent_id"] and len(box.replies()) == 1


def test_an_email_taken_from_the_older_path_is_entered_as_arrived_once(tmp_path, box):
    broker = _broker(tmp_path, box, inbound_row=False)
    listed(broker)
    for _ in range(2):
        ask(broker, "control_settle", graph_id=GRAPH_ID, said="taken", arrived={"sender": ADMIN, "text": "Two lamps."})
    [said] = _rows(broker, "INBOUND_RECEIVED")
    assert (said["vendor_message_id"], said["trust_class"], said["surface"]) == (GRAPH_ID, "internal", "control")
    assert said["sender_key"] and ADMIN not in json.dumps(said) and "lamps" not in json.dumps(said)


def test_an_email_that_asks_nothing_or_was_let_go_first_is_not_entered(tmp_path, box):
    broker = _broker(tmp_path, box, inbound_row=False)
    listed(broker)
    ask(broker, "control_settle", graph_id=GRAPH_ID, said="forward")
    ask(broker, "control_settle", graph_id=GRAPH_ID, said="taken", arrived={"sender": ADMIN, "text": "x"})
    listed(broker, graph_id="OTHER")
    ask(broker, "control_settle", graph_id="OTHER", said="taken")
    assert not _rows(broker, "INBOUND_RECEIVED")


def test_a_note_is_not_bound_to_an_email_the_control_has_answered(broker):
    from workspace_broker.reply_binding import _inbound_turn_did_not_reply

    listed(broker)
    assert _inbound_turn_did_not_reply(str(broker.audit_db_path), GRAPH_ID, "2000") is None
    reply(broker)
    assert "already answered" in str(_inbound_turn_did_not_reply(str(broker.audit_db_path), GRAPH_ID, "2000"))


# -- a reply with the matter's files (ADR 0102) ----------------------------------------------------------------------

STAFF_YAML = YAML + f"matter_file_delivery:\n  recipients:\n    - {ADMIN}\n"


class Drafts(FakeMailbox):
    """The mailbox, with the draft a files reply is built as."""

    def __init__(self, **over):
        super().__init__(**over)
        self.of = DraftGraph(sender=ADMIN)

    def __call__(self, request, timeout=None):
        url = request.full_url
        if "createReply" in url or "/DRAFT1" in url or request.method in ("PATCH", "DELETE"):
            return self.of(request, timeout)
        return super().__call__(request, timeout)


def _put(broker, data):
    sha = sha256(data).hexdigest()
    payload = {"offset": 0, "chunk_b64": base64.b64encode(data).decode(), "final": True, "sha256": sha}
    handle = ask(broker, "control_file", payload=payload)["handle"]
    return {"name": "lamps.pdf", "content_type": "application/pdf", "handle": handle, "sha256": sha}


@pytest.fixture
def drafts(tmp_path, monkeypatch):
    monkeypatch.setenv("SMD_BROKER_ATTACHMENT_SPOOL", str(tmp_path / "attachment-spool"))
    return Drafts(attachments=[])


def test_the_matters_files_go_with_the_one_reply_and_leave_the_spool(tmp_path, drafts):
    broker = _broker(tmp_path, drafts, STAFF_YAML)
    listed(broker)
    file = _put(broker, PDF)
    first = reply(broker, attachments=[file])["sent_id"]
    assert drafts.of.sent and [a["raw"] for a in drafts.of.attachments] == [PDF]
    assert reply(broker)["sent_id"] == first and not drafts.replies()
    assert not list((tmp_path / "attachment-spool").iterdir())


@pytest.mark.parametrize(("yaml_text", "tamper"), [(YAML, ""), (STAFF_YAML, "bytes"), (STAFF_YAML, "cc")])
def test_files_that_may_not_go_send_nothing_and_leave_the_request_its_reply(tmp_path, drafts, yaml_text, tamper):
    broker = _broker(tmp_path, drafts, yaml_text)
    listed(broker)
    drafts.of.tamper = tamper
    with pytest.raises(control_operator.FilesNotSent):
        reply(broker, attachments=[_put(broker, PDF)])
    assert not drafts.of.sent
    assert reply(broker, text="It is in the matter.")["sent_id"] and len(drafts.replies()) == 1
