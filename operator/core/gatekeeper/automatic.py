"""A machine's answer to the Operator's own email is dropped before any turn.

An out-of-office reply to something the Operator sent starts no turn, makes no request card and raises no alarm. The
rule is ``shared.automatic_mail.drops``: automatic by its own headers, AND an answer to mail this seat sent, AND with
nothing attached, AND not from a device the firm lists. Anything else, and anything that cannot be settled, is
delivered. The one trace is a ``WEBHOOK_SUPPRESSED`` entry, which carries no address and no words."""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import receipt
from core.gatekeeper.admission import Sender
from core.gatekeeper.seat import Seat

from shared import automatic_mail, request_index

logger = logging.getLogger(__name__)


def _answers_own_mail(email: Any) -> bool:
    """Microsoft 365's poller has already looked the parent up in the mailbox's Sent Items; an AgentMail email's
    parents are looked up in the seat's own record of what it sent."""
    if email.answers_own_mail:
        return True
    if not email.reply_to:
        return False
    sent = request_index.read_reply_openings(0.0)
    return any(parent in sent for parent in email.reply_to)


def _is_dropped(seat: Seat, email: Any) -> bool:
    if email is None or not email.automatic:
        return False
    return automatic_mail.drops(
        automatic=True,
        answers_own_mail=_answers_own_mail(email),
        has_attachments=email.has_attachments,
        device=seat.config().device_reply_target(email.from_addr) is not None,
    )


def settles(seat: Seat, sender: Sender) -> bool:
    """Whether this email is such an answer, and so is dropped. Never raises."""
    try:
        email = sender.message
        if email is None or not _is_dropped(seat, email):
            return False
    except Exception:  # noqa: BLE001 - what cannot be settled is delivered
        logger.debug("router: automatic-mail check skipped", exc_info=True)
        return False
    logger.info("router: %s answers the seat's own mail; not run", email.message_id)
    try:
        seat.record(
            "WEBHOOK_SUPPRESSED",
            {
                "reason": automatic_mail.REASON,
                "source": sender.source,
                "message_id": email.message_id,
                **receipt.header_marks(email),
            },
        )
    except Exception:  # noqa: BLE001 - a missing entry never undoes the drop
        logger.warning("router: automatic-mail entry not written", exc_info=True)
    return True
