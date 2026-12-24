"""Microsoft 365: read the automatic-mail signals of one inbound email.

The delta poll selects no headers (``msgraph_client.DELTA_SELECT``; changing it
restarts every seat's cursor), so the poller calls :func:`mark` per email just
before forwarding it. ONE read of the message, documented by Microsoft:

* ``internetMessageHeaders`` and ``hasAttachments`` by ``$select`` (Graph
  message resource; headers are "Requires $select to retrieve");
* the message class, ``PidTagMessageClass`` (property tag ``0x001A``), by
  ``$expand=singleValueExtendedProperties($filter=id eq 'String 0x001A')``
  (Graph "Get singleValueLegacyExtendedProperty", proptag id format). It is the
  signal an automatic reply carries even where the headers do not come back.

Only an email the read finds automatic, or whose headers could not be read, is
looked up once more: does it answer mail this mailbox sent? Its In-Reply-To in
Sent Items, or, for Exchange's automatic-reply type with no In-Reply-To, its
conversation in Sent Items (the record ``workspace_broker`` already checks for
the send-as forgery guard; every send saves to Sent Items).

The verdicts land on the forwarded DTO (``automatic``,
``answers_own_mail``, ``has_attachments``, ``headers_unread``) and the router
applies ``automatic_mail.drops``. A failed read is no verdict: the DTO goes on
exactly as it was, logged under its own reason code (:data:`READ_THROTTLED`,
:data:`READ_TIMEOUT`, :data:`READ_FAILED`), never as a channel-health failure
(``MsGraphClient.read_quiet``).
"""

from __future__ import annotations

import logging
from typing import Any

from shared import automatic_mail

logger = logging.getLogger(__name__)

READ_THROTTLED = "automatic_read_throttled"
READ_TIMEOUT = "automatic_read_timeout"
READ_FAILED = "automatic_read_failed"

#: ``PidTagMessageClass`` in Graph's proptag id format.
MESSAGE_CLASS_ID = "String 0x001A"
_SIGNALS = {
    "$select": "internetMessageHeaders,hasAttachments,conversationId",
    "$expand": f"singleValueExtendedProperties($filter=id eq '{MESSAGE_CLASS_ID}')",
}
_SENT_ITEMS = "mailFolders/sentitems/messages"


def _reason(exc: Exception) -> str:
    status = getattr(exc, "status", None)
    if status == 429:
        return READ_THROTTLED
    if status in (0, 408) or isinstance(exc, TimeoutError):
        return READ_TIMEOUT
    return READ_FAILED


def _message_class(signals: dict) -> object:
    """The one property the ``$expand`` filter asked for. Read by position, not
    by its echoed id, whose spelling Graph may normalize (``0x1A``)."""
    props = signals.get("singleValueExtendedProperties")
    first = props[0] if isinstance(props, list) and props else None
    return first.get("value") if isinstance(first, dict) else None


def _in_sent_items(client: Any, field: str, value: str) -> bool:
    escaped = value.replace("'", "''")
    page = client.read_quiet(
        _SENT_ITEMS, {"$select": "id", "$top": "1", "$filter": f"{field} eq '{escaped}'"}
    )
    found = page.get("value") if isinstance(page, dict) else None
    return isinstance(found, list) and bool(found)


def _own_mail(client: Any, headers: object, conversation: object) -> tuple[bool, bool]:
    """``(its In-Reply-To is in Sent Items, its conversation is)``. The second is
    looked up only for an email with no In-Reply-To."""
    parents = automatic_mail.reply_to(headers)
    if parents:
        return any(_in_sent_items(client, "internetMessageId", p) for p in parents), False
    if isinstance(conversation, str) and conversation:
        return False, _in_sent_items(client, "conversationId", conversation)
    return False, False


def mark(client: Any, dto: dict[str, Any]) -> dict[str, Any]:
    """``dto`` with the automatic-mail verdicts set (module doc). Never raises."""
    message_id = dto.get("message_id") or ""
    try:
        signals = client.read_quiet(f"messages/{message_id}", _SIGNALS)
        signals = signals if isinstance(signals, dict) else {}
        headers = signals.get("internetMessageHeaders")
        unread = not (isinstance(headers, list) and headers)
        oof_type = automatic_mail.is_automatic_reply_class(_message_class(signals))
        automatic = oof_type or automatic_mail.is_automatic(headers)
        if not (automatic or unread):
            return dto
        conversation = signals.get("conversationId") or dto.get("thread_ref")
        replied, in_conversation = _own_mail(client, headers, conversation)
    except Exception as exc:  # noqa: BLE001 - an unread signal never holds mail
        logger.info(
            "msgraph: %s on %s (%s); forwarded as before",
            _reason(exc),
            message_id,
            type(exc).__name__,
        )
        return dto
    if automatic:
        dto["automatic"] = True
        dto["answers_own_mail"] = replied or (oof_type and in_conversation)
        dto["has_attachments"] = signals.get("hasAttachments") is not False
    if unread and in_conversation:
        dto["headers_unread"] = True
    return dto


__all__ = ["MESSAGE_CLASS_ID", "READ_FAILED", "READ_THROTTLED", "READ_TIMEOUT", "mark"]
