"""The verified reply binding: each guard has a test that fails without it.

A turn no inbound opened (a task's completion handoff, a one-shot cron turn) may
answer one earlier email. The broker decides everything the agent could abuse:
the email must be a received message in this mailbox's Inbox (never a draft,
junk, sent, or this mailbox's own), its replyTo may not point anywhere else, its
sender must be one the seat may reply to (re-read at send), the reply goes to
that sender by Graph's own derivation, and it happens once, durably, with the
claim spent only by a POST.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import bound_replies
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.msgraph_ops import MsGraphOps
from workspace_broker.reply_binding import BindingRefused
from workspace_broker.server import Broker

GATEWAY_PID = 42
AGENT_UID = 1000
MAILBOX = "operator@firm.example"
ADMIN = "admin@firm.example"
STRANGER = "someone@elsewhere.example"
IMID = "<CA1x2y3z@mail.firm.example>"
GRAPH_ID = "AAMkSOURCEMESSAGE0001="
INBOX = "INBOXFOLDERID"
MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = datetime.now(timezone.utc)
RECEIVED = _iso(NOW - timedelta(hours=3))

YAML = f"""
connectors:
  Email:
    adapter: msgraph
    enabled: true
    msgraph_auth:
      mailbox: {MAILBOX}
scope:
  inbound_allow_from:
    - '@firm.example'
  admins:
    - {ADMIN}
"""
NO_ROSTER_YAML = f"""
connectors:
  Email:
    adapter: msgraph
    enabled: true
    msgraph_auth:
      mailbox: {MAILBOX}
scope: {{}}
"""


class _Response:
    def __init__(self, text: str) -> None:
        self._text = text

    def read(self) -> bytes:
        return self._text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False


class FakeMailbox:
    """A mailbox holding one message and a Sent Items folder."""

    def __init__(self, **message_over) -> None:
        self.message = {
            "id": GRAPH_ID,
            "from": {"emailAddress": {"address": ADMIN}},
            "replyTo": [],
            "conversationId": "CONV-1",
            "receivedDateTime": RECEIVED,
            "isDraft": False,
            "internetMessageId": IMID,
            "parentFolderId": INBOX,
            **message_over,
        }
        self.sent: list[dict] = []
        self.calls: list[tuple[str, str]] = []
        self.present = True
        self.post_status: int | None = None
        self.fail_reply_source_get = False
        self.post_lands_anyway = False
        self.inbox_status: int | None = None
        #: Every POST body, parsed: what a send actually carried.
        self.bodies: list[dict] = []
        #: Other messages in the mailbox: a conversation read returns those in
        #: the conversation asked for, with ``message``.
        self.thread: list[dict] = []

    def __call__(self, request, timeout=None):
        url = request.full_url
        self.calls.append((request.method, url))
        if url.endswith("/token"):
            return _Response(json.dumps({"access_token": "tok", "expires_in": 3600}))
        decoded = urllib.parse.unquote(url)
        if request.method == "GET" and "/mailFolders/inbox?" in url:
            if self.inbox_status is not None:
                raise urllib.error.HTTPError(url, self.inbox_status, "x", {}, None)  # type: ignore[arg-type]
            return _Response(json.dumps({"id": INBOX}))
        if request.method == "GET" and "/mailFolders/sentitems/messages" in url:
            if "conversationId eq" in decoded:
                since = decoded.split("sentDateTime ge ", 1)[1].split(" ", 1)[0]
                hits = [m for m in self.sent if m["sentDateTime"] >= since]
                return _Response(json.dumps({"value": hits}))
            return _Response(json.dumps({"value": []}))
        if request.method == "GET" and "/messages?" in url and "conversationId eq" in decoded:
            asked = decoded.split("conversationId eq '", 1)[1].split("'", 1)[0]
            every = [self.message, *self.thread] if self.present else self.thread
            return _Response(json.dumps({"value": [m for m in every if m.get("conversationId") == asked]}))
        if request.method == "GET" and "internetMessageId eq" in decoded:
            # Graph filters on the id asked for; a fake that answered any id
            # would let a Graph id pass an RFC lookup it can never match.
            asked = decoded.split("internetMessageId eq '", 1)[1].split("'", 1)[0]
            hit = self.present and asked == self.message["internetMessageId"]
            return _Response(json.dumps({"value": [self.message] if hit else []}))
        if request.method == "GET" and f"/messages/{GRAPH_ID}" in url:
            if self.fail_reply_source_get and "parentFolderId" not in decoded:
                raise urllib.error.HTTPError(url, 503, "busy", {}, None)  # type: ignore[arg-type]
            if not self.present:
                raise urllib.error.HTTPError(url, 404, "nf", {}, None)  # type: ignore[arg-type]
            return _Response(json.dumps(self.message))
        for m in self.thread:  # another message of the mailbox, read by its id
            if request.method == "GET" and f"/messages/{m['id']}?" in decoded:
                return _Response(json.dumps(m))
        if request.method == "POST":
            if url.endswith("/sendMail") or url.endswith("/reply"):
                self.bodies.append(json.loads(request.data or b"{}"))
            if self.post_status is not None:
                if self.post_lands_anyway:
                    self.sent.append(
                        {"id": "S", "conversationId": "CONV-1", "sentDateTime": _iso(datetime.now(timezone.utc))}
                    )
                raise urllib.error.HTTPError(url, self.post_status, "x", {}, None)  # type: ignore[arg-type]
            self.sent.append({"id": "S", "conversationId": "CONV-1", "sentDateTime": _iso(NOW)})
            return _Response("")
        raise AssertionError(f"unexpected Graph call {request.method} {url}")

    def replies(self) -> list[str]:
        return [u for m, u in self.calls if m == "POST" and u.endswith("/reply")]


def _broker(tmp_path: Path, mailbox: FakeMailbox, yaml_text: str = YAML, *, inbound_row: bool = True) -> Broker:
    customer = tmp_path / "customer.yaml"
    customer.write_text(yaml_text)
    cred = tmp_path / "msgraph.json"
    cred.write_text(json.dumps({"tenant_id": "t", "client_id": "send", "client_secret": "x"}))
    read = tmp_path / "msgraph-read.json"
    read.write_text(json.dumps({"tenant_id": "t", "client_id": "read", "client_secret": "y"}))
    broker = Broker.__new__(Broker)
    broker.customer_slug = "firm"
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.customer_path = customer
    broker.audit_db_path = str(tmp_path / "audit.db")
    broker.ledger = LedgerWriter(broker.audit_db_path)
    if inbound_row and not _rows(broker, "INBOUND_RECEIVED"):
        broker.ledger.append(
            {
                "action_type": "INBOUND_RECEIVED",
                "actor": "operator",
                "metadata": json.dumps({"vendor_message_id": GRAPH_ID}),
            }
        )
    broker.msgraph = MsGraphOps(cred, customer, read_credential_path=read, opener=mailbox, sleep=lambda _s: None)
    return broker


def ledger_at(folder: Path) -> str:
    """The path of a seat's database with its ledger in it, as the broker's own start leaves it."""
    LedgerWriter(str(folder / "audit.db"))
    return str(folder / "audit.db")


def _rows(broker: Broker, action_type: str) -> list[dict]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute("SELECT 1 FROM audit_log LIMIT 1")
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type=?", (action_type,)).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [json.loads(r[0] or "{}") for r in rows]


def _call(broker: Broker, action: str, binding: dict, **extra) -> dict:
    return broker.handle({"action": action, "binding": binding, **extra}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID)


def _body_for(broker: Broker, binding: dict) -> str:
    """ "Received.", or for a HELD litigation/chronology task its fixed wording
    (held_wording refuses any other words there; test_held_wording)."""
    from workspace_broker import fixed_wording, reply_binding, reply_text

    kind = binding.get("kind")
    if kind in reply_text.CODE_SENT_KINDS:
        # Its words on every seat (2026-11-05, test_drafting_reply_code_sent).
        return (reply_text.texts_for(broker, kind, binding["task_id"]) or ["Received."])[0]
    if fixed_wording.KIND_WORK_KIND.get(kind) not in fixed_wording.HELD_CLASS_WORK_KINDS:
        return "Received."
    row = reply_binding.task_ledger(broker, kind).read(binding["task_id"])
    if not row or row.get("state") != "held":
        return "Received."
    return next(t for t in fixed_wording.allowed(kind, row) if "<" not in t)


def _send(broker: Broker, binding: dict) -> dict:
    return _call(
        broker, "msgraph_reply_bound", binding, payload={"comment": _body_for(broker, binding)}, session_id="sess-1"
    )


MSG = {"kind": "message", "internet_message_id": IMID}
BY_GRAPH_ID = {"kind": "message", "graph_message_id": GRAPH_ID}


def _task(tmp_path: Path, path: list[str], requester: str = ADMIN) -> str:
    ledger = DemandLedger(str(tmp_path / "audit.db"), tmp_path / "q")
    task = ledger.submit(
        {
            "matter": {"id": MATTER, "number": "900201"},
            "file_to": None,
            "requested_by": requester,
            "request_ref": IMID,
            "request_text": "Gap audit and draft demand.",
            "deliverables": ["gap_audit", "demand"],
        }
    )
    for step in path:
        ledger.record(task, step, {})
    return task


def _ack_in_thread(box: FakeMailbox) -> None:
    box.sent.append({"id": "ACK", "conversationId": "CONV-1", "sentDateTime": _iso(NOW - timedelta(hours=2))})


# -- the happy paths (Law 12: the refusals below mean nothing if nothing passes)


def test_a_verified_message_binds_names_its_sender_and_is_audited(tmp_path: Path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    out = _call(broker, "msgraph_reply_bind", MSG)
    assert out["bound"] is True and out["sender"] == ADMIN and out["graph_message_id"] == GRAPH_ID
    assert [r["outcome"] for r in _rows(broker, "REPLY_BINDING")] == ["bound"]


def test_a_bound_reply_goes_to_the_source_message_once(tmp_path: Path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    out = _send(broker, MSG)
    assert out["ok"] is True and out["recipients"] == [ADMIN]
    assert len(box.replies()) == 1 and GRAPH_ID in urllib.parse.unquote(box.replies()[0])
    dispatched = _rows(broker, "CONFIRM_SEND_DISPATCHED")
    assert dispatched[-1]["verb"] == "msgraph_reply_bound"
    assert dispatched[-1]["reply_binding"] == f"message:{IMID}"


def test_the_graph_id_resolves_the_same_email(tmp_path: Path) -> None:
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", BY_GRAPH_ID)
    assert out["bound"] is True and out["internet_message_id"] == IMID


# -- what counts as an email a reply may bind to


def test_a_reply_to_elsewhere_is_refused(tmp_path: Path) -> None:
    """Graph's /reply goes to replyTo. FALSIFIER: drop the replyTo check."""
    box = FakeMailbox(replyTo=[{"emailAddress": {"address": STRANGER}}])
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "replyTo" in out["reason"]


