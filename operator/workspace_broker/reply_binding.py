"""The verified reply binding: a turn that no inbound email opened may answer one
earlier email, once, and only to the person who sent it (copying the others on
that email whom this seat may answer: MsGraphOps._request_participants).

WHY IT EXISTS (2026-10-06). The reply lane (overlay ``hermes-smd-reply``) is keyed
on the inbound message that opened the turn. A task's completion turn (a webhook
handoff) and a one-shot cron turn have no such message, so a chronology package
could be delivered and its requester never told in her thread: every operator
chronology thread was two messages, the request and "queued". The fix cannot be
"let the agent name a message id and reply to it", because then the agent picks
the recipient. So the broker, which the agent cannot steer, decides:

* the message is a received message in the operator mailbox's INBOX, not a
  draft, not sent by this mailbox, and with no ``replyTo`` naming anyone other
  than its sender (Graph's ``/reply`` goes to ``replyTo``); see msgraph_lookup;
* its sender may be replied to (``scope.inbound_allow_from``), re-read from
  customer.yaml at bind time AND again at send time;
* it has not been answered, and is not answered twice:
    - a demand task: the task has ended (delivered or held; never failed, which is
      SMD's to resolve), the email is
      the task's ``request_ref`` and its sender the task's ``requester``; one reply
      per (task, ending), so a task that fails, is resumed and delivers can still
      say it delivered;
    - a drafting task: exactly the demand task's rules, on the drafting ledger;
    - a litigation status task (2026-10-07): a REQUESTED task takes the drafting
      rules on the litigation ledger (a reply in the requester's thread, never
      a new message). A SCHEDULED task has no request email, so it sends ONE NEW
      email: to the task's requester, who must
      still be a Named Administrator and the first authored
      ``scheduled_recipients`` entry (re-read at bind time and at send time),
      under the fixed subject ``scheduled_subject`` composes. Nobody names the
      recipient or the subject, the model least of all;
    - a negotiation notice (2026-10-09): the negotiation watch's one email per
      new offer. A scheduled run has no request email, so it sends ONE NEW
      email: to the notice's requester, who must
      still be a Named Administrator and the first authored
      ``scheduled_recipients`` of ``negotiation-watch`` (re-read at bind time
      and at send time), under the subject ``negotiation_ledger.subject``
      composes. Nobody names the recipient or the subject, the model least of
      all. A negotiation TASK never binds: only its notices are announced;
    - an SMD note (2026-10-15): words SMD approved, recorded by root against a
      colleague's recent request email (``note_send``, whose preview
      checked the email, its sender, its age and that every identifier in the
      words appears in it). It binds exactly as a delivered task does: the email
      is the note's ``request_ref`` (a Graph id) and its sender the note's
      ``requester``; one reply per note. Nothing about an email's earlier
      answers matters here: the note is SMD's own, recorded once. A
      NEW-MESSAGE note (2026-10-16, ``trigger='scheduled'``, ``request_ref``
      ``new:<key>``) has no request email: it sends ONE NEW email to its
      requester, who must still be a Named Administrator and ANY authored
      ``scheduled_recipients`` entry of ``smd-note`` (re-read at bind and at
      send time), under the subject the note recorded;
    - a chronology task (2026-10-07): the same rules on the medchron ledger, one
      reply per (task, outcome), and ONLY on delivery (2026-10-24, the Captain:
      the firm hears about a chronology only when it is delivered). A held
      chronology is refused its reply exactly as a failed task is; SMD was
      paged when it stopped;
    - a bare message: the inbound turn that received it left an
      ``INBOUND_RECEIVED`` row and no ``REPLY_SENT`` row, it arrived within
      ``RECENCY_DAYS``, and nothing in its conversation was sent from this
      mailbox since it arrived (Sent Items, so a reply by any path counts);
* the reply goes out through ``MsGraphOps.reply`` on the Graph id the broker
  resolved, so Graph derives the recipient from that email. Nobody names it.

THE CLAIM IS TWO-PHASE (bound_replies.py). It is taken immediately before the
POST and nowhere earlier, so every refusal and lookup failure before it spends
nothing (there is no claim to release); a POST that
fails in transport keeps the claim (the reply may have gone) and records
``unknown`` for a person; a POST that returns records ``sent``. The ordinary
reply verb refuses an email that has had a bound reply, so a held inbound reply
released later cannot answer it a second time.

Every verdict, bound or refused, writes a ``REPLY_BINDING`` audit row.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Any

from records_contract import both_names

from . import bound_replies, delivery_proof, handed_settle, msgraph_lookup, reply_text, seat_layout, stop_note
from .broker_context import BrokerContext
from .demand_ledger import DemandLedger
from .drafting_ledger import DraftingLedger
from .library_setup_ledger import DraftingOrSetup, of_drafting
from .litigation_ledger import LitigationLedger
from .medchron_ledger import MedchronLedger
from .negotiation_ledger import NegotiationLedger
from .negotiation_ledger import subject as negotiation_subject
from .note_ledger import NoteLedger
from .msgraph_ops import MsGraphOps, MsGraphRefused, MsGraphTransportError
from .recipient_policy import normalize_address, reply_refusal, sender_key
from .reply_scheduled import scheduled_recipient_ok as _scheduled_recipient_ok
from .thread_answered import after_finish, since_request
from .transmit_verbs import dispatch_transmit

KINDS = ("demand_task", "drafting_task", "handed_task", "litigation_task", "medchron_task", "negotiation_task", "note_task", "message")  # fmt: skip
#: The task kinds: each binds on its own ledger with the same rules.
TASK_KINDS: frozenset[str] = frozenset(k for k in KINDS if k != "message")
#: The kinds that bind with no wake: their reply is sent in code by the broker's own ``task_note_send``,
#: never by a gateway turn (a handed request the firm's workspace delivered, handed_return.py).
CODE_ONLY_KINDS = frozenset({"handed_task"})
#: The kinds whose ledger carries its own reply mark (``mark_replied``): every
#: task kind. The medchron ledger joined 2026-11-13: until then its once-only
#: rested on the bound_replies claim alone, and a reply could go out twice.
_LEDGER_MARKED_KINDS = TASK_KINDS
_NOUN = {
    "demand_task": "demand",
    "drafting_task": "drafting",
    # 2026-12-09: a request the firm's workspace finished (handed_return.py): one reply per handed request,
    # in code's words, to the sender of the email the seat recorded.
    "handed_task": "handed request",
    "litigation_task": "litigation status",
    "medchron_task": "chronology",
    "negotiation_task": "negotiation",
    "note_task": "SMD note",
}
#: How a binding reaches its person: a reply in their thread, or (a scheduled
#: litigation task, a negotiation notice, or a new-message SMD note) one new
#: email to them, whose recipient and subject are the broker's (the overlay's
#: scheduled wake takes only this mode).
MODE_REPLY = "reply"
MODE_NEW_MESSAGE = "new_message"
#: Each scheduled kind's authored lane (the skill whose scheduled_recipients it
#: may reach).
SCHEDULED_LANES = {
    "litigation_task": "skill:litigation-status",
    "negotiation_task": "skill:negotiation-watch",
    # 2026-10-16: a note with no request email (``note_ledger``
    # trigger='scheduled'), to an admin the smd-note skill authors.
    "note_task": "skill:smd-note",
}
#: The outcomes a requester is told about, for EVERY task kind (demand and
#: drafting alike; the name predates the drafting kind). NOT ``failed``: a
#: failed task is resumable and SMD's to resolve (a live demand task, 2026-10-06,
#: told the firm to narrow its request after our own stage failed), so its
#: reply is refused here and the failure goes to SMD's shortfall alert instead.
REPLYABLE_DEMAND_STATES = frozenset({"delivered", "held"})
#: The chronology kind's narrower set (2026-10-24, the Captain): the firm hears
#: from the Operator about a chronology ONLY when it is delivered. A held
#: chronology is SMD's to finish, paged at the hold, and its wake turn (only a
#: RUN rerouted to an UPDATE still has one) sends nothing.
REPLYABLE_MEDCHRON_STATES = frozenset({"delivered"})


def replyable_states(kind: str) -> frozenset[str]:
    """The ledger states a task of `kind` may be replied on."""
    return REPLYABLE_MEDCHRON_STATES if kind == "medchron_task" else REPLYABLE_DEMAND_STATES


logger = logging.getLogger(__name__)
#: How old an email a bare message binding may still answer.
RECENCY_DAYS = 14
AUDIT_TYPE = "REPLY_BINDING"
_TASK_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")
#: Graph ids are URL-safe base64; no '/' or '+', which could restructure a path.
_GRAPH_ID = re.compile(r"^[A-Za-z0-9=_-]{16,512}$")


def request_email(ops: MsGraphOps, ref: str) -> dict[str, Any] | None:
    """The received email a task's ``request_ref`` names in this seat's Inbox,
    or None. The one lookup a task's reply binds through (``verify``), and that
    a redo checks before it stages (``medchron_redo_reply``)."""
    ref = ref.strip()
    if _is_graph_ref(ref):
        # 2026-10-14: the Operator recorded a chronology request by the
        # mailbox's own Graph id (task 01M4VJK2, and the 09-22 tasks), and an
        # RFC lookup of that id can never match, so the requester could
        # never be answered in her thread. A Graph id resolves the same
        # email through the same Inbox, sender and replyTo checks.
        return msgraph_lookup.received_by_graph_id(ops, ref)
    return msgraph_lookup.find_received(ops, f"<{ref.strip('<>')}>")


def _is_graph_ref(ref: str) -> bool:
    """A task's ``request_ref`` that is the mailbox's Graph id, not an RFC
    Message-ID: no '@', and only the characters a Graph id is made of."""
    return "@" not in ref and bool(_GRAPH_ID.match(ref))


class BindingRefused(MsGraphRefused):
    """The broker will not let a reply bind. The message is the sentence to relay.

    ``code`` is a closed token for the task refusals a seat acts on in code
    (overlay ``task_reply``, 2026-11-05): ``already_replied``, ``reply_unknown``, ``job_failed``,
    ``not_ended``. "" on every other refusal."""

    code = ""


def _task_refused(message: str, code: str) -> BindingRefused:
    exc = BindingRefused(message)
    exc.code = code
    return exc


@dataclass(frozen=True)
class Verified:
    kind: str
    key: str
    task_id: str
    internet_message_id: str
    graph_message_id: str
    sender: str
    conversation_id: str
    mode: str = MODE_REPLY
    subject: str = ""
    #: The task's ledger row as verified (task kinds only): what the fixed
    #: wording is rendered from. Never a body, never sent.
    row: Any = None


def _ops(broker: BrokerContext) -> MsGraphOps:
    if broker.msgraph is None or broker.ledger is None or not broker.audit_db_path:
        raise ValueError(
            "the reply binding needs the msgraph transmit and the audit ledger "
            "(SMD_MSGRAPH_CREDENTIAL_PATH, SMD_AUDIT_DB_PATH)"
        )
    return broker.msgraph


def _demand_ledger(broker: BrokerContext) -> DemandLedger:
    # Read-only here; the queue dir is never written on this path.
    queue = os.environ.get("SMD_DEMAND_QUEUE_DIR") or seat_layout.DEMAND_QUEUE
    return DemandLedger(str(broker.audit_db_path), queue)


def _drafting_ledger(broker: BrokerContext) -> DraftingLedger:
    # Read-only here; the queue dir is never written on this path.
    queue = os.environ.get("SMD_DRAFTING_QUEUE_DIR") or seat_layout.DRAFTING_QUEUE
    drafting = DraftingLedger(str(broker.audit_db_path), queue)
    return DraftingOrSetup(drafting, of_drafting(drafting))  # type: ignore[return-value]  # same reads


def _litigation_ledger(broker: BrokerContext) -> LitigationLedger:
    # Read-only here; the queue dir is never written on this path.
    queue = os.environ.get("SMD_LITIGATION_QUEUE_DIR") or seat_layout.LITIGATION_QUEUE
    return LitigationLedger(str(broker.audit_db_path), queue)


def scheduled_subject(request_ref: str) -> str:
    """The fixed subject of a scheduled litigation run's one email, from its
    ``scheduled:<YYYY-MM-DD>`` ref."""
    try:
        day = datetime.strptime(request_ref.split(":", 1)[1], "%Y-%m-%d")
    except (IndexError, ValueError) as exc:
        raise BindingRefused("that scheduled task's date cannot be read; nothing was sent") from exc
    return f"Litigation status list, {day.date().isoformat()}"


def _negotiation_ledger(broker: BrokerContext) -> NegotiationLedger:
    # Read here; the binding marks a notice replied, never writes the queue.
    queue = os.environ.get("SMD_NEGOTIATION_QUEUE_DIR") or seat_layout.NEGOTIATION_QUEUE
    return NegotiationLedger(str(broker.audit_db_path), queue)


def _medchron_ledger(broker: BrokerContext) -> MedchronLedger:
    # Read, and its reply marked; the queue dir is never written on this path.
    queue = os.environ.get("SMD_MEDCHRON_QUEUE_DIR") or seat_layout.TASKS_QUEUE
    return MedchronLedger(str(broker.audit_db_path), queue)


def task_ledger(broker: BrokerContext, kind: str) -> Any:
    return _marking_ledger(broker, kind)


def _marking_ledger(broker: BrokerContext, kind: str) -> Any:
    """The ledger of a kind in ``_LEDGER_MARKED_KINDS`` (it carries mark_replied)."""
    if kind == "medchron_task":
        return _medchron_ledger(broker)
    if kind == "litigation_task":
        return _litigation_ledger(broker)
    if kind == "negotiation_task":
        return _negotiation_ledger(broker)
    if kind == "note_task":
        # 2026-10-15: without this branch a note_job fell through to the demand
        # ledger, which has no such id, so every note bind read "no task".
        return NoteLedger(str(broker.audit_db_path))
    if kind == "drafting_task":
        return _drafting_ledger(broker)
    if kind == "handed_task":
        from .handed_return import HandedLedger  # handover_return imports nothing of this module

        return HandedLedger(str(broker.audit_db_path))
    if kind == "demand_task":
        return _demand_ledger(broker)
    raise ValueError(f"{kind} has no ledger that marks its reply")


def _parse(raw: Any) -> tuple[str, str]:
    """(kind, identifier), where kind is a task kind, message or message_graph."""
    if not isinstance(raw := both_names.binding(raw), dict):
        raise BindingRefused(
            "a reply binding names a demand, drafting, litigation status, negotiation, chronology or "
            "SMD note task, or an email"
        )
    kind = raw.get("kind")
    if kind in TASK_KINDS:
        task_id = str(raw.get("task_id") or "").strip()
        if set(raw) != {"kind", "task_id"} or not _TASK_ID.match(task_id):
            raise BindingRefused(f"a {kind} binding carries exactly the task id")
        return kind, task_id
    if kind == "message":
        if set(raw) == {"kind", "graph_message_id"}:
            gid = str(raw.get("graph_message_id") or "").strip()
            if not _GRAPH_ID.match(gid):
                raise BindingRefused("graph_message_id must be the email's Graph id")
            return "message_graph", gid
        imid = str(raw.get("internet_message_id") or "").strip()
        if set(raw) != {"kind", "internet_message_id"} or not _MESSAGE_ID.match(imid):
            raise BindingRefused(
                "a message binding carries exactly the email's internetMessageId or its graph_message_id"
            )
        return kind, f"<{imid.strip('<>')}>"
    raise BindingRefused(f"a reply binding's kind is one of {list(KINDS)}")


def _inbound_turn_did_not_reply(db_path: str, graph_message_id: str, since: str) -> str | None:
    """None when the ledger shows the email arrived and was never answered;
    otherwise the refusal sentence. Read from the broker's own audit log."""
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            rows = conn.execute(
                "SELECT action_type, metadata FROM audit_log WHERE ts >= ? AND action_type IN "
                "('INBOUND_RECEIVED','REPLY_SENT')",
                (since,),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return "the audit log could not be read, so whether that email was answered is unknown"
    received = answered = False
    for action_type, metadata in rows:
        try:
            meta = json.loads(metadata or "{}")
        except ValueError:
            continue
        if action_type == "INBOUND_RECEIVED" and meta.get("vendor_message_id") == graph_message_id:
            received = True
        if action_type == "REPLY_SENT" and graph_message_id in (meta.get("in_reply_to"), meta.get("message_id")):
            answered = True
    if answered:
        return "the audit log shows that email was already answered"
    if not received:
        return f"the audit log holds no record of that email arriving in the last {RECENCY_DAYS} days"
    return None


def reply_key(kind: str, ident: str, row: dict[str, Any]) -> str:
    """The bound-reply key a task's reply is claimed under. One reply per
    (attempt, outcome): a resumed task (attempt + 1) that ends again is owed a
    reply for its new outcome. Also what the runner daemon's reply watch
    matches (``delivery_proof.reply_status_verb``), so the two never disagree.

    The per-reason key a held chronology carried (2026-10-23) is gone with its
    reply (2026-10-24): a held chronology is never replied on, so it is never
    keyed."""
    return f"{kind}:{ident}:{row.get('attempt') or 1}:{row['state']}"


def _verify_task(broker: BrokerContext, kind: str, ident: str, db_path: str) -> tuple[dict[str, Any], str]:
    """A task binding's ledger checks: (the row, its reply key), or refused."""
    noun = _NOUN[kind]
    row = task_ledger(broker, kind).read(ident)
    if row is None:
        raise BindingRefused(f"there is no {noun} task with that id")
    refused = stop_note.refusal(kind, noun, ident, row, replyable_states(kind))
    if refused is not None:  # failed, or a silent kind's hold: SMD is told, the firm is not
        raise _task_refused(*refused)
    if kind == "medchron_task" and row["state"] == "held":
        raise BindingRefused(
            f"{noun} task {ident} stopped and SMD is finishing it; the requester hears about a chronology only "
            "when it is delivered, and SMD has been alerted. Send nothing to anyone."
        )
    if row["state"] not in replyable_states(kind):
        raise _task_refused(
            f"{noun} task {ident} has not ended (it is {row['state']}); its reply waits for that", "not_ended"
        )
    key = reply_key(kind, ident, row)
    if spent := bound_replies.spent(db_path, key, f"{noun} task {ident}", "reply for this outcome"):
        raise _task_refused(*spent)
    return row, key


def _verify_scheduled(broker: BrokerContext, kind: str, ident: str, key: str, row: dict[str, Any]) -> Verified:
    """A scheduled run has no request email: ONE new email to its requester,
    who must still be the authored scheduled recipient, or nothing. A
    negotiation task is announced by its notices, never itself."""
    if kind == "negotiation_task":
        if not row.get("notice"):
            raise BindingRefused(
                f"{_NOUN[kind]} task {ident} is announced by its notices, never itself; nothing was sent"
            )
        subject = negotiation_subject(row)
    elif kind == "note_task":
        subject = str(row.get("subject") or "").strip()
        if not subject:
            raise BindingRefused(f"{_NOUN[kind]} task {ident} records no subject; nothing was sent")
    else:
        subject = scheduled_subject(str(row["request_ref"]))
    if not _scheduled_recipient_ok(broker, kind, str(row["requester"])):
        raise BindingRefused(
            f"{_NOUN[kind]} task {ident}'s recipient is no longer the authored scheduled recipient "
            "and a Named Administrator; nothing was sent"
        )
    return Verified(
        kind=kind,
        key=key,
        task_id=ident,
        internet_message_id="",
        graph_message_id="",
        sender=normalize_address(str(row["requester"])),
        conversation_id="",
        mode=MODE_NEW_MESSAGE,
        subject=subject,
        row=row,
    )


def _verify_bare_message(ops: MsGraphOps, db_path: str, found: dict[str, Any], now: datetime | None) -> str:
    """A bare message binding's once-only and recency checks; its reply key."""
    key = f"message:{found['internet_message_id']}"
    if spent := bound_replies.spent(db_path, key, "that email", "one bound reply"):
        raise BindingRefused(spent[0])
    moment = now or datetime.now(timezone.utc)
    since = (moment - timedelta(days=RECENCY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not found["received_at"] or found["received_at"] < since:
        raise BindingRefused(f"that email is older than {RECENCY_DAYS} days; a bound reply answers recent mail only")
    why = _inbound_turn_did_not_reply(db_path, found["graph_message_id"], since)
    if why:
        raise BindingRefused(why)
    if msgraph_lookup.sent_in_conversation_since(ops, found["conversation_id"], found["received_at"]):
        raise BindingRefused("that email has already been answered from this mailbox")
    return key


def verify(broker: BrokerContext, raw: Any, *, now: datetime | None = None) -> Verified:
    """Every check, fresh, from the mailbox, the ledgers and the live customer.yaml."""
    ops = _ops(broker)
    db_path = str(broker.audit_db_path)
    kind, ident = _parse(raw)
    task_id, expected_sender, imid, key = "", "", "", ""
    row: dict[str, Any] | None = None
    if kind in TASK_KINDS:
        row, key = _verify_task(broker, kind, ident, db_path)
        if kind in SCHEDULED_LANES and row.get("trigger") == "scheduled":
            return _verify_scheduled(broker, kind, ident, key, row)
        task_id, expected_sender = ident, row["requester"]
        found = request_email(ops, str(row["request_ref"] or ""))
        if found is not None:
            imid = found["internet_message_id"]
            if kind == "handed_task":
                # A handed request row names its request email, not a person: the reply goes to that email's
                # sender, who must still be someone this seat may answer (reply_refusal below).
                expected_sender = found["sender"]
    elif kind == "message_graph":
        found = msgraph_lookup.received_by_graph_id(ops, ident)
    else:
        found = msgraph_lookup.find_received(ops, ident)
    if found is None or not found["graph_message_id"]:
        raise BindingRefused("that email is not in this seat's Inbox as a received message")
    sender = found["sender"]
    refused = reply_refusal(broker.customer_path, sender, expected_sender, task=kind in TASK_KINDS)
    if refused is not None:
        raise BindingRefused(refused)
    if kind in TASK_KINDS:
        row = since_request(row, found.get("received_at"))
        email = found["graph_message_id"]
        answered = after_finish(
            ops, _NOUN[kind], kind, ident, row, found["conversation_id"], email=email, db_path=db_path
        )
        if answered:
            raise _task_refused(answered, "thread_answered")
        if kind not in ("handed_task", "note_task") and bound_replies.no_reply_handed_answered(db_path, imid):
            # Nothing had answered the email, so the workspace answered all of it while the task still ran.
            raise _task_refused(
                f"the email that asked for {_NOUN[kind]} task {ident} was already answered by the workspace; a second "
                "reply is refused and nothing was sent. What the task filed is on its ledger.",
                "workspace_answered",
            )
    else:
        key = _verify_bare_message(ops, db_path, found, now)
        imid, kind = found["internet_message_id"], "message"
    return Verified(
        kind=kind,
        key=key,
        task_id=task_id,
        internet_message_id=imid,
        graph_message_id=found["graph_message_id"],
        sender=sender,
        conversation_id=found["conversation_id"],
        row=row,
    )


def _audit(broker: BrokerContext, outcome: str, raw: Any, *, v: Verified | None = None, reason: str = "") -> None:
    """One REPLY_BINDING row per verdict. Ids and a hashed sender, never a body."""
    if broker.ledger is None:
        return
    binding = raw if isinstance(raw, dict) else {}
    meta: dict[str, Any] = {
        "outcome": outcome,
        "kind": str(binding.get("kind") or ""),
        **({"task_id": binding["task_id"]} if isinstance(binding.get("task_id"), str) else {}),
    }
    if v is not None:
        meta.update(
            {
                "binding_key": v.key,
                "graph_message_id": v.graph_message_id,
                "internet_message_id": v.internet_message_id,
                "sender_key": sender_key(v.sender),
            }
        )
    if reason:
        meta["reason"] = reason[:300]
    broker.ledger.append(
        {
            "action_type": AUDIT_TYPE,
            "actor": "workspace-broker",
            "actor_role": "broker",
            "metadata": json.dumps(meta, sort_keys=True, separators=(",", ":")),
        }
    )


def _verified_or_audited(broker: BrokerContext, raw: Any, outcome_prefix: str) -> Verified:
    try:
        return verify(broker, raw)
    except MsGraphRefused as exc:
        _audit(broker, f"{outcome_prefix}_refused", raw, reason=str(exc))
        if isinstance(exc, BindingRefused):
            raise
        raise BindingRefused(str(exc)) from exc
    except MsGraphTransportError as exc:
        # The mailbox could not be read. Not a refusal (nothing was decided),
        # but still a verdict someone may need to find: recorded, then raised.
        _audit(broker, f"{outcome_prefix}_error", raw, reason=str(exc))
        raise


def bind_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Check a binding without sending. A refusal is a verdict, not an error,
    so the agent can relay the reason; a transport fault still raises."""
    raw = request.get("binding")
    try:
        v = _verified_or_audited(broker, raw, "bind")
    except BindingRefused as exc:
        code = {"code": exc.code} if exc.code else {}
        return {"ok": True, "bound": False, "reason": str(exc), **code}
    _audit(broker, "bound", raw, v=v)
    return {
        "ok": True,
        "bound": True,
        "kind": v.kind,
        "task_id": v.task_id,
        "internet_message_id": v.internet_message_id,
        # The overlay records this as the reply's in_reply_to.
        "graph_message_id": v.graph_message_id,
        # The person the reply will reach. The overlay locks the draft to it
        # and runs its floors against it; it cannot change it.
        "sender": v.sender,
        "conversation_id": v.conversation_id,
        # "new_message" only for a scheduled litigation task, a negotiation notice or a new-message
        # SMD note: the broker sets
        # the recipient (``sender``) and this subject; the caller sends a body.
        "mode": v.mode,
        **({"subject": v.subject} if v.subject else {}),
        # The exact texts a reply the send holds to its words may be
        # (fixed_wording, rendered by code from the task's row and the broker's
        # own reads). Nothing at all on a reply the send will not refuse.
        **reply_text.bind_keys(broker, v.kind, v.row),
    }


def _bound_body(v: Verified, payload: dict[str, Any], bound_ops: MsGraphOps) -> tuple[dict[str, Any], Any]:
    """The wire body and the ops call for a verified binding: a reply on the
    verified email, or (a scheduled litigation task, a negotiation notice or a new-message SMD
    note) one new message whose
    recipient and subject are the broker's; a caller's to/cc/bcc/subject and
    attachments are never read. A handed request's reply carries the papers its
    own row holds (``handover_settle.papers``), to the person who asked alone."""
    html = {"html": payload["html"]} if isinstance(payload.get("html"), str) and payload["html"].strip() else {}
    comment = str(payload.get("comment") or "")
    if v.mode != MODE_NEW_MESSAGE:
        html |= handed_settle.reply_files(v.kind, v.row) | ({"asker_only": True} if payload.get("asker_only") else {})
        return {"message_id": v.graph_message_id, "comment": comment, **html}, bound_ops.reply
    if not (comment.strip() or html):
        raise BindingRefused("refusing to send an empty message")
    return {"to": [v.sender], "subject": v.subject, "body_text": comment, **html}, bound_ops.send


def reply_verb(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Verify again, claim at the POST, reply through the audited transmit."""
    ops = _ops(broker)
    payload = request.get("payload")
    if not isinstance(payload, dict):
        raise ValueError(f"{action} requires a 'payload' object")
    raw = request.get("binding")
    v = _verified_or_audited(broker, raw, "send")
    reply_text.check_send(broker, v.kind, v.row, payload, partial(_audit, broker, raw=raw, v=v))
    db_path = str(broker.audit_db_path)
    session_id = str(request.get("session_id") or "").strip()
    bound_ops, state = _claiming_ops(broker, ops, v, session_id)
    body, transmit = _bound_body(v, payload, bound_ops)
    extra, papers = request.get("audit_extra"), body.get("attachments") or []
    given = extra if isinstance(extra, dict) else {}
    audit_extra = {**given, "reply_binding": v.key, **handed_settle.hashes(papers)}
    try:
        result = dispatch_transmit(
            broker,
            action,
            # The participant fence's anchor is the email the broker just
            # verified, never one the caller named: a bound reply answers it.
            # A scheduled litigation task, a negotiation notice or a new-message SMD note has no
            # such email: its one new
            # message is fenced as a send on the skill's authored lane
            # (settings.scheduled_recipients), and names no anchor.
            {
                **request,
                "payload": body,
                "audit_extra": audit_extra,
                "anchor": None
                if v.mode == MODE_NEW_MESSAGE
                else {"kind": "graph_message", "graph_message_id": v.graph_message_id},
                "lane": None,
            },
            send=transmit,
            reply=transmit,
            internal_lane=SCHEDULED_LANES.get(v.kind) if v.mode == MODE_NEW_MESSAGE else None,
            refused=MsGraphRefused,
            transport=MsGraphTransportError,
            attempted_for_send=lambda _payload: [v.sender],
            identity_key="mailbox",
            channel="msgraph",
        )
    except Exception as exc:
        # Nothing to release for a failure before the POST: the claim is taken
        # only AT the POST, so such a failure never took one. A claim that was
        # taken means the POST was attempted, and the reply may have gone.
        if state["claimed"]:
            _settle_failed_post(broker, ops, v, raw, exc, str(state["claimed_at"]))
        if papers and handed_settle.papers_refused(exc, state["claimed"]):
            # Refused for good: SMD is told at once, never asked again. The reason is on the send's own audit row, not
            # here: ``task_notes`` reads these words, and the reason could hold a paper's own name.
            raise BindingRefused("the papers did not go") from exc
        raise
    _settle_sent(broker, db_path, v, result)
    handed_settle.discard(papers)
    return result


def _claiming_ops(broker: BrokerContext, ops: MsGraphOps, v: Verified, session_id: str) -> tuple[MsGraphOps, dict]:
    """A per-call copy of ``ops`` whose FIRST SENDING POST takes ``v``'s once-only
    claim and asks the task's ledger, and nothing earlier: every GET, every
    refusal and every POST made on the read credential (which builds a draft and
    can send nothing) before it leaves the one reply unspent. ``state`` says
    whether the claim was taken, and when."""
    db_path = str(broker.audit_db_path)
    state: dict[str, Any] = {"claimed": False, "claimed_at": ""}
    original = ops._request

    def claiming_request(path: str, method: str, body: Any, **kw: Any) -> dict[str, Any]:
        # The claim rides the first POST not made on the read credential: a
        # reply with papers builds and re-reads its draft first, and a draft
        # that does not read back right leaves the one reply unspent.
        if method == "POST" and kw.get("role") != "read" and not state["claimed"]:
            if not bound_replies.claim(db_path, v.key, v.graph_message_id, v.internet_message_id, session_id):
                raise BindingRefused("that reply was already claimed by another send")
            try:
                marked = v.kind not in _LEDGER_MARKED_KINDS or bound_replies.unreplied(
                    _marking_ledger(broker, v.kind), v.task_id, _outcome(v)
                )
            except Exception:
                # The ledger could not be read: nothing has been sent, so
                # the one reply is given back rather than silently spent.
                bound_replies.release(db_path, v.key)
                raise
            if not marked:
                # The ledger's own record disagrees (this outcome was
                # already replied to): honor it, give back the claim, send nothing.
                bound_replies.release(db_path, v.key)
                raise BindingRefused("the task's record shows this outcome was already replied to")
            state["claimed"] = True
            state["claimed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return original(path, method, body, **kw)

    # A per-call copy, so the claim hook never touches the shared ops object
    # another broker thread is using.
    bound_ops = copy.copy(ops)
    bound_ops._request = claiming_request  # type: ignore[method-assign]
    return bound_ops, state


def _settle_sent(broker: BrokerContext, db_path: str, v: Verified, result: Any) -> None:
    """Settle a POST that returned. The send's own Sent Items lookup
    (``msgraph_ops._locate_sent``, retried with backoff) is the requester-side
    proof. Not found is not a failed send (the message is gone; resending would
    duplicate it), so it is settled ``sent`` and, for a task's reply, SMD is
    paged to look (proven delivery, 2026-10-13)."""
    lookup = str(result.get("lookup") or "") if isinstance(result, dict) else ""
    located = lookup.startswith("ok") if lookup else None
    if v.kind in _LEDGER_MARKED_KINDS:
        bound_replies.went(lambda: _marking_ledger(broker, v.kind), v.task_id, _outcome(v))
    bound_replies.settle(db_path, v.key, "sent", located)
    if located is not False or v.kind not in TASK_KINDS:
        return
    try:
        delivery_proof.append_alert(
            broker,
            work_kind=v.kind[: -len("_task")],
            task_id=v.task_id or v.key.split(":")[1],
            code="reply_not_in_sent_items",
            attempt=int(v.key.split(":")[2]) if v.key.count(":") >= 3 else 1,
            detail=f"the reply was sent and its Sent Items lookup said: {lookup}",
        )
    except (ValueError, OSError, sqlite3.Error):
        logger.exception("could not record the unlocated reply for %s", v.key)


def _outcome(v: Verified) -> str:
    """``<attempt>:<state>`` out of a task key, the ledger's reply key."""
    return v.key.split(":", 2)[2]


def _settle_failed_post(
    broker: BrokerContext, ops: MsGraphOps, v: Verified, raw: Any, exc: Exception, claimed_at: str
) -> None:
    """A POST that failed. A 4xx is Graph refusing the request, which sends
    nothing; if Sent Items also shows nothing in the conversation since the
    claim, the claim is RELEASED so the one reply is not silently spent. Every
    other failure, and a 4xx whose outcome cannot be confirmed, stays
    ``unknown`` for a person: a second email to a client is the worse error."""
    db_path = str(broker.audit_db_path)
    status = getattr(exc, "status", None)
    if isinstance(status, int) and 400 <= status < 500 and claimed_at:
        try:
            delivered = msgraph_lookup.sent_in_conversation_since(ops, v.conversation_id, claimed_at)
        except (MsGraphTransportError, MsGraphRefused):
            delivered = True
        if not delivered:
            bound_replies.release(db_path, v.key)
            _audit(
                broker, "send_released", raw, v=v, reason=f"Graph refused the reply (HTTP {status}); nothing was sent"
            )
            return
    bound_replies.settle(db_path, v.key, "unknown")
    _audit(broker, "send_unknown", raw, v=v, reason=str(exc))


VERBS: tuple[str, ...] = ("msgraph_reply_bind", "msgraph_reply_bound")

__all__ = [
    "AUDIT_TYPE",
    "KINDS",
    "MODE_NEW_MESSAGE",
    "MODE_REPLY",
    "VERBS",
    "BindingRefused",
    "Verified",
    "bind_verb",
    "task_ledger",
    "reply_verb",
    "scheduled_subject",
    "verify",
]
