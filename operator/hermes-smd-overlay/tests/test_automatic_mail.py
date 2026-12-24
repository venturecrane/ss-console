"""A machine's answer to the Operator's own email never becomes a request.

The rule (``shared.automatic_mail``): dropped only when automatic by its own
headers or type, AND an answer to mail this seat sent, AND carrying no
attachment, AND not from an authored ``scope.device_senders`` sender. Anything
else is delivered exactly as before: a copier's stamped scan, a staff member's
rule-forwarded mail.

* the pure parts: ``is_automatic``, ``is_automatic_reply_class``, ``reply_to``,
  ``drops``;
* the webhook router on both connectors, end to end through the Graph poller's
  one signals read (``shared.msgraph_automatic``), including the shape of an
  automatic reply whose headers Graph does not return;
* the signals read is no channel-health observation, and a throttled or failed
  one forwards as before under its own reason code;
* a replay is marked as the poller marks.

Every address, id and subject here is invented.
"""

from __future__ import annotations

import json
import logging
import re

import pytest

from shared import automatic_mail, msgraph_automatic, msgraph_client, msgraph_replay
from shared import msgraph_poller as mp
from shared import request_index as ri
from tests.test_inbound import _signed_kwargs
from tests.test_msgraph_poller import _FakeClient, _Forwarder, _poller, _raw
from tests.test_request_cards import _mail, _rostered_router

_NOTICE = "<notice-7@op.client.example>"
_OOF_CLASS = "IPM.Note.Rules.OofTemplate.Microsoft"


@pytest.fixture(autouse=True)
def _baseline_before_fixture_mail(monkeypatch):
    """The fixture mail is dated before "now": pin the poller's cursorless
    baseline before it, as tests/test_msgraph_poller.py does."""
    monkeypatch.setattr(mp, "_baseline_now", lambda: "2026-01-01T00:00:00Z")


# ---------------------------------------------------------------------------
# the pure parts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"Auto-Submitted": "auto-replied"}, True),
        ({"auto-submitted": "Auto-Generated"}, True),
        ({"AUTO-SUBMITTED": "  auto-notified  "}, True),
        ({"Auto-Submitted": "no"}, False),
        ({"Auto-Submitted": " NO "}, False),
        ({"Auto-Submitted": ""}, False),
        ({"Precedence": "bulk"}, True),
        ({"precedence": " Junk "}, True),
        ({"PRECEDENCE": "auto_reply"}, True),
        ({"Precedence": "list"}, False),
        ({"Precedence": "first-class"}, False),
        # Asks recipients not to auto-reply; Outlook puts it on mail people write.
        ({"X-Auto-Response-Suppress": "All"}, False),
        ([{"name": "Auto-Submitted", "value": "auto-replied"}], True),
        ([{"name": "precedence", "value": "BULK"}], True),
        ({"Auto-Submitted": ["auto-replied"]}, True),
        (
            [
                {"name": "From", "value": "Colleague <colleague@firm.example>"},
                {"name": "Subject", "value": "RE: the file"},
                {"name": "In-Reply-To", "value": "<a1@firm.example>"},
            ],
            False,
        ),
        (None, False),
        ({}, False),
        ([], False),
        ("Auto-Submitted: auto-replied", False),
        ([{"name": None, "value": "auto-replied"}, "junk"], False),
    ],
)
def test_is_automatic(headers, expected) -> None:
    assert automatic_mail.is_automatic(headers) is expected


@pytest.mark.parametrize(
    ("message_class", "expected"),
    [
        (_OOF_CLASS, True),
        ("ipm.note.rules.ooftemplate.microsoft", True),
        ("IPM.Note.Rules.ExternalOofTemplate.Microsoft", True),
        ("IPM.Note", False),
        ("IPM.Note.Rules.ReplyTemplate.Microsoft", False),
        ("", False),
        (None, False),
        (7, False),
    ],
)
def test_is_automatic_reply_class(message_class, expected) -> None:
    assert automatic_mail.is_automatic_reply_class(message_class) is expected


def test_reply_to_reads_only_in_reply_to() -> None:
    headers = [
        {"name": "References", "value": "<r1@x.example> <r2@x.example>"},
        {"name": "in-reply-to", "value": " <p1@x.example> <p1@x.example>"},
    ]
    assert automatic_mail.reply_to(headers) == ["<p1@x.example>"]
    assert automatic_mail.reply_to({"In-Reply-To": "no brackets"}) == []
    assert automatic_mail.reply_to(None) == []