def test_a_reply_to_naming_the_sender_is_fine(tmp_path: Path) -> None:
    box = FakeMailbox(replyTo=[{"emailAddress": {"address": ADMIN}}])
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)["bound"] is True


@pytest.mark.parametrize("folder", ["JUNKFOLDER", "DELETEDITEMS", "SENTITEMS", "OUTBOX"])
def test_a_message_outside_the_inbox_is_refused(tmp_path: Path, folder: str) -> None:
    box = FakeMailbox(parentFolderId=folder)
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)["bound"] is False
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", BY_GRAPH_ID)["bound"] is False


def test_a_message_this_mailbox_sent_is_refused(tmp_path: Path) -> None:
    box = FakeMailbox(**{"from": {"emailAddress": {"address": MAILBOX}}})
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "this mailbox itself" in out["reason"]


def test_a_draft_is_never_a_message_to_answer(tmp_path: Path) -> None:
    box = FakeMailbox(isDraft=True)
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)["bound"] is False
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", BY_GRAPH_ID)["bound"] is False


def test_an_email_not_in_the_mailbox_is_refused(tmp_path: Path) -> None:
    box = FakeMailbox()
    box.present = False
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)["bound"] is False
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", BY_GRAPH_ID)["bound"] is False


def test_a_lookup_answering_for_another_message_is_refused(tmp_path: Path) -> None:
    other = "AAMkSOMETHINGELSE0002="
    box = FakeMailbox(id=other)
    broker = _broker(tmp_path, box)
    broker.ledger.append(
        {"action_type": "INBOUND_RECEIVED", "actor": "operator", "metadata": json.dumps({"vendor_message_id": other})}
    )
    out = _call(broker, "msgraph_reply_bind", BY_GRAPH_ID)
    assert out["bound"] is False and "different message" in out["reason"]


def test_a_graph_id_with_path_characters_is_refused(tmp_path: Path) -> None:
    out = _call(
        _broker(tmp_path, FakeMailbox()),
        "msgraph_reply_bind",
        {"kind": "message", "graph_message_id": "AAMk/../x+yyyyyyyyyy"},
    )
    assert out["bound"] is False


# -- answered already


def test_a_second_bound_reply_is_refused_durably(tmp_path: Path) -> None:
    """FALSIFIER: drop the bound_replies claim and the second send goes out.
    Sent Items is cleared so only the durable claim can stop it."""
    box = FakeMailbox()
    _send(_broker(tmp_path, box), MSG)
    box.sent.clear()
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), MSG)
    assert len(box.replies()) == 1


def test_both_spellings_of_one_email_share_one_claim(tmp_path: Path) -> None:
    box = FakeMailbox()
    _send(_broker(tmp_path, box), MSG)
    box.sent.clear()
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), BY_GRAPH_ID)


def test_an_email_already_answered_from_the_mailbox_is_refused(tmp_path: Path) -> None:
    box = FakeMailbox()
    _ack_in_thread(box)
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "already been answered" in out["reason"]


