"""A rule stated on a seat whose mailbox is AgentMail: recorded by the seat and by SMD on the same checks as on a
Microsoft 365 seat (test_rule_record_stated.py, test_rule_record_by_smd.py). Every value is synthetic."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as smd
import test_rule_record_stated as st
import test_staff_rules as staff
from test_agentmail_send import _Response
from test_rule_retire_by_smd import seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import desk, roster  # noqa: F401 - pytest finds the imported fixtures by name
from core.knowledge_base import rule_said
from workspace_broker.agentmail_ops import AgentMailOps, AgentMailTransportError
from core.knowledge_base.rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE

INBOX = "seat-one@agentmail.to"
#: An RFC Message-ID as AgentMail keys its messages, with characters a Graph id never has.
MID = "<CAF$x/1+y=z@mail.firm.example>"
QUOTED = "Answer each request in one short paragraph only."
PASS = {"spf": "pass", "dkim": "pass", "dmarc": "pass", "dmarc_domain": "firm.example"}


class Inbox:
    """The vendor's answers: the inbox listing and one message."""

    def __init__(self, **over) -> None:
        said = f"Hi,\n\n{smd.RULE} {smd.STOCK}\n\nThanks"
        self.message = {
            "message_id": MID,
            "from": f"An Attorney <{smd.ATTORNEY}>",
            "to": [INBOX],
            "subject": "Discovery sets",
            "created_at": "2026-12-20T17:00:00.000Z",
            "timestamp": "2031-01-01T00:00:00.000Z",
            "text": f"{said}\n\nOn Friday someone wrote:\n> {QUOTED}",
            "extracted_text": said,
            "authentication_results": PASS,
            **over,
        }

    def __call__(self, request, timeout=None):
        path = urllib.parse.urlsplit(request.full_url).path
        if path.endswith("/inboxes"):
            return _Response(json.dumps({"inboxes": [{"inbox_id": INBOX}]}))
        assert request.get_method() == "GET" and path.endswith(f"/messages/{urllib.parse.quote(MID, safe='')}")
        return _Response(json.dumps(self.message))


def _seat(tmp_path: Path, *, arrived: bool = True, **over):
    broker, _ = st._seat(tmp_path)
    broker.msgraph = None
    key = tmp_path / "agentmail.json"
    key.write_text("am_test_key")
    broker.agentmail = AgentMailOps(key, broker.customer_path, "seat-one", opener=Inbox(**over))
    if arrived:
        row = {"vendor_message_id": MID}
        broker.ledger.append({"action_type": "INBOUND_RECEIVED", "actor": "operator", "metadata": json.dumps(row)})
    return broker


def _stated(broker, **over) -> dict:
    return st._stated(broker, **{"message_id": MID, **over})


def test_the_seat_records_a_stated_rule_as_on_a_microsoft_seat(tmp_path: Path) -> None:
    broker = _seat(tmp_path)
    out = _stated(broker)
    assert out["accepted"] is True and out["already_recorded"] is False, out
    assert smd.RULE.rstrip(".") in out["say"]
    row = broker.establishment.pending.get(out["proposal_id"])
    assert (row["text"], row["instructed_by"], row["subject"]) == (smd.RULE, smd.ATTORNEY, st.SUBJECT)
    [run] = smd._runs(broker)
    assert run["adjustment"]["at"] == "2026-12-20T17:00:00.000Z", "the vendor's clock, never the sender's"
    [audit] = rb._rows(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE)
    assert (audit["source_message_id"], audit["source_internet_message_id"]) == (MID, MID)
    assert rule_said.said_of(str(broker.audit_db_path), out["proposal_id"], MID) == out["say"]


def test_smds_rule_record_takes_the_same_email(tmp_path: Path) -> None:
    broker = _seat(tmp_path)
    out = smd._record(broker, message_id=MID)
    assert out["accepted"] is True, out
    assert len(smd._runs(broker)) == 1


def test_a_rule_in_the_html_copy_is_read_whole_where_the_text_copy_is_wrapped(tmp_path: Path) -> None:
    """FALSIFIER: read from the wrapped text, the sentence is not certain and goes to SMD."""
    wrapped = smd.RULE.replace(" full ", "\nfull ")
    assert wrapped != smd.RULE
    broker = _seat(tmp_path, extracted_text=wrapped, extracted_html=f"<p>Hi,</p><p>{smd.RULE}</p>")
    assert _stated(broker)["accepted"] is True


NEW = "Please send the draft today."


