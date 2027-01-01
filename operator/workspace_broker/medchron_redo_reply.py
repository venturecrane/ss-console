"""Whether a redo could be answered in the delivered task's thread, checked before it stages.

WHY (2026-12-03, the bug review of the redo). A redo files a new chronology and
replies in the thread of the email that asked for the delivered one. That email
was never looked up before the redo ran, so a redo whose request email had left
the seat's Inbox filed a document the firm was never told about, with no reply
possible. ``redo_form`` now sends a check-only submit before it stages anything;
every submit check runs (``medchron_verbs``), and the verb table's wrapper
(``verbs._medchron``) resolves the request email with the one lookup a reply
binds through (``reply_binding.request_email``).
"""

from __future__ import annotations

from typing import Any

from .broker_context import BrokerContext
from .msgraph_ops import MsGraphRefused, MsGraphTransportError
from .recipient_policy import reply_refusal
from .reply_binding import _ops, request_email


def refusal(broker: BrokerContext, ref: Any, requester: Any) -> str | None:
    """Why the redo's reply could not be sent in the delivered task's thread, or
    None: its request email must resolve in this seat's Inbox, and its sender
    pass the rule ``reply_binding.verify`` binds a task's reply by
    (``recipient_policy.reply_refusal``: one the seat may reply to, and the
    task's requester)."""
    text = str(ref or "").strip()
    if not text:
        return "redo_refused:no_reply: the delivered task records no request email, so the redo could not be answered"
    try:
        found = request_email(_ops(broker), text)
    except (ValueError, MsGraphRefused, MsGraphTransportError) as exc:
        return f"redo_refused:no_reply: the request email could not be looked up ({exc}); nothing was queued"
    if found is None or not found.get("graph_message_id"):
        return (
            "redo_refused:no_reply: the delivered task's request email is not in this seat's Inbox as a received "
            "message, so the redo's reply could not be sent in its thread; nothing was queued"
        )
    refused = reply_refusal(broker.customer_path, str(found.get("sender") or ""), requester, task=True)
    if refused is not None:
        return f"redo_refused:no_reply: {refused}, so the redo's reply could not be sent; nothing was queued"
    return None


__all__ = ["refusal"]