def test_an_earlier_send_in_the_thread_does_not_count(tmp_path: Path) -> None:
    box = FakeMailbox()
    box.sent.append({"id": "S0", "conversationId": "CONV-1", "sentDateTime": _iso(NOW - timedelta(days=2))})
    assert _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)["bound"] is True


def test_an_email_the_ledger_says_was_answered_is_refused(tmp_path: Path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    broker.ledger.append(
        {"action_type": "REPLY_SENT", "actor": "operator", "metadata": json.dumps({"in_reply_to": GRAPH_ID})}
    )
    out = _call(broker, "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "already answered" in out["reason"]


def test_an_email_with_no_arrival_record_is_refused(tmp_path: Path) -> None:
    out = _call(_broker(tmp_path, FakeMailbox(), inbound_row=False), "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "no record of that email arriving" in out["reason"]


def test_an_old_email_is_refused(tmp_path: Path) -> None:
    box = FakeMailbox(receivedDateTime=_iso(NOW - timedelta(days=30)))
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "older than" in out["reason"]


def test_an_ordinary_reply_after_a_bound_one_is_refused(tmp_path: Path) -> None:
    """A held inbound reply released after the bound reply must not answer twice."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _send(broker, MSG)
    with pytest.raises(Exception):
        broker.handle(
            {"action": "msgraph_reply", "payload": {"message_id": GRAPH_ID, "comment": "again"}},
            peer_pid=GATEWAY_PID,
            peer_uid=AGENT_UID,
        )
    assert len(box.replies()) == 1


# -- the roster, and the caller naming nobody


def test_a_sender_off_the_roster_is_refused(tmp_path: Path) -> None:
    box = FakeMailbox(**{"from": {"emailAddress": {"address": STRANGER}}})
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", MSG)
    assert out["bound"] is False and "inbound_allow_from" in out["reason"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), MSG)
    assert box.replies() == []
    assert "send_refused" in [r["outcome"] for r in _rows(_broker(tmp_path, box), "REPLY_BINDING")]


def test_the_roster_is_reread_at_send_time(tmp_path: Path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    assert _call(broker, "msgraph_reply_bind", MSG)["bound"] is True
    broker.customer_path.write_text(NO_ROSTER_YAML)
    with pytest.raises(BindingRefused):
        _send(broker, MSG)
    assert box.replies() == []


def test_the_caller_cannot_name_a_recipient(tmp_path: Path) -> None:
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {**MSG, "to": STRANGER})
    assert out["bound"] is False
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bound", MSG, payload={"comment": "hi", "to": STRANGER})
    assert out["recipients"] == [ADMIN]


def test_the_binding_verbs_are_gateway_only(tmp_path: Path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    for action in ("msgraph_reply_bind", "msgraph_reply_bound"):
        with pytest.raises(PermissionError):
            broker.handle({"action": action, "binding": MSG}, peer_pid=9999, peer_uid=AGENT_UID)


# -- the two-phase claim


def test_a_failure_before_the_post_leaves_the_reply_unspent(tmp_path: Path) -> None:
    """The reply's own source fetch fails (a GET, before any POST): no claim is
    taken, so a retry can still send. FALSIFIER: claim before the transmit."""
    box = FakeMailbox()
    box.fail_reply_source_get = True
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _send(broker, MSG)
    assert not bound_replies.claimed(broker.audit_db_path, f"message:{IMID}")
    assert box.replies() == []
    box.fail_reply_source_get = False
    assert _send(_broker(tmp_path, box), MSG)["recipients"] == [ADMIN]


def test_a_transport_failure_at_the_post_keeps_the_claim_as_unknown(tmp_path: Path) -> None:
    box = FakeMailbox()
    box.post_status = 503
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _send(broker, MSG)
    conn = sqlite3.connect(broker.audit_db_path)
    outcome = conn.execute("SELECT outcome FROM bound_replies").fetchone()[0]
    conn.close()
    assert outcome == "unknown"
    box.post_status = None
    box.sent.clear()
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), MSG)


def test_a_graph_4xx_at_the_post_releases_the_claim(tmp_path: Path) -> None:
    """Graph refused the request (4xx) and nothing reached Sent Items: the one
    reply is not silently spent. FALSIFIER: settle every failure 'unknown'."""
    box = FakeMailbox()
    box.post_status = 403
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _send(broker, MSG)
    assert not bound_replies.claimed(broker.audit_db_path, f"message:{IMID}")
    assert "send_released" in [r["outcome"] for r in _rows(broker, "REPLY_BINDING")]
    box.post_status = None
    assert _send(_broker(tmp_path, box), MSG)["recipients"] == [ADMIN]


def test_a_4xx_whose_reply_reached_sent_items_stays_spent(tmp_path: Path) -> None:
    box = FakeMailbox()
    box.post_status = 400
    box.post_lands_anyway = True
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _send(broker, MSG)
    assert bound_replies.claimed(broker.audit_db_path, f"message:{IMID}")
    assert "send_unknown" in [r["outcome"] for r in _rows(broker, "REPLY_BINDING")]


def test_a_mailbox_that_cannot_be_read_at_bind_time_is_audited(tmp_path: Path) -> None:
    box = FakeMailbox()
    box.inbox_status = 503
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _call(broker, "msgraph_reply_bind", MSG)
    assert "bind_error" in [r["outcome"] for r in _rows(broker, "REPLY_BINDING")]


# -- demand tasks


def test_a_finished_demand_task_replies_to_its_requester_once(tmp_path: Path) -> None:
    task = _task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)  # the request turn's acknowledgment must not block it
    broker = _broker(tmp_path, box)
    assert _send(broker, {"kind": "demand_task", "task_id": task})["recipients"] == [ADMIN]
    assert DemandLedger(broker.audit_db_path, tmp_path / "q").read(task)["reply_sent_at"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})
    assert len(box.replies()) == 1


@pytest.mark.parametrize("first", ["job", "task"])
def test_a_wake_queued_before_the_restart_is_answered_once_whichever_way_it_was_worded(tmp_path: Path, first) -> None:
    """MUTATION: hear one spelling and the wake kept from before the restart is refused; key the claim by the
    spelling and the same reply goes out twice."""
    task = _task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)
    said = {"job": {"kind": "demand_job", "job_id": task}, "task": {"kind": "demand_task", "task_id": task}}
    broker = _broker(tmp_path, box)
    assert _send(broker, said.pop(first))["recipients"] == [ADMIN]
    with pytest.raises(BindingRefused):
        _send(broker, *said.values())


@pytest.mark.parametrize("extra", [{"job_id": "01J"}, {"to": "x@firm.example"}])
def test_a_binding_that_says_more_than_its_task_is_refused(tmp_path: Path, extra) -> None:
    task = _task(tmp_path, ["running", "delivered"])
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, FakeMailbox()), {"kind": "demand_task", "task_id": task, **extra})


def test_a_failed_task_never_replies_to_the_client(tmp_path: Path) -> None:
    """A failed task is resumable and SMD's to resolve; the requester is told
    nothing. FALSIFIER: put failed back in REPLYABLE_DEMAND_STATES."""
    task = _task(tmp_path, ["failed"])
    box = FakeMailbox()
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "demand_task", "task_id": task})
    assert out["bound"] is False and "Send nothing to anyone" in out["reason"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})
    assert box.replies() == []


def test_failed_then_resumed_then_delivered_replies_once(tmp_path: Path) -> None:
    task = _task(tmp_path, ["failed"])
    box = FakeMailbox()
    ledger = DemandLedger(str(tmp_path / "audit.db"), tmp_path / "q")
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {})
    _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})
    assert len(box.replies()) == 1


def test_the_ledgers_reply_mark_is_honored(tmp_path: Path) -> None:
    """The task record already shows this outcome replied to (a reply sent by an
    earlier broker, say): nothing is sent and the binding claim is given back.
    FALSIFIER: do not ask the ledger before the send."""
    task = _task(tmp_path, ["running", "delivered"])
    DemandLedger(str(tmp_path / "audit.db"), tmp_path / "q").mark_replied(task, "1:delivered")
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _send(broker, {"kind": "demand_task", "task_id": task})
    assert box.replies() == []
    assert not bound_replies.claimed(broker.audit_db_path, f"demand_task:{task}:1:delivered")


def test_a_ledger_that_cannot_be_read_gives_the_claim_back(tmp_path: Path, monkeypatch) -> None:
    """The ledger cannot be read at the send (a locked or broken DB): nothing is sent, and the
    binding claim is released so a retry can still reply. FALSIFIER: drop the
    try/release and the claim stays spent with nothing sent."""
    task = _task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    read = DemandLedger.read

    def boom(self, task_id):
        if bound_replies.claimed(broker.audit_db_path, f"demand_task:{task}:1:delivered"):  # it is at the send
            raise sqlite3.OperationalError("database is locked")
        return read(self, task_id)

    monkeypatch.setattr(DemandLedger, "read", boom)
    with pytest.raises(sqlite3.OperationalError):
        _send(broker, {"kind": "demand_task", "task_id": task})
    assert box.replies() == []
    assert not bound_replies.claimed(broker.audit_db_path, f"demand_task:{task}:1:delivered")
    monkeypatch.undo()
    assert _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})["recipients"] == [ADMIN]


def test_a_released_demand_reply_clears_the_ledger_mark(tmp_path: Path) -> None:
    task = _task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    box.post_status = 403
    with pytest.raises(Exception):
        _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})
    assert DemandLedger(str(tmp_path / "audit.db"), tmp_path / "q").read(task)["reply_key"] is None
    box.post_status = None
    assert _send(_broker(tmp_path, box), {"kind": "demand_task", "task_id": task})["recipients"] == [ADMIN]


@pytest.mark.parametrize("path", [[], ["running"]])
def test_an_unfinished_demand_task_cannot_reply(tmp_path: Path, path: list[str]) -> None:
    task = _task(tmp_path, path)
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "demand_task", "task_id": task})
    assert out["bound"] is False and "has not ended" in out["reason"]


def test_a_demand_reply_only_reaches_the_requester(tmp_path: Path) -> None:
    task = _task(tmp_path, ["running", "delivered"], requester="other@firm.example")
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "demand_task", "task_id": task})
    assert out["bound"] is False and "requested the task" in out["reason"]


def test_an_unknown_task_is_refused(tmp_path: Path) -> None:
    out = _call(
        _broker(tmp_path, FakeMailbox()),
        "msgraph_reply_bind",
        {"kind": "demand_task", "task_id": "01J0000000000000000000000Z"},
    )
    assert out["bound"] is False


# -- drafting tasks (the demand task's rules exactly, on the drafting ledger)


def _drafting_task(tmp_path: Path, path: list[str], requester: str = ADMIN) -> str:
    from workspace_broker.drafting_ledger import DraftingLedger

    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "dq")
    task = ledger.submit(
        {
            "matter": {"id": MATTER, "number": "900201"},
            "file_to": None,
            "requested_by": requester,
            "request_ref": IMID,
            "request_text": "Draft the mediation brief.",
            "document_class": "mediation_brief",
        }
    )
    for step in path:
        ledger.record(task, step, {})
    return task


def test_a_finished_drafting_task_replies_to_its_requester_once(tmp_path: Path) -> None:
    from workspace_broker.drafting_ledger import DraftingLedger

    task = _drafting_task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)
    broker = _broker(tmp_path, box)
    assert _send(broker, {"kind": "drafting_task", "task_id": task})["recipients"] == [ADMIN]
    assert DraftingLedger(broker.audit_db_path, tmp_path / "dq").read(task)["reply_key"] == "1:delivered"
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "drafting_task", "task_id": task})
    assert len(box.replies()) == 1


@pytest.mark.parametrize(("ending", "code"), [("failed", "job_failed"), ("held", "job_held")])
def test_a_stopped_drafting_task_never_replies_to_the_client(tmp_path: Path, ending: str, code: str) -> None:
    """Captain, 2026-11-06: SMD knows, the firm does not (stop_note).
    FALSIFIER: on the parent commit both bind and the firm gets a note."""
    path = ["failed"] if ending == "failed" else ["running", "held"]
    task = _drafting_task(tmp_path, path)
    box = FakeMailbox()
    _ack_in_thread(box)
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "drafting_task", "task_id": task})
    assert out["bound"] is False and out["code"] == code and "Send nothing to anyone" in out["reason"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "drafting_task", "task_id": task})
    assert box.replies() == []


@pytest.mark.parametrize("path", [[], ["running"]])
def test_an_unfinished_drafting_task_cannot_reply(tmp_path: Path, path: list[str]) -> None:
    task = _drafting_task(tmp_path, path)
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "drafting_task", "task_id": task})
    assert out["bound"] is False and "has not ended" in out["reason"]


def test_a_drafting_reply_only_reaches_the_requester(tmp_path: Path) -> None:
    task = _drafting_task(tmp_path, ["running", "delivered"], requester="other@firm.example")
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "drafting_task", "task_id": task})
    assert out["bound"] is False and "requested the task" in out["reason"]


def test_a_drafting_task_id_is_not_read_from_the_demand_ledger(tmp_path: Path) -> None:
    """The two kinds' ids never cross. FALSIFIER: read drafting_job from the
    demand ledger and a delivered demand task could answer as a drafting task."""
    demand = _task(tmp_path, ["running", "delivered"])
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "drafting_task", "task_id": demand})
    assert out["bound"] is False and "no drafting task" in out["reason"]


# -- chronology tasks (2026-10-07: a held chronology's wake had no binding, and the
# Operator wrote a new email to the requester AND the matter's attorney)


def _chronology_task(tmp_path: Path, path: list[str], requester: str = ADMIN, request_ref: str = IMID) -> str:
    from workspace_broker.medchron_ledger import MedchronLedger

    ledger = MedchronLedger(str(tmp_path / "audit.db"), tmp_path / "mq")
    task = ledger.submit(
        {
            "matter": {"id": MATTER, "number": "900201", "title": "Doe v. Roe"},
            "units": [{"client_name": "Jane Doe", "surname": "Doe", "dob": "01/01/1980"}],
            "incident": {"date": "2025-01-01", "source": "matter_layout"},
            "requested_by": requester,
            "request_ref": request_ref,
        },
        remaining=1000,
    )
    for step in path:
        ledger.record(task, step, {})
    return task


def test_a_delivered_chronology_task_replies_to_its_requester_once(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)
    assert _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})["recipients"] == [ADMIN]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})
    assert len(box.replies()) == 1


def test_a_task_with_no_requester_on_record_is_refused(tmp_path: Path) -> None:
    """A delivered task whose requester is NULL binds no reply
    (``recipient_policy.reply_refusal``'s explicit ``job`` flag): "no
    requester" never reads as "not a task"."""
    task = _chronology_task(tmp_path, ["running", "delivered"], requester=None)  # type: ignore[arg-type]
    box = FakeMailbox()
    _ack_in_thread(box)
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert out["bound"] is False and "requested the task" in out["reason"]
    assert box.replies() == []


@pytest.mark.parametrize(
    "reason",
    [
        "identity: an attachment names another person",
        "review_held: the pre-delivery review found 2 must-fix finding(s)",
        "per_job_cap_usd: this run's projected cost would exceed the task's cost cap",
        "refused: list_matter: this matter already holds a delivered chronology, so the request is an update",
        "",
    ],
)
def test_a_held_chronology_is_refused_its_reply_whatever_the_reason(tmp_path: Path, reason: str) -> None:
    """2026-10-24 (the Captain): the firm hears about a chronology only when it
    is delivered. A held chronology is refused a reply the way a failed one
    is, with a reason that tells the Operator to send nothing, and nothing is
    claimed, so its delivery can still reply.
    FALSIFIER: drop the held-chronology refusal in ``_verify_task`` and the
    bind answers the requester."""
    from workspace_broker.medchron_ledger import MedchronLedger

    task = _chronology_task(tmp_path, ["running"])
    ledger = MedchronLedger(str(tmp_path / "audit.db"), tmp_path / "mq")
    ledger.record(task, "held", {"reason": reason} if reason else {})
    box = FakeMailbox()
    _ack_in_thread(box)
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert out["bound"] is False and "Send nothing to anyone" in out["reason"]
    assert "only when it is delivered" in out["reason"]
    assert box.replies() == []


def test_a_held_then_resumed_then_delivered_chronology_replies_once_on_delivery(tmp_path: Path) -> None:
    from workspace_broker.medchron_ledger import MedchronLedger

    task = _chronology_task(tmp_path, ["running", "held"])
    box = FakeMailbox()
    _ack_in_thread(box)
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})
    ledger = MedchronLedger(str(tmp_path / "audit.db"), tmp_path / "mq")
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {})
    _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})
    assert len(box.replies()) == 1


