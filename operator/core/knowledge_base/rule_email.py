"""One received email, read fresh from the seat's own mailbox, for a rule stated in it. Stdlib only.

``rule_record_verbs._evidence`` is the one reader: SMD's rule record step, the seat's own (``rule_record_stated``) and
an undo (``rule_undo``) all check the email there. The mailbox is Microsoft 365, or AgentMail on a seat with no Microsoft one,
and either gives the same answer: who really sent it, its ids, when it arrived, its subject and the new words in it.

WHO REALLY SENT IT. A Microsoft tenant vouches for the sender. An AgentMail ``From`` is only a claim, and an email with
a forged one is logged arriving too, so the provider's own verdicts must back it, by the rule the seat's router uses
(``core.gatekeeper.sender_auth``). Both refuse an email this mailbox sent itself, and one that asks for replies elsewhere.

THE NEW WORDS ONLY. Microsoft's ``uniqueBody`` (``body`` when it gives none), or AgentMail's extracted copy, which the
provider makes without the quoted history. AgentMail's full ``text`` and ``html`` hold the quotes and are never read.
"""

from __future__ import annotations

import re
from typing import Any

from workspace_broker import msgraph_lookup
from workspace_broker.agentmail_ops import AgentMailOps, AgentMailRefused
from workspace_broker.broker_context import BrokerContext
from workspace_broker.msgraph_ops import MsGraphOps, MsGraphRefused
from core.knowledge_base.rule_record_words import NotTheirRule, RecordRefused

_GRAPH_ID = re.compile(r"^[A-Za-z0-9=_-]{16,512}$")
#: AgentMail's id is the email's own Message-ID, whose characters its sender's mail program chose.
_AGENTMAIL_ID = re.compile(r"^[!-~]{1,512}$")
_SOURCE_SELECT = "id,subject,body,uniqueBody"


def address(broker: BrokerContext) -> str | None:
    """The seat's own mailbox address, or None on a seat with no mailbox the broker can read."""
    if broker.msgraph is not None:
        return broker.msgraph.mailbox()
    return broker.agentmail.inbox_id() if broker.agentmail is not None else None


def read(broker: BrokerContext, message_id: str) -> dict[str, Any]:
    """``{sender, email, bodies}``: ``email`` as the rule's record keeps it, ``bodies`` the new words, best copy first, each
    ``{contentType, content}``. Raises ``RecordRefused``; a mailbox that cannot be read raises its transport error."""
    try:
        if broker.msgraph is not None:
            return _microsoft(broker.msgraph, message_id)
        if broker.agentmail is not None:
            return _agentmail(broker.agentmail, message_id)
    except (MsGraphRefused, AgentMailRefused) as exc:
        raise RecordRefused(str(exc)) from exc
    raise RecordRefused("this seat has no mailbox to check the email against")


def _answer(sender: str, message_id: str, internet_id: str, received_at: str, subject: str, *bodies: Any) -> dict:
    email = {
        "graph_message_id": message_id,
        "internet_message_id": internet_id,
        "received_at": received_at,
        "subject": subject,
    }
    return {"sender": sender, "email": email, "bodies": bodies}


def _microsoft(ops: MsGraphOps, gid: str) -> dict[str, Any]:
    if not _GRAPH_ID.match(gid):
        raise RecordRefused("message_id must be the email's Graph id (the requests index's vendor_message_id)")
    found = msgraph_lookup.received_by_graph_id(ops, gid)
    if found is None or not found["graph_message_id"]:
        raise RecordRefused("that email is not in this seat's Inbox as a received message")
    source = msgraph_lookup._read(ops, ops._mail_path("messages", gid) + f"?$select={_SOURCE_SELECT}")
    if not isinstance(source, dict) or str(source.get("id") or "") != gid:
        raise RecordRefused("the mailbox answered for a different message than the one named; refusing")
    bodies = (source.get("uniqueBody"), source.get("body"))
    subject = str(source.get("subject") or "")
    return _answer(found["sender"], gid, found["internet_message_id"], found["received_at"], subject, *bodies)


def _agentmail(ops: AgentMailOps, message_id: str) -> dict[str, Any]:
    # Imported here: only an AgentMail seat needs the overlay's module, and without it no email is taken as real.
    from core.gatekeeper import sender_auth

    if not _AGENTMAIL_ID.match(message_id):
        raise RecordRefused("message_id must be the email's AgentMail id (the requests index's vendor_message_id)")
    sender, found = ops.received(message_id)
    if str(found.get("message_id") or "") != message_id:
        raise RecordRefused("the mailbox answered for a different message than the one named; refusing")
    real, why = sender_auth.evaluate(sender, found.get("authentication_results"))
    if not real:
        raise NotTheirRule(f"nothing shows that email really came from {sender} ({why})")
    if set(ops.reply_targets(found)) - {sender}:
        raise RecordRefused("that email asks for replies to go to an address other than its sender; refusing")
    # ``created_at`` is AgentMail's own clock; ``timestamp`` is when the sender's mail program says it was sent.
    at = str(found.get("created_at") or found.get("timestamp") or "")
    bodies = [{"contentType": kind, "content": found.get(f"extracted_{kind}") or ""} for kind in ("html", "text")]
    return _answer(sender, message_id, message_id, at, str(found.get("subject") or ""), *bodies)


__all__ = ["address", "read"]
