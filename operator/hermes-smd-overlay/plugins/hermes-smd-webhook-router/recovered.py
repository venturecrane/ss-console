"""Who sent an email whose turn outlived the process that dispatched it.

Hermes keeps an admitted email through a restart and runs it in the next
process (2026-12-16). What this router decided about it, who sent it and whether
they are one of the firm's own, was only in the old one's memory.

So a colleague's request keeps, beside its row in ``shared.request_index``, the
delivery it came in on and whom this router had verified as its sender: addresses
and ids, never a word of the email. :func:`resolver` finds it by the delivery id
Hermes gives the resumed turn, and checks the sender against the roster as it
stands NOW. Only a colleague's request is kept, so anything not found is a
stranger's (``hermes-smd-inbound``).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from shared import inbound, inbound_message, read_volume, request_index
from shared.customer_config import CustomerConfig

logger = logging.getLogger(__name__)

#: Kept of the sender's record. Not its ``reply_text`` or ``subject``: those are the
#: email's words, and a turn without them reads the email itself.
_KEPT = (
    "sender_address",
    "message_id",
    "content_digest",
    "inbox_id",
    "internet_message_id",
    "conversation_id",
    "recipients",
)


def index_request(
    envelope: inbound.InboundEnvelope | None,
    dto: inbound_message.InboundMessage | None,
    delivery: str = "",
    skill: str = "",
) -> None:
    """Index one person's request for the request cards, or do nothing.

    Internal (rostered) senders only, and never an RFC 3834 auto-submitted
    message: a vendor notice or an out-of-office is not a request anyone
    waits on. The internetMessageId rides along because it is the key a queued
    demand or chronology task records as its ``request_ref``, and the verified
    sender because a restart may leave the turn to :func:`resolver`."""
    try:
        if envelope is None or dto is None:
            return
        if envelope.trust_class != inbound.TRUST_CLASS_INTERNAL or dto.auto_submitted is True:
            return
        internet_message_id = ""
        if isinstance(dto.provider_refs, dict):
            candidate = dto.provider_refs.get("internet_message_id")
            if isinstance(candidate, str):
                internet_message_id = candidate
        origin, trusted = inbound.SESSION_INBOUND_ORIGIN.of_delivery(delivery)
        kept = None
        if origin is not None and trusted:
            kept = json.dumps({"skill": skill, **{k: getattr(origin, k) for k in _KEPT}})
        request_index.record_inbound(
            vendor_message_id=dto.message_id,
            internet_message_id=internet_message_id,
            sender=dto.from_addr,
            subject=dto.subject,
            # The thread ties a follow-up to the request whose task it is
            # about; the opening is the person's OWN words (the reader's text
            # where the provider strips the quote), so a reply on a held task
            # pages SMD with what they said (shared.request_cards, held_reply).
            thread_ref=dto.thread_ref,
            body=dto.reply_text or dto.body_text,
            delivery=delivery if kept else None,
            delivery_sender=kept,
        )
    except Exception:  # noqa: BLE001 — a card is never worth a routing failure
        logger.debug("hermes-smd-webhook-router: request index skipped", exc_info=True)


def resolver(yaml_path: Any) -> Callable[[str, str], inbound.InboundOrigin | None]:
    """``shared.inbound.recover_origin`` for this seat."""

    def recover(delivery: str, session_id: str) -> inbound.InboundOrigin | None:
        try:
            kept = request_index.read_delivery(delivery)
            if kept is None:
                return None
            doc = json.loads(kept)
            fields = {k: doc[k] for k in _KEPT}
            origin = inbound.InboundOrigin(**{**fields, "recipients": tuple(doc["recipients"])})
            if not CustomerConfig.from_volume(str(yaml_path)).sender_on_roster(
                origin.sender_address
            ):
                return None
            read_volume.record_route(session_id, str(doc.get("skill") or ""))
            logger.info("hermes-smd-webhook-router: %s resumed with its sender", origin.message_id)
            return origin
        except Exception as exc:  # noqa: BLE001 - not settled means a stranger's
            logger.warning("hermes-smd-webhook-router: a turn resumed without its sender (%s)", exc)
            return None

    return recover


__all__ = ["index_request", "resolver"]