@pytest.mark.parametrize(
    ("message", "asked", "why"),
    [
        ({"from": "someone@firm.example"}, {}, "sent by"),
        ({"from": INBOX}, {}, "sent by this inbox itself"),
        ({"authentication_results": {}}, {}, "really came from"),
        ({"authentication_results": None}, {}, "really came from"),
        ({"authentication_results": {**PASS, "dmarc_domain": "elsewhere.example"}}, {}, "really came from"),
        ({"authentication_results": {"spf": "pass", "dmarc": "fail", "dkim": "pass"}}, {}, "really came from"),
        ({"reply_to": ["someone@elsewhere.example"]}, {}, "other than its sender"),
        ({"message_id": "<another@mail.firm.example>"}, {}, "different message"),
        ({}, {"text": QUOTED, "proof": [QUOTED]}, "from the email"),
        ({"extracted_text": f"{NEW}\n\nOn Friday someone wrote:\n> {smd.RULE}"}, {}, "from the email"),
        ({"extracted_text": None, "text": smd.RULE, "html": f"<p>{smd.RULE}</p>"}, {}, "from the email"),
        ({"extracted_text": NEW}, {}, "from the email"),
    ],
)
def test_the_same_checks_hold_for_both_rule_record_steps(tmp_path: Path, message: dict, asked: dict, why: str) -> None:
    broker = _seat(tmp_path, **message)
    for out in (
        _stated(broker, **{k: v for k, v in asked.items() if k != "text"}),
        smd._dry(broker, message_id=MID, **{k: v for k, v in asked.items() if k != "proof"}),
    ):
        assert out["accepted"] is False and why in out["reason"], out
    smd._nothing_written(broker)


def test_an_email_with_no_record_of_arriving_is_refused(tmp_path: Path) -> None:
    broker = _seat(tmp_path, arrived=False)
    out = _stated(broker)
    assert out["accepted"] is False and "arriving" in out["reason"]
    smd._nothing_written(broker)


def test_an_answer_that_cannot_be_read_records_nothing(tmp_path: Path) -> None:
    broker = _seat(tmp_path)
    inner = broker.agentmail._opener

    def down(request, timeout=None):
        if "/messages/" in request.full_url:
            raise urllib.error.HTTPError(request.full_url, 503, "unavailable", {}, None)
        return inner(request, timeout)

    broker.agentmail._opener = down
    with pytest.raises(AgentMailTransportError):
        _stated(broker)
    smd._nothing_written(broker)


def test_the_operators_own_address_and_an_outsider_state_no_rule(tmp_path: Path) -> None:
    listed = st.FIRM.replace("'@firm.example'", f"'@firm.example'\n    - {INBOX}")
    assert listed != st.FIRM
    broker = _seat(tmp_path)
    broker.customer_path.write_text(listed)
    for sender in (INBOX, "someone@elsewhere.example"):
        out = _stated(broker, sender=sender)
        assert (out["accepted"], out["to_smd"]) == (False, False) and "staff list" in out["reason"], out


def test_a_rule_is_taken_back_in_a_later_email_and_only_in_their_own_words(desk) -> None:
    """End to end on the real intake and applier. FALSIFIER: an undo that reads only Microsoft mail refuses."""
    broker, said = desk.broker, smd.ATTORNEY
    inbox = Inbox(extracted_text=f"Hi,\n\n{staff.RULE}")
    broker.msgraph = None
    key = broker.customer_path.parent / "agentmail.json"
    key.write_text("am_test_key")
    broker.agentmail = AgentMailOps(key, broker.customer_path, "seat-one", opener=inbox)
    row = {"action_type": "INBOUND_RECEIVED", "actor": "operator", "metadata": json.dumps({"vendor_message_id": MID})}
    broker.ledger.append(row)
    ask = {"sender": said, "message_id": MID}
    kinds = {"kinds": ["demand_letter"]}
    out = _stated(broker, **ask, rule=staff.RULE, proof=[staff.RULE], **kinds)
    assert out["accepted"] is True, out
    desk.install()
    assert out["proposal_id"] in desk.store()
    undo = {**ask, "action": "rule_stated_undo", "rule_id": out["proposal_id"], "quote": staff.UNDO}
    inbox.message["extracted_text"] = f"{NEW}\n\nOn Friday someone wrote:\n> {staff.UNDO}"
    refused = smd._agent(broker, **undo)
    assert refused["accepted"] is False and "quoted words" in refused["reason"]
    inbox.message["extracted_text"] = staff.UNDO
    assert smd._agent(broker, **undo)["accepted"] is True
    desk.install()
    assert out["proposal_id"] not in desk.store()
