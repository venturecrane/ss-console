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

The half-hour check stays behind it, for a turn whose end is never seen. It counts
from the turn's last tool call (:func:`acted`), so a long turn still at work is
left to finish, and one that hangs is taken half an hour after it went quiet.

The turn's closing text is kept with its end (2026-12-30): a turn that leaves an email for someone else says
nothing to the sender and ends on a note (``shared.silence.HAND_OVER``), which goes to whoever answers.

A turn that says "Let me look into that" hands its email to the workspace and may go on
filing (2026-12-29). So the email's row is marked while the turn runs (:func:`owe_reply`),
as ``shared.whole_email`` marks the ones it holds: the workspace's reply waits for the end.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from shared import (
    answered_messages,
    inbound,
    reply_could_not,
    request_index,
    silence,
    smd_owed,
    whole_email,
)

logger = logging.getLogger(__name__)


#: The length of each final text its seat sends to nobody, by email, from the
#: turn's end until everything else the turn set going has been tried.
_UNSENT: dict[str, int] = {}

#: Each email's closing text, and whether its turn left the email for someone else (``silence.closing_note``), from
#: the turn's last words until its end is recorded.
_CLOSING: dict[str, tuple[str, bool]] = {}

#: A turn at work is written down once in this many seconds, not at every call.
ACTED_EVERY = 60.0
#: When each running turn's email was last written down (monotonic); gone at the turn's end.
_ACTED: dict[str, float] = {}
#: The emails whose rows this module marked; each is cleared at the turn's end. A turn whose end is never seen
#: holds its row no longer than the broker's own limit (``workspace_broker/seat_note.py`` ``TURN_LIMIT``).
_OWED: set[str] = set()


def begun(session_id: Any) -> None:
    """``pre_tool_call``: the turn an email opened is running, before its first call is over (that call can be the
    reply). Never raises."""
    try:
        email = inbound.SESSION_INBOUND_ORIGIN.turn_prompt_id(inbound.turn_session(session_id))
        if email:
            _ACTED.setdefault(email, -ACTED_EVERY)
    except Exception:  # noqa: BLE001 - a hook never raises; the turn is then known from its first finished call
        logger.debug("hermes-smd-reply: a turn's start was not noted", exc_info=True)


def acted(session_id: Any) -> None:
    """``post_tool_call``: the turn that an email opened is still at work on it. Never raises."""
    try:
        sid = inbound.turn_session(session_id)
        email = inbound.SESSION_INBOUND_ORIGIN.turn_prompt_id(sid) if sid else ""
        now = time.monotonic()
        if email and now - _ACTED.get(email, -ACTED_EVERY) >= ACTED_EVERY:
            _ACTED[email] = now
            request_index.mark_turn_acted(email)
            whole_email.still_at_work(email)
    except Exception:  # noqa: BLE001 - a hook never raises; the half hour then counts from the listing
        logger.warning("hermes-smd-reply: a turn at work was not recorded", exc_info=True)


def owe_reply(action_type: str, metadata: dict, *, matter: str | None) -> None:
    """``smd_owed.owe_reply``; an answer owed is on a row the workspace may take now, so the row is marked while
    the email's turn runs (it is in :data:`_ACTED`): a reply a sweep sends later has no turn to clear a mark."""
    email = str(metadata.get("in_reply_to") or "")
    if smd_owed.owe_reply(action_type, metadata, matter=matter) and email in _ACTED:
        if smd_owed.seat_turn_open(email):
            _OWED.add(email)


def text_unsent(cfg: Any, origin: Any, text: str) -> None:
    """This seat sends a turn's final text to nobody. A stranger's was never to be sent."""
    if cfg.sender_on_roster(origin.sender_address):
        _UNSENT[origin.message_id] = len(text)


def closing(origin: Any, text: Any) -> str:
    """Keep the turn's last words, before anything is done with them. The id of the email it answers, or ""."""
    if email := str(getattr(origin, "message_id", "") or ""):
        _CLOSING[email] = silence.closing_note(text)
    return email


def owing(origin: Any, stamp: dict[str, str]) -> dict[str, str]:
    """The could-not stamp for a held act's question, which code sends at the end of a turn that left its email for someone
    else: that line is a sent reply, so the NO REPLY check would read the rest of the email as answered. The stamp
    owes it. On any other turn, the line's own ``stamp``."""
    left = _CLOSING.get(str(getattr(origin, "message_id", "") or ""), ("", False))[1]
    return {reply_could_not.METADATA_KEY: "looking_into"} if left else stamp


def note(message_id: str, session_id: str, said: bool) -> None:
    """The turn that ``message_id`` opened is over, its own deliveries included;
    ``said``: the turn sent them something, or tried to. "" (a wake, a cron) and
    an email that is not listed are nobody's wait.

    Text that was dropped with nothing sent beside it is logged, so it can be
    counted: ids and a length, never the words."""
    chars = _UNSENT.pop(message_id, 0)
    words, left = _CLOSING.pop(message_id, ("", False))
    _ACTED.pop(message_id, None)
    if message_id in _OWED:
        _OWED.discard(message_id)
        smd_owed.seat_note(message_id, words if left else "")
    if chars and not said and not answered_messages.answered(message_id):
        logger.warning(
            "hermes-smd-reply: turn text dropped: email=%s session=%s chars=%d",
            message_id,
            session_id,
            chars,
        )
    if message_id:
        request_index.mark_turn_ended(message_id, words)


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


__all__ = [
    "acted",
    "begun",
    "closing",
    "log_lost",
    "note",
    "owe_reply",
    "owing",
    "text_unsent",
]
