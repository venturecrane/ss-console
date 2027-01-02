"""Whom an admitted email is from, as its own turn and every act in it look them up.

A reply goes back only to the address recorded here, and the roster, the record stores, rule changes and send-as all
ask it who is behind the turn. So it is read off the verified message and nothing else, and an email without both a
sender and a message id leaves none: then nothing can be sent in answer."""

from __future__ import annotations

import logging
import threading

from core.gatekeeper import inbound, inbound_bodies
from core.gatekeeper.delivery import Delivery
from core.gatekeeper.inbound_message import InboundMessage
from core.gatekeeper.seat import Seat

from shared import msgraph_broker

logger = logging.getLogger(__name__)


def _reference(email: InboundMessage, name: str) -> str:
    value = email.provider_refs.get(name)
    return value if isinstance(value, str) else ""


def origin_of(email: InboundMessage | None, content: str) -> inbound.InboundOrigin | None:
    """The sender to record for ``email``, or None. Also keeps its body for the code that checks a forwarded draft's
    wording (``core/gatekeeper/inbound_bodies.py``)."""
    if email is None or not email.from_addr or not email.message_id:
        return None
    inbound_bodies.note(email.message_id, email.body_text, email.provider_new_text)
    return inbound.InboundOrigin(
        sender_address=email.from_addr,
        message_id=email.message_id,
        content_digest=inbound.content_digest(content),
        inbox_id=_reference(email, "inbox_id") or email.mailbox,
        internet_message_id=_reference(email, "internet_message_id"),
        conversation_id=_reference(email, "conversation_id") or email.thread_ref or "",
        reply_text=email.reply_text,
        auto_submitted=email.auto_submitted,
        recipients=tuple(dict.fromkeys([*email.to, *email.cc])),
        subject=email.subject,
    )


def record(seat: Seat, origin: inbound.InboundOrigin, delivery: Delivery, *, trusted: bool) -> None:
    """Keep the sender for the delivery's own turn, and see whether the email answers something sent for a colleague."""
    inbound.SESSION_INBOUND_ORIGIN.record(delivery.session_id, origin, delivery=delivery.turn_key, trusted=trusted)
    try:
        match_send_as(seat, origin)
    except Exception:  # noqa: BLE001 - a missed notice never touches the email itself
        logger.debug("router: send-as match skipped", exc_info=True)


def match_send_as(seat: Seat, origin: inbound.InboundOrigin) -> None:
    """Tell the Broker an email came in on a conversation, in case an approved send-as message opened it. The Broker
    then tells the approver, by its own path. In a thread, because a dispatch never waits on a notice."""
    if not origin.conversation_id:
        return
    try:
        if not seat.config().staff_send_as:
            return
    except Exception:  # noqa: BLE001 - settings that will not read match nothing
        return
    threading.Thread(target=_ask_broker, args=(origin,), name="smd-send-as-match", daemon=True).start()


def _ask_broker(origin: inbound.InboundOrigin) -> None:
    try:
        result = msgraph_broker.send_as_match_reply(
            conversation_id=origin.conversation_id,
            internet_message_id=origin.internet_message_id,
            from_addr=origin.sender_address,
        )
        if isinstance(result, dict) and result.get("matched"):
            logger.info("router: inbound matched send-as %s; the broker tells the approver", result.get("tag"))
    except Exception:  # noqa: BLE001 - a missed notice never touches the email itself
        logger.warning("router: send_as_match_reply failed; the email is unaffected", exc_info=True)