@pytest.mark.parametrize("missing", ["automatic", "answers_own_mail", "attachments", "device"])
def test_drops_needs_every_condition(missing) -> None:
    facts = {"automatic": True, "answers_own_mail": True, "has_attachments": False, "device": False}
    assert automatic_mail.drops(**facts) is True
    if missing == "attachments":
        facts["has_attachments"] = True
    elif missing == "device":
        facts["device"] = True
    else:
        facts[missing] = False
    assert automatic_mail.drops(**facts) is False


# ---------------------------------------------------------------------------
# AgentMail, through the router
# ---------------------------------------------------------------------------


def _rows(fake, action: str) -> list[dict]:
    rows = []
    for _sql, params in fake.calls:
        if action in params:
            rows.extend(json.loads(p) for p in params if isinstance(p, str) and p.startswith("{"))
    return rows


def _agentmail_send_recorded() -> None:
    """The seat's own record of a reply it sent (the reply relay writes it)."""
    ri.record_reply_opening("<asked-1@firm.example>", "Here is the file.", sent_message_id=_NOTICE)


def _ooo(**extra) -> dict:
    return _mail(
        "Colleague <colleague@firm.example>",
        "<ooo-1@firm.example>",
        headers={"Auto-Submitted": "auto-replied", "In-Reply-To": _NOTICE},
        **extra,
    )


def test_agentmail_out_of_office_to_the_seats_own_mail_is_dropped(tmp_path, monkeypatch) -> None:
    mod = _rostered_router(tmp_path, monkeypatch)
    _agentmail_send_recorded()
    assert mod.on_pre_gateway_dispatch(**_signed_kwargs(_ooo(), event_id="e1")) == {
        "action": "skip"
    }
    assert ri.read_requests(0) == []
    assert _rows(mod._D1_CLIENT, "WEBHOOK_SUPPRESSED") == [
        {"reason": "automatic_mail", "source": "agentmail", "message_id": "<ooo-1@firm.example>"}
    ]


@pytest.mark.parametrize("case", ["not_our_mail", "attachment", "device_sender", "person"], ids=str)
def test_agentmail_anything_else_routes_as_before(tmp_path, monkeypatch, case) -> None:
    mod = _rostered_router(tmp_path, monkeypatch)
    if case != "not_our_mail":
        _agentmail_send_recorded()
    payload = _ooo()
    if case == "attachment":
        payload = _ooo(attachments=[{"filename": "scan.pdf", "attachment_id": "a1"}])
    if case == "person":
        payload["data"]["headers"] = {"In-Reply-To": _NOTICE}
    if case == "device_sender":
        yaml = (tmp_path / "customer.yaml").read_text()
        (tmp_path / "customer.yaml").write_text(
            yaml.replace(
                "scope:\n",
                "scope:\n  admins:\n    - lead@firm.example\n  device_senders:\n"
                "    - address: colleague@firm.example\n      replies_to: lead@firm.example\n",
            )
        )
    result = mod.on_pre_gateway_dispatch(**_signed_kwargs(payload, event_id="e2"))
    assert result is not None and result.get("action") != "skip"
    assert _rows(mod._D1_CLIENT, "WEBHOOK_SUPPRESSED") == []
    # Indexed exactly as before this rule: an Auto-Submitted email never was.
    indexed = [r["vendor_message_id"] for r in ri.read_requests(0)]
    assert indexed == ([] if case != "person" else ["<ooo-1@firm.example>"])


# ---------------------------------------------------------------------------
# Microsoft 365, through the poller and the router
# ---------------------------------------------------------------------------


class _Graph(_FakeClient):
    """A Graph client whose one signals read returns ``signals`` (raised when an
    exception) and whose Sent Items holds ``sent_ids`` and ``sent_conversations``."""

    def __init__(self, mid, signals, *, sent_ids=(), sent_conversations=(), frm=None):
        super().__init__(
            "op@client.example",
            [([_raw(mid, frm or "colleague@firm.example")], "delta-1", False)],
        )
        self.mid = mid
        self.signals = signals
        self.sent = {"internetMessageId": set(sent_ids), "conversationId": set(sent_conversations)}
        self.reads: list[tuple[str, dict]] = []

    def read_quiet(self, suffix, params):
        self.reads.append((suffix, params))
        if suffix == f"messages/{self.mid}":
            if isinstance(self.signals, Exception):
                raise self.signals
            return self.signals
        assert suffix == "mailFolders/sentitems/messages"
        field, value = re.fullmatch(r"(\w+) eq '(.*)'", params["$filter"]).groups()
        return {"value": [{"id": "s1"}] if value in self.sent[field] else []}