def test_the_delivered_only_rule_is_the_chronology_work_kinds_alone() -> None:
    """The delivered-only rule is the chronology kind's; every other kind of work is
    unchanged."""
    from workspace_broker import reply_binding as rb_mod

    assert rb_mod.replyable_states("demand_task") == frozenset({"delivered", "held"})
    assert rb_mod.replyable_states("medchron_task") == frozenset({"delivered"})


def test_a_failed_chronology_task_never_replies_to_the_client(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["failed"])
    box = FakeMailbox()
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert out["bound"] is False and "Send nothing to anyone" in out["reason"]
    assert box.replies() == []


def test_a_chronology_reply_only_reaches_the_requester(tmp_path: Path) -> None:
    """FALSIFIER: drop the requester check and the bind answers whoever sent the
    request email, even when the task names someone else."""
    task = _chronology_task(tmp_path, ["running", "delivered"], requester="attorney@firm.example")
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert out["bound"] is False and "requested the task" in out["reason"]


def test_a_chronology_task_recorded_by_graph_id_replies_in_the_requesters_thread(tmp_path: Path) -> None:
    """FALSIFIER (task 01M4VJK2, 2026-10-13): the Operator recorded the request by
    the mailbox's Graph id. On the old code the RFC lookup of that id matched
    nothing and the bind refused, so the requester could never be answered."""
    task = _chronology_task(tmp_path, ["running", "delivered"], request_ref=GRAPH_ID)
    box = FakeMailbox()
    _ack_in_thread(box)
    bind = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert bind["bound"] is True and bind["internet_message_id"] == IMID
    out = _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})
    assert out["recipients"] == [ADMIN]
    assert len(box.replies()) == 1 and f"/messages/{GRAPH_ID}/reply" in box.replies()[0]


