"""A machine's answer to the Operator's own email: dropped before any turn.

An out-of-office reply to a notice the Operator sent opens no model turn, no
request card, no handed request row and no NO REPLY alarm. The rule is
``shared.automatic_mail.drops`` (automatic by its own headers or type, AND an
answer to mail this seat sent, AND no attachment, AND not an authored
``scope.device_senders`` sender); every other email flows exactly as before.
The router calls :func:`attempt` right after the delivery is verified, so a
forged one is still refused as forged.

Who sent what: Microsoft 365's poller resolves the email's In-Reply-To against
the mailbox's Sent Items (``shared.msgraph_automatic``) and carries
``answers_own_mail``; an AgentMail email's ``reply_to`` ids are looked up here,
in the seat's record of every reply it sent (``shared.request_index``
``replies``, keyed by the sent message's id).

The record is one ``WEBHOOK_SUPPRESSED`` row (reason ``automatic_mail``, the
source and the message id; never an address or the text), the type the gate
and the calendar plugin already write for mail that woke no turn. No
``INBOUND_RECEIVED`` is written, so the work-health triage raises nothing.
:func:`audit_marks` adds ``headers_unread`` to whichever row an email gets, so
a reply into the seat's own conversation whose headers Graph did not return is
counted from its first arrival.
"""

from __future__ import annotations

import logging
from typing import Any

from core.recorder.contract import agent_event_params
from core.recorder.table import INSERT_SQL

from shared import automatic_mail, inbound_message, request_index
from shared.customer_config import CustomerConfig

logger = logging.getLogger(__name__)


def audit_marks(dto: Any) -> dict:
    """``{"headers_unread": True}`` for an email marked so, else ``{}``."""
    return {"headers_unread": True} if getattr(dto, "headers_unread", False) is True else {}


def _answers_own_mail(dto: Any) -> bool:
    if dto.answers_own_mail:
        return True
    if not dto.reply_to:
        return False
    sent = request_index.read_reply_openings(0.0)
    return any(parent in sent for parent in dto.reply_to)


def _decide(source: str, payload: Any, yaml_path: Any) -> Any:
    """The email when it is to be dropped, else None. Raises when undecidable."""
    dto = inbound_message.normalize_inbound(source, payload)
    if dto is None or dto.automatic is not True:
        return None
    device = CustomerConfig.from_volume(str(yaml_path)).device_reply_target(dto.from_addr)
    verdict = automatic_mail.drops(
        automatic=True,
        answers_own_mail=_answers_own_mail(dto),
        has_attachments=dto.has_attachments,
        device=device is not None,
    )
    if not verdict:
        logger.info("hermes-smd-webhook-router: %s is automatic; delivered", dto.message_id)
        return None
    return dto


def attempt(source: str, payload: Any, client: Any | None, yaml_path: Any) -> dict | None:
    """``{"action": "skip"}`` for an email the rule drops, after writing its row
    with ``client`` when there is one; ``None`` for every other delivery, which
    then flows exactly as before. Never raises: undecidable is delivered."""
    try:
        dto = _decide(source, payload, yaml_path)
    except Exception:  # noqa: BLE001 - undecidable is delivered, never dropped
        logger.debug("hermes-smd-webhook-router: automatic-mail check skipped", exc_info=True)
        return None
    if dto is None:
        return None
    logger.info(
        "hermes-smd-webhook-router: %s answers the seat's own mail; not run", dto.message_id
    )
    if client is not None:
        try:
            metadata = {
                "reason": automatic_mail.REASON,
                "source": source,
                "message_id": dto.message_id,
                **audit_marks(dto),
            }
            client.execute(
                INSERT_SQL, *agent_event_params(action_type="WEBHOOK_SUPPRESSED", metadata=metadata)
            )
        except Exception:  # noqa: BLE001 - a missing row never undoes the drop
            logger.warning(
                "hermes-smd-webhook-router: automatic-mail row not written", exc_info=True
            )
    return {"action": "skip"}