def _signals(headers=None, *, attachments=False, message_class=None, conversation=None):
    out: dict = {"hasAttachments": attachments}
    if headers is not None:
        out["internetMessageHeaders"] = headers
    if message_class is not None:
        out["singleValueExtendedProperties"] = [{"id": "String 0x1a", "value": message_class}]
    if conversation is not None:
        out["conversationId"] = conversation
    return out


def _through_poller(tmp_path, client) -> dict:
    fwd = _Forwarder()
    poller = _poller(tmp_path, client, fwd)
    assert poller._ready() is True
    assert poller.poll_once() == 1
    return json.loads(fwd.posts[0]["body"])


def _graph_router(tmp_path, monkeypatch, *, devices: str = ""):
    mod = _rostered_router(tmp_path, monkeypatch)
    (tmp_path / "customer.yaml").write_text(
        "customer_id: acme\n"
        "scope:\n  inbound_allow_from:\n    - colleague@firm.example\n    - copier@firm.example\n"
        + devices
        + "webhook_triggers:\n"
        "  - source: msgraph\n    event_type: message.received\n"
        "    skill: triage_inbox\n    persona: assistant\n"
    )
    return mod


def _route(tmp_path, monkeypatch, payload, **router):
    mod = _graph_router(tmp_path, monkeypatch, **router)
    return mod, mod.on_pre_gateway_dispatch(**_signed_kwargs(payload, event_id="g1"))


def test_graph_out_of_office_to_an_operator_notice_is_dropped(tmp_path, monkeypatch) -> None:
    oof = [
        {"name": "Auto-Submitted", "value": "auto-generated"},
        {"name": "In-Reply-To", "value": _NOTICE},
    ]
    client = _Graph("g-oof", _signals(oof, message_class=_OOF_CLASS), sent_ids={_NOTICE})
    payload = _through_poller(tmp_path, client)
    block = payload["inbound_message"]
    assert (block["automatic"], block["answers_own_mail"], block["has_attachments"]) == (
        True,
        True,
        False,
    )
    mod, result = _route(tmp_path, monkeypatch, payload)
    assert result == {"action": "skip"}
    assert ri.read_requests(0) == []
    assert _rows(mod._D1_CLIENT, "WEBHOOK_SUPPRESSED")[0]["reason"] == "automatic_mail"


def test_graph_automatic_reply_with_no_headers_is_caught_by_its_type_and_counted(
    tmp_path, monkeypatch
) -> None:
    """The intra-tenant shape the fix was not built from: Graph returns no
    ``internetMessageHeaders`` at all, only the message class and the
    conversation the Operator sent into."""
    client = _Graph(
        "g-quiet",
        _signals(None, message_class=_OOF_CLASS, conversation="conv-notice"),
        sent_conversations={"conv-notice"},
    )
    payload = _through_poller(tmp_path, client)
    assert payload["inbound_message"]["headers_unread"] is True
    mod, result = _route(tmp_path, monkeypatch, payload)
    assert result == {"action": "skip"}
    assert _rows(mod._D1_CLIENT, "WEBHOOK_SUPPRESSED") == [
        {
            "reason": "automatic_mail",
            "source": "msgraph",
            "message_id": "g-quiet",
            "headers_unread": True,
        }
    ]


@pytest.mark.parametrize(
    "answering", [False, True], ids=["new-scan", "scan-answering-the-operator"]
)
def test_graph_scanner_mail_stamped_automatic_with_an_attachment_is_forwarded(
    tmp_path, monkeypatch, answering
) -> None:
    """Even a stamped scan sent in answer to the Operator's own email is work:
    its attachment keeps it a request."""
    stamped = [{"name": "Auto-Submitted", "value": "auto-generated"}]
    if answering:
        stamped.append({"name": "In-Reply-To", "value": _NOTICE})
    client = _Graph(
        "g-scan",
        _signals(stamped, attachments=True, conversation="conv-scan"),
        sent_ids={_NOTICE},
        sent_conversations={"conv-scan"},
        frm="copier@firm.example",
    )
    payload = _through_poller(tmp_path, client)
    assert payload["inbound_message"]["has_attachments"] is True
    # Every other reader of the inbound record sees it exactly as before.
    assert "auto_submitted" not in payload["inbound_message"]
    mod, result = _route(tmp_path, monkeypatch, payload)
    assert result is not None and result.get("action") != "skip"
    assert [r["vendor_message_id"] for r in ri.read_requests(0)] == ["g-scan"]


