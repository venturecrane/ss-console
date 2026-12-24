"""A machine's email is no one's request: dropped before any turn.

An out-of-office, a vacation responder or a list mailing that reaches the seat
(``shared/automatic_mail.py`` decides, from the email's own standard headers)
opens no model turn, no request card, no hand-over row and no NO REPLY alarm.
The router calls :func:`attempt` right after the delivery is verified, so a
forged one is still refused as forged. Each connector sets the verdict on the
inbound record (``InboundMessage.auto_submitted``): AgentMail from its headers,
Microsoft 365 from the poller's per-message header read.

The record is one ``WEBHOOK_SUPPRESSED`` row (reason ``automatic_mail``, the
source and the message id; never an address or the text), the type the gate
and the calendar plugin already write for mail that woke no turn. No
``INBOUND_RECEIVED`` is written, so the work-health triage raises nothing.
"""

from __future__ import annotations

import logging
from typing import Any

from shared import automatic_mail, inbound_message
from shared.audit_contract import INSERT_SQL, agent_event_params

logger = logging.getLogger(__name__)


def attempt(source: str, payload: Any, client: Any | None) -> dict | None:
    """``{"action": "skip"}`` for automatic mail, after writing its row with
    ``client`` when there is one; ``None`` for every other delivery, which then
    flows exactly as before. Never raises: undecidable is a person's mail."""
    try:
        dto = inbound_message.normalize_inbound(source, payload)
        if dto is None or dto.auto_submitted is not True:
            return None
    except Exception:  # noqa: BLE001 - undecidable is delivered, never dropped
        logger.debug("hermes-smd-webhook-router: automatic-mail check skipped", exc_info=True)
        return None
    logger.info(
        "hermes-smd-webhook-router: %s is automatic mail (%s); not run", dto.message_id, source
    )
    if client is not None:
        try:
            metadata = {
                "reason": automatic_mail.REASON,
                "source": source,
                "message_id": dto.message_id,
            }
            client.execute(
                INSERT_SQL, *agent_event_params(action_type="WEBHOOK_SUPPRESSED", metadata=metadata)
            )
        except Exception:  # noqa: BLE001 - a missing row never undoes the drop
            logger.warning(
                "hermes-smd-webhook-router: automatic-mail row not written", exc_info=True
            )
    return {"action": "skip"}
