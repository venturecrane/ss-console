"""An email's turn has ended: the NO REPLY check looks at it now, not in half an hour.

A turn can end with nothing said to the person (2026-12-16). On a Graph seat the
model's final text goes to nobody (``text_delivery.ADAPTERS``); a tool can fail;
the model can be told to say nothing about a rule and find nothing else to say;
it can simply stop. Nothing noticed until the half-hour check.

So the end of EVERY email turn is put on the request index, and the same NO REPLY
check (``shared.no_reply_handover.due``) takes the email
:data:`shared.no_reply_handover.TURN_SETTLES` later, by the same rule as at half
an hour: a reply, a job or a hand-over on record means there is nothing to do.
This module judges nothing. Whether the turn was right to say nothing is left to
whoever the check hands the email to, as it always was.

The half-hour check stays behind it, for a turn whose end is never seen.
"""

from __future__ import annotations

import logging

from shared import request_index

logger = logging.getLogger(__name__)


def note(message_id: str) -> None:
    """The turn that ``message_id`` opened is over, its own deliveries included.
    "" (a wake, a cron) and an email that is not listed are nobody's wait."""
    if message_id:
        request_index.mark_turn_ended(message_id)


def log_dropped(message_id: str, session_id: str, text: str) -> None:
    """A turn's final text that this seat sends to nobody, so it can be counted.
    Ids and a length; never the text."""
    logger.warning(
        "hermes-smd-reply: turn text dropped: email=%s session=%s chars=%d",
        message_id,
        session_id,
        len(text),
    )


def log_lost(message_id: str, session_id: str, status: dict) -> None:
    """A turn whose final text never reached the delivery at all."""
    logger.error(
        "hermes-smd-reply: the email %s from a rostered sender got NO reply: the turn's "
        "final text never reached delivery (session=%s completed=%s failed=%s "
        "interrupted=%s). If Hermes logged \"Hook 'post_llm_call' ... skipped\" for "
        "this turn, the hook dispatcher dropped it.",
        message_id,
        session_id,
        status.get("completed"),
        status.get("failed"),
        status.get("interrupted"),
    )


__all__ = ["log_dropped", "log_lost", "note"]