@pytest.mark.parametrize(
    "parent", [None, "<client-asked@client.example>"], ids=["no-parent", "parent"]
)
def test_graph_rule_forwarded_staff_mail_is_forwarded(tmp_path, monkeypatch, parent) -> None:
    """Auto-forwarded by a staff inbox rule into a conversation the Operator has
    replied in: not an answer to the Operator's mail (its In-Reply-To, if any,
    is the client's email), and not Exchange's automatic-reply type, so the
    conversation never counts."""
    headers = [{"name": "Auto-Submitted", "value": "auto-forwarded"}]
    if parent:
        headers.append({"name": "In-Reply-To", "value": parent})
    client = _Graph(
        "g-fwd",
        _signals(headers, message_class="IPM.Note", conversation="conv-thread"),
        sent_ids={_NOTICE},
        sent_conversations={"conv-thread"},
    )
    payload = _through_poller(tmp_path, client)
    assert payload["inbound_message"]["answers_own_mail"] is False
    _mod, result = _route(tmp_path, monkeypatch, payload)
    assert result is not None and result.get("action") != "skip"
    assert [r["vendor_message_id"] for r in ri.read_requests(0)] == ["g-fwd"]


def test_graph_device_sender_is_never_dropped(tmp_path, monkeypatch) -> None:
    oof = [
        {"name": "Auto-Submitted", "value": "auto-replied"},
        {"name": "In-Reply-To", "value": _NOTICE},
    ]
    client = _Graph("g-dev", _signals(oof), sent_ids={_NOTICE}, frm="copier@firm.example")
    payload = _through_poller(tmp_path, client)
    devices = (
        "  admins:\n    - colleague@firm.example\n  device_senders:\n"
        "    - address: copier@firm.example\n      replies_to: colleague@firm.example\n"
    )
    _mod, result = _route(tmp_path, monkeypatch, payload, devices=devices)
    assert result is not None and result.get("action") != "skip"


def test_graph_person_with_no_headers_routes_and_is_counted(tmp_path, monkeypatch) -> None:
    client = _Graph(
        "g-person", _signals(None, conversation="conv-reply"), sent_conversations={"conv-reply"}
    )
    payload = _through_poller(tmp_path, client)
    assert "automatic" not in payload["inbound_message"]
    mod, result = _route(tmp_path, monkeypatch, payload)
    assert result is not None and result.get("action") != "skip"
    assert _rows(mod._D1_CLIENT, "INBOUND_RECEIVED")[0]["headers_unread"] is True


def test_graph_person_is_unchanged_and_costs_one_read(tmp_path, monkeypatch) -> None:
    client = _Graph("g-plain", _signals([{"name": "Subject", "value": "RE: the file"}]))
    payload = _through_poller(tmp_path, client)
    assert [r[0] for r in client.reads] == ["messages/g-plain"]
    assert payload["inbound_message"] == msgraph_client.normalize_message(
        _raw("g-plain", "colleague@firm.example"), mailbox="op@client.example"
    )
    mod, result = _route(tmp_path, monkeypatch, payload)
    assert result is not None and result.get("action") != "skip"
    assert "headers_unread" not in _rows(mod._D1_CLIENT, "INBOUND_RECEIVED")[0]


def test_the_signals_read_asks_for_the_message_class(tmp_path) -> None:
    client = _Graph("g-q", _signals([]))
    _through_poller(tmp_path, client)
    params = client.reads[0][1]
    assert params["$select"] == "internetMessageHeaders,hasAttachments,conversationId"
    assert params["$expand"] == "singleValueExtendedProperties($filter=id eq 'String 0x001A')"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (msgraph_client.MsGraphApiError("GET", "u", 429, "busy"), msgraph_automatic.READ_THROTTLED),
        (
            msgraph_client.MsGraphApiError("GET", "u", 0, "timed out"),
            msgraph_automatic.READ_TIMEOUT,
        ),
        (TimeoutError("read"), msgraph_automatic.READ_TIMEOUT),
        (msgraph_client.MsGraphApiError("GET", "u", 404, "gone"), msgraph_automatic.READ_FAILED),
        (OSError("down"), msgraph_automatic.READ_FAILED),
    ],
)
def test_a_failed_signals_read_forwards_as_before_under_its_own_reason(
    tmp_path, caplog, error, reason
) -> None:
    caplog.set_level(logging.INFO, logger="shared.msgraph_automatic")
    payload = _through_poller(tmp_path, _Graph("g-x", error))
    assert payload["inbound_message"] == msgraph_client.normalize_message(
        _raw("g-x", "colleague@firm.example"), mailbox="op@client.example"
    )
    assert reason in caplog.text