def test_a_failed_chronology_wake_claims_nothing_so_its_delivery_still_replies(tmp_path: Path) -> None:
    """A failed task's DELIVER turn is refused before any claim, and the key is
    per outcome anyway, so recording the task delivered later (deliver_by_smd)
    still gets its one reply."""
    from workspace_broker.medchron_ledger import MedchronLedger

    task = _chronology_task(tmp_path, ["failed"])
    box = FakeMailbox()
    _ack_in_thread(box)
    refused = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert refused["bound"] is False
    assert bound_replies.claimed(str(tmp_path / "audit.db"), f"medchron_task:{task}:1:failed") is False
    ledger = MedchronLedger(str(tmp_path / "audit.db"), tmp_path / "mq")
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {})
    assert _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})["recipients"] == [ADMIN]
    assert len(box.replies()) == 1


def test_a_graph_id_request_from_someone_else_is_refused(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running", "delivered"], requester="attorney@firm.example", request_ref=GRAPH_ID)
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert out["bound"] is False and "requested the task" in out["reason"]


def test_a_graph_id_request_outside_the_inbox_is_refused(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running", "delivered"], request_ref=GRAPH_ID)
    out = _call(
        _broker(tmp_path, FakeMailbox(parentFolderId="ARCHIVE")),
        "msgraph_reply_bind",
        {"kind": "medchron_task", "task_id": task},
    )
    assert out["bound"] is False and "Inbox" in out["reason"]


def test_an_rfc_request_ref_that_matches_nothing_is_refused(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running", "delivered"], request_ref="<other@mail.firm.example>")
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert out["bound"] is False and "Inbox" in out["reason"]


def test_a_chronology_task_id_is_not_read_from_another_ledger(tmp_path: Path) -> None:
    demand = _task(tmp_path, ["running", "delivered"])
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": demand})
    assert out["bound"] is False and "no chronology task" in out["reason"]


# -- litigation status tasks (2026-10-07). A requested task takes the drafting
# rules on the litigation ledger; a scheduled one has no request email, so its
# one message is a NEW email, permitted for exactly that kind and trigger.

LIT_LIBRARY = "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23"
LIT_YAML = YAML + (
    "personas:\n"
    "  - slug: operator\n"
    "    skills:\n"
    "      - name: litigation-status\n"
    "        enabled: true\n"
    "        initiation: {manual: true, scheduled: true, webhook: false}\n"
    "        settings:\n"
    "          folder_name: 'Litigation Status'\n"
    f"          file_to_matter_id: '{LIT_LIBRARY}'\n"
    f"          scheduled_recipients: '{ADMIN}'\n"
)


def _litigation_task(tmp_path: Path, path: list[str], *, trigger: str = "request", requester: str = ADMIN) -> str:
    from workspace_broker.litigation_ledger import LitigationLedger

    ledger = LitigationLedger(str(tmp_path / "audit.db"), tmp_path / "lq")
    task = ledger.submit(
        {
            "trigger": trigger,
            "requester": requester,
            "message_ref": IMID if trigger == "request" else "scheduled:2026-10-08",
            "request_text": "Send me a fresh litigation status list.",
            "scope": {"all": True},
            "file_to_matter_id": LIT_LIBRARY,
            "file_to_matter_number": "OPS-OPERATOR-LIBRARY",
            "folder_name": "Litigation Status",
        }
    )
    for step in path:
        ledger.record(task, step, {})
    return task


def _sendmails(box: FakeMailbox) -> list[str]:
    return [u for m, u in box.calls if m == "POST" and u.endswith("/sendMail")]


@pytest.mark.parametrize("ending", ["delivered", "held"])
def test_a_requested_litigation_task_replies_in_thread_only(
    tmp_path: Path, ending: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: let a requested task take the new-message path and the message
    leaves the requester's thread. (A held list is silent since 2026-11-06,
    ``stop_note.SILENT_KINDS``; the held case runs with its replies reopened.)"""
    from workspace_broker import stop_note

    monkeypatch.setattr(stop_note, "SILENT_KINDS", stop_note.SILENT_KINDS - {"litigation_task"})
    task = _litigation_task(tmp_path, ["running", ending])
    box = FakeMailbox()
    _ack_in_thread(box)
    broker = _broker(tmp_path, box, LIT_YAML)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "litigation_task", "task_id": task})
    assert bound["bound"] is True and bound["mode"] == "reply" and bound["graph_message_id"] == GRAPH_ID
    assert _send(broker, {"kind": "litigation_task", "task_id": task})["recipients"] == [ADMIN]
    assert len(box.replies()) == 1 and _sendmails(box) == []
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, LIT_YAML), {"kind": "litigation_task", "task_id": task})


def test_a_scheduled_litigation_task_sends_one_new_email_under_the_fixed_subject(tmp_path: Path) -> None:
    from workspace_broker.litigation_ledger import LitigationLedger

    task = _litigation_task(tmp_path, ["running", "delivered"], trigger="scheduled")
    box = FakeMailbox()
    broker = _broker(tmp_path, box, LIT_YAML)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "litigation_task", "task_id": task})
    assert bound["bound"] is True and bound["mode"] == "new_message"
    assert bound["sender"] == ADMIN and bound["subject"] == "Litigation status list, 2026-10-08"
    _call(
        broker,
        "msgraph_reply_bound",
        {"kind": "litigation_task", "task_id": task},
        # A caller's recipient and subject are never read.
        payload={"comment": "Filed: 64 matters.", "to": [STRANGER], "subject": "x"},
        session_id="sess-1",
    )
    assert len(_sendmails(box)) == 1 and box.replies() == []
    assert LitigationLedger(broker.audit_db_path, tmp_path / "lq").read(task)["reply_key"] == "1:delivered"
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, LIT_YAML), {"kind": "litigation_task", "task_id": task})
    assert len(_sendmails(box)) == 1


def test_a_scheduled_task_whose_recipient_is_no_longer_authored_sends_nothing(tmp_path: Path) -> None:
    task = _litigation_task(tmp_path, ["running", "delivered"], trigger="scheduled")
    box = FakeMailbox()
    other = LIT_YAML.replace(f"scheduled_recipients: '{ADMIN}'", "scheduled_recipients: 'other@firm.example'")
    out = _call(_broker(tmp_path, box, other), "msgraph_reply_bind", {"kind": "litigation_task", "task_id": task})
    assert out["bound"] is False and "nothing was sent" in out["reason"]
    assert _sendmails(box) == []


def test_the_new_message_path_belongs_to_scheduled_litigation_tasks_only(tmp_path: Path) -> None:
    """A drafting task never binds a new email, whatever the seat authors."""
    task = _drafting_task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)
    bound = _call(_broker(tmp_path, box, LIT_YAML), "msgraph_reply_bind", {"kind": "drafting_task", "task_id": task})
    assert bound["bound"] is True and bound["mode"] == "reply"


@pytest.mark.parametrize("trigger", ["request", "scheduled"])
def test_a_failed_litigation_task_is_never_told(tmp_path: Path, trigger: str) -> None:
    task = _litigation_task(tmp_path, ["failed"], trigger=trigger)
    box = FakeMailbox()
    out = _call(_broker(tmp_path, box, LIT_YAML), "msgraph_reply_bind", {"kind": "litigation_task", "task_id": task})
    assert out["bound"] is False and "Send nothing to anyone" in out["reason"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, LIT_YAML), {"kind": "litigation_task", "task_id": task})
    assert box.replies() == [] and _sendmails(box) == []


def test_a_held_litigation_task_smd_closed_is_never_told(tmp_path: Path) -> None:
    """2026-10-14. FALSIFIER: a held task is replyable, so before
    litigation_task_close a task SMD finished by hand could still be answered by
    a late completion turn. Closed, it binds nothing and sends nothing."""
    from workspace_broker.litigation_ledger import LitigationLedger

    task = _litigation_task(tmp_path, ["running", "held"])
    LitigationLedger(str(tmp_path / "audit.db"), tmp_path / "lq").close(
        task, "SMD filed the list by hand and told the requester", "vfy_" + "0" * 26
    )
    box = FakeMailbox()
    _ack_in_thread(box)
    out = _call(_broker(tmp_path, box, LIT_YAML), "msgraph_reply_bind", {"kind": "litigation_task", "task_id": task})
    assert out["bound"] is False and "Send nothing to anyone" in out["reason"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, LIT_YAML), {"kind": "litigation_task", "task_id": task})
    assert box.replies() == [] and _sendmails(box) == []


# -- negotiation notices (2026-10-09). The negotiation watch emails the firm once
# per new offer: each notice binds as ONE new email to the authored scheduled
# recipient under the broker's subject; the task itself never binds.

NEG_YAML = YAML + (
    "personas:\n"
    "  - slug: operator\n"
    "    skills:\n"
    "      - name: negotiation-watch\n"
    "        enabled: true\n"
    "        initiation: {manual: false, scheduled: true, webhook: false}\n"
    "        settings:\n"
    f"          scheduled_recipients: '{ADMIN}'\n"
    "          monthly_budget_usd: 25\n"
)


def _negotiation_notice(tmp_path: Path, state: str = "delivered") -> tuple[str, str]:
    from workspace_broker.negotiation_ledger import NegotiationLedger

    ledger = NegotiationLedger(str(tmp_path / "audit.db"), tmp_path / "nq")
    task = ledger.submit(
        {
            "trigger": "scheduled",
            "requester": ADMIN,
            "message_ref": "scheduled:2026-10-12T08",
            "request_text": "scheduled weekday negotiation watch run",
            "matter_statuses": ["Open"],
            "negotiation_design": "",
            "firm_words": [],
            "seed_saved_before": "",
            "per_job_cap_usd": 10,
            "monthly_budget_usd": 25,
        }
    )
    ledger.record(task, "running", {})
    notice = {"matter_id": "m-1", "matter_number": "915260", "status": "entered", "text": "New offer on matter 915260."}
    row = ledger.record(task, state, {"notices": [notice]} if state == "delivered" else {})
    return task, (row["notice_ids"] or [""])[0]


def test_a_negotiation_notice_sends_one_new_email_under_the_brokers_subject(tmp_path: Path) -> None:
    from workspace_broker.negotiation_ledger import NegotiationLedger

    _task_id, notice = _negotiation_notice(tmp_path)
    box = FakeMailbox()
    broker = _broker(tmp_path, box, NEG_YAML)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "negotiation_task", "task_id": notice})
    assert bound["bound"] is True and bound["mode"] == "new_message"
    assert bound["sender"] == ADMIN and bound["subject"] == "New offer, matter 915260"
    _call(
        broker,
        "msgraph_reply_bound",
        {"kind": "negotiation_task", "task_id": notice},
        payload={"comment": "New offer on matter 915260.", "to": [STRANGER], "subject": "x"},
        session_id="sess-1",
    )
    assert len(_sendmails(box)) == 1 and box.replies() == []
    assert NegotiationLedger(broker.audit_db_path, tmp_path / "nq").read(notice)["reply_key"] == "1:delivered"
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, NEG_YAML), {"kind": "negotiation_task", "task_id": notice})
    assert len(_sendmails(box)) == 1


def test_a_negotiation_task_itself_never_binds(tmp_path: Path) -> None:
    task, _notice = _negotiation_notice(tmp_path)
    broker = _broker(tmp_path, FakeMailbox(), NEG_YAML)
    out = _call(broker, "msgraph_reply_bind", {"kind": "negotiation_task", "task_id": task})
    assert out["bound"] is False and "announced by its notices" in out["reason"]


def test_a_failed_negotiation_task_is_never_told(tmp_path: Path) -> None:
    task, _ = _negotiation_notice(tmp_path, state="failed")
    broker = _broker(tmp_path, FakeMailbox(), NEG_YAML)
    out = _call(broker, "msgraph_reply_bind", {"kind": "negotiation_task", "task_id": task})
    assert out["bound"] is False and "failed on SMD's side" in out["reason"]


def test_a_notice_whose_recipient_is_no_longer_authored_sends_nothing(tmp_path: Path) -> None:
    _task_id, notice = _negotiation_notice(tmp_path)
    box = FakeMailbox()
    other = NEG_YAML.replace(f"scheduled_recipients: '{ADMIN}'", "scheduled_recipients: 'other@firm.example'")
    out = _call(_broker(tmp_path, box, other), "msgraph_reply_bind", {"kind": "negotiation_task", "task_id": notice})
    assert out["bound"] is False and "nothing was sent" in out["reason"]
    assert _sendmails(box) == []


# -- SMD notes (2026-10-15). SMD records words against a colleague's request
# email (note_verbs.py, root only); the smd-note skill's DELIVER turn binds the
# note and sends them as a reply in her thread, copying that email's vetted
# participants. A note is born delivered, so it is owed exactly one reply.

OFFICE = "office@firm.example"


def _note(tmp_path: Path, requester: str = ADMIN, ref: str = GRAPH_ID) -> str:
    from workspace_broker.note_ledger import NoteLedger

    return NoteLedger(str(tmp_path / "audit.db")).create(
        requester=requester, request_ref=ref, text="Filed.", approved_by="smd", recorded_by="root"
    )


def _note_box(**over) -> FakeMailbox:
    return FakeMailbox(
        toRecipients=[{"emailAddress": {"address": MAILBOX}}, {"emailAddress": {"address": OFFICE}}],
        ccRecipients=[{"emailAddress": {"address": STRANGER}}],
        **over,
    )


def test_a_note_replies_in_the_requesters_thread_copying_her_participants(tmp_path: Path) -> None:
    from workspace_broker.note_ledger import NoteLedger

    note = _note(tmp_path)
    box = _note_box()
    _ack_in_thread(box)  # an answered thread does not stop a note: the note is SMD's own
    broker = _broker(tmp_path, box)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert bound["bound"] is True and bound["sender"] == ADMIN and bound["mode"] == "reply"
    out = _send(broker, {"kind": "note_task", "task_id": note})
    assert out["recipients"] == [ADMIN, OFFICE]
    assert len(box.replies()) == 1 and f"/messages/{GRAPH_ID}/reply" in box.replies()[0]
    assert NoteLedger(broker.audit_db_path).read(note)["reply_key"] == "1:delivered"
    assert bound_replies.claimed(broker.audit_db_path, f"note_task:{note}:1:delivered")


def test_a_note_is_sent_once(tmp_path: Path) -> None:
    note = _note(tmp_path)
    box = _note_box()
    _send(_broker(tmp_path, box), {"kind": "note_task", "task_id": note})
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "note_task", "task_id": note})
    assert len(box.replies()) == 1


def test_a_note_whose_email_someone_else_sent_is_refused(tmp_path: Path) -> None:
    note = _note(tmp_path, requester="other@firm.example")
    out = _call(_broker(tmp_path, _note_box()), "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert out["bound"] is False and "not the person who requested" in out["reason"]


def test_a_note_graph_4xx_gives_the_reply_back(tmp_path: Path) -> None:
    from workspace_broker.note_ledger import NoteLedger

    note = _note(tmp_path)
    box = _note_box()
    box.post_status = 403
    broker = _broker(tmp_path, box)
    with pytest.raises(Exception):
        _send(broker, {"kind": "note_task", "task_id": note})
    assert NoteLedger(broker.audit_db_path).read(note)["reply_key"] is None
    assert not bound_replies.claimed(broker.audit_db_path, f"note_task:{note}:1:delivered")
    box.post_status = None
    assert _send(_broker(tmp_path, box), {"kind": "note_task", "task_id": note})["recipients"] == [ADMIN, OFFICE]


def test_a_note_id_resolves_to_the_note_ledger(tmp_path: Path) -> None:
    """FALSIFIER: drop the note_job branch in _marking_ledger and the id is
    looked up on another kind's ledger, where it does not exist."""
    from workspace_broker import reply_binding
    from workspace_broker.note_ledger import NoteLedger

    note = _note(tmp_path)
    broker = _broker(tmp_path, _note_box())
    assert isinstance(reply_binding.task_ledger(broker, "note_task"), NoteLedger)
    assert reply_binding.task_ledger(broker, "note_task").read(note)["id"] == note


def test_a_demand_id_is_not_a_note(tmp_path: Path) -> None:
    task = _task(tmp_path, ["running", "delivered"])
    out = _call(_broker(tmp_path, _note_box()), "msgraph_reply_bind", {"kind": "note_task", "task_id": task})
    assert out["bound"] is False and "no SMD note task" in out["reason"]


# -- new-message SMD notes (2026-10-16). A note with no request email of hers
# (trigger='scheduled') goes as ONE new email to a Named Administrator the
# smd-note skill authors, under the subject SMD recorded.

NOTE_YAML = YAML + (
    "personas:\n"
    "  - slug: operator\n"
    "    skills:\n"
    "      - name: smd-note\n"
    "        enabled: true\n"
    "        initiation: {manual: false, scheduled: false, webhook: false}\n"
    "        settings:\n"
    f"          scheduled_recipients: '{ADMIN}'\n"
)
NOTE_SUBJECT = "The demand format you asked for is live"


def _new_note(tmp_path: Path, requester: str = ADMIN) -> str:
    from workspace_broker.note_ledger import NoteLedger

    return NoteLedger(str(tmp_path / "audit.db")).create(
        requester=requester,
        request_ref="new:abc",
        text="It is live.",
        approved_by="smd",
        recorded_by="root",
        subject=NOTE_SUBJECT,
    )


def test_a_new_message_note_sends_one_new_email_under_its_recorded_subject(tmp_path: Path) -> None:
    from workspace_broker.note_ledger import NoteLedger

    note = _new_note(tmp_path)
    box = FakeMailbox()
    broker = _broker(tmp_path, box, NOTE_YAML)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert bound["bound"] is True and bound["mode"] == "new_message"
    assert bound["sender"] == ADMIN and bound["subject"] == NOTE_SUBJECT
    _call(
        broker,
        "msgraph_reply_bound",
        {"kind": "note_task", "task_id": note},
        # A caller's recipient and subject are never read.
        payload={"comment": "It is live.", "to": [STRANGER], "subject": "x"},
        session_id="sess-1",
    )
    assert len(_sendmails(box)) == 1 and box.replies() == []
    sent = box.bodies[-1]["message"]
    assert sent["subject"] == NOTE_SUBJECT
    assert [r["emailAddress"]["address"] for r in sent["toRecipients"]] == [ADMIN]
    assert not sent.get("ccRecipients") and not sent.get("bccRecipients")
    assert NoteLedger(broker.audit_db_path).read(note)["reply_key"] == "1:delivered"
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, NOTE_YAML), {"kind": "note_task", "task_id": note})
    assert len(_sendmails(box)) == 1


def test_a_new_message_note_whose_recipient_is_no_longer_authored_sends_nothing(tmp_path: Path) -> None:
    note = _new_note(tmp_path)
    box = FakeMailbox()
    other = NOTE_YAML.replace(f"scheduled_recipients: '{ADMIN}'", "scheduled_recipients: 'other@firm.example'")
    out = _call(_broker(tmp_path, box, other), "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert out["bound"] is False and "nothing was sent" in out["reason"]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box, other), {"kind": "note_task", "task_id": note})
    assert _sendmails(box) == []


def test_a_new_message_note_to_an_authored_non_admin_sends_nothing(tmp_path: Path) -> None:
    note = _new_note(tmp_path, requester="other@firm.example")
    box = FakeMailbox()
    yaml_text = NOTE_YAML.replace(
        f"scheduled_recipients: '{ADMIN}'", f"scheduled_recipients: '{ADMIN},other@firm.example'"
    )
    out = _call(_broker(tmp_path, box, yaml_text), "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert out["bound"] is False and _sendmails(box) == []


def test_a_note_never_inherits_the_negotiation_watchs_recipients(tmp_path: Path) -> None:
    """FALSIFIER: the old ``else`` read negotiation-watch's list for any kind
    that was not litigation. Here the negotiation watch authors the admin and
    smd-note authors someone else: the note must not reach the admin."""
    note = _new_note(tmp_path)
    box = FakeMailbox()
    yaml_text = NEG_YAML + (
        "      - name: smd-note\n"
        "        enabled: true\n"
        "        initiation: {manual: false, scheduled: false, webhook: false}\n"
        "        settings:\n"
        "          scheduled_recipients: 'other@firm.example'\n"
    )
    out = _call(_broker(tmp_path, box, yaml_text), "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert out["bound"] is False and _sendmails(box) == []


def test_any_authored_admin_may_receive_a_note_not_only_the_first(tmp_path: Path) -> None:
    second = "second@firm.example"
    note = _new_note(tmp_path, requester=second)
    box = FakeMailbox()
    yaml_text = NOTE_YAML.replace(f"    - {ADMIN}\n", f"    - {ADMIN}\n    - {second}\n").replace(
        f"scheduled_recipients: '{ADMIN}'", f"scheduled_recipients: '{ADMIN},{second}'"
    )
    bound = _call(_broker(tmp_path, box, yaml_text), "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert bound["bound"] is True and bound["sender"] == second


def test_the_authored_recipients_table_refuses_an_unknown_kind() -> None:
    from workspace_broker import reply_scheduled

    with pytest.raises(ValueError):
        reply_scheduled._authored_recipients("drafting_task", "/nonexistent.yaml")


def test_a_reply_note_still_answers_in_her_thread_when_smd_note_authors_recipients(tmp_path: Path) -> None:
    note = _note(tmp_path)
    box = _note_box()
    bound = _call(_broker(tmp_path, box, NOTE_YAML), "msgraph_reply_bind", {"kind": "note_task", "task_id": note})
    assert bound["bound"] is True and bound["mode"] == "reply"


def test_a_new_message_note_graph_4xx_is_left_unknown_never_resent(tmp_path: Path) -> None:
    """A new email has no conversation to search, so a 4xx cannot be proven
    unsent: like a scheduled litigation list, it stays ``unknown`` for a person
    rather than risk a second email."""
    note = _new_note(tmp_path)
    box = FakeMailbox()
    box.post_status = 403
    broker = _broker(tmp_path, box, NOTE_YAML)
    with pytest.raises(Exception):
        _send(broker, {"kind": "note_task", "task_id": note})
    assert bound_replies.claimed(broker.audit_db_path, f"note_task:{note}:1:delivered")


def test_a_new_message_note_anchors_nothing_for_the_participant_fence(tmp_path: Path) -> None:
    """Its ref is ``new:<key>``: never looked up as a Message-ID."""
    from workspace_broker import participant_lookup
    from workspace_broker.participant_fence import Anchor, FenceRefused

    note = _new_note(tmp_path)
    box = FakeMailbox()
    broker = _broker(tmp_path, box, NOTE_YAML)
    with pytest.raises(FenceRefused) as err:
        participant_lookup._task(broker, "msgraph", Anchor("note_task", note))
    assert "no request email" in str(err.value)
    assert not [u for m, u in box.calls if m == "GET" and "internetMessageId" in urllib.parse.unquote(u)]