@pytest.mark.parametrize("signals", [None, "not a dict", {"internetMessageHeaders": "x"}])
def test_unreadable_signals_forward_exactly_as_before(tmp_path, signals) -> None:
    payload = _through_poller(tmp_path, _Graph("g-u", signals))
    assert "automatic" not in payload["inbound_message"]


def test_a_client_without_the_read_forwards_exactly_as_before(tmp_path) -> None:
    client = _FakeClient(
        "op@client.example", [([_raw("g-old", "colleague@firm.example")], "d", False)]
    )
    payload = _through_poller(tmp_path, client)
    assert "automatic" not in payload["inbound_message"]


def test_the_quiet_read_records_no_channel_health(monkeypatch) -> None:
    recorded: list = []
    monkeypatch.setattr(msgraph_client, "_record_channel_outcome", lambda **kw: recorded.append(kw))
    client = msgraph_client.MsGraphClient.__new__(msgraph_client.MsGraphClient)
    client.mailbox = "op@client.example"

    def _throttled(*_a, **_k):
        raise msgraph_client.MsGraphApiError("GET", "u", 429, "busy")

    monkeypatch.setattr(client, "_request_inner", _throttled)
    with pytest.raises(msgraph_client.MsGraphApiError):
        client.read_quiet("messages/g", {})
    assert recorded == []


def test_the_delta_select_is_unchanged() -> None:
    """Signals are read per message, never by widening the delta select (a
    rejected field would stop the inbound; a changed one restarts every cursor)."""
    assert "internetMessageHeaders" not in mp.msgraph_client.DELTA_SELECT


# ---------------------------------------------------------------------------
# replay
# ---------------------------------------------------------------------------


def test_a_replayed_automatic_reply_is_marked_as_the_poller_marks(tmp_path, monkeypatch) -> None:
    oof = [
        {"name": "Auto-Submitted", "value": "auto-replied"},
        {"name": "In-Reply-To", "value": _NOTICE},
    ]
    graph = _Graph("g-dead", _signals(oof), sent_ids={_NOTICE})
    monkeypatch.setattr(msgraph_client, "build_client_from_env", lambda: graph)
    letter = tmp_path / "dead.json"
    letter.write_text(json.dumps({"raw": _raw("g-dead", "colleague@firm.example")}))
    sent: list[bytes] = []

    def _forward(*, body, signature, timestamp, request_id):
        sent.append(body)
        return 202, b"{}"

    monkeypatch.setenv(msgraph_replay._SIGNING_SECRET_ENV, "s")
    code = msgraph_replay.main([str(letter), "--mailbox", "op@client.example"], forward_fn=_forward)
    assert code == 0
    block = json.loads(sent[0])["inbound_message"]
    assert (block["automatic"], block["answers_own_mail"]) == (True, True)


@pytest.mark.parametrize(
    ("field", "dropped"),
    [("absent", False), ("false", True), ("true", False), ("not a boolean", False)],
)
def test_an_unknown_attachment_field_is_read_as_an_attachment(
    tmp_path, monkeypatch, field, dropped
) -> None:
    """Unknown is the safe direction: only Graph's own ``false`` lets it drop."""
    oof = [
        {"name": "Auto-Submitted", "value": "auto-replied"},
        {"name": "In-Reply-To", "value": _NOTICE},
    ]
    signals = _signals(oof)
    if field == "absent":
        del signals["hasAttachments"]
    else:
        signals["hasAttachments"] = {"false": False, "true": True}.get(field, "false")
    payload = _through_poller(tmp_path, _Graph("g-att", signals, sent_ids={_NOTICE}))
    assert payload["inbound_message"]["has_attachments"] is not dropped
    _mod, result = _route(tmp_path, monkeypatch, payload)
    assert (result == {"action": "skip"}) is dropped
