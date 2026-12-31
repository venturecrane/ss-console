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

A TURN THAT LEAVES ITS EMAIL TO SOMEONE ELSE calls one tool, :data:`TOOL_NAME`, with a note (2026-12-30,
``shared.silence.HAND_OVER``). The call is the hand-over: SMD's owed row is written then, whatever the turn already
sent or queued, and the note goes on it when the turn ends. From the call on, the turn's closing text is never the
reply, on any seat. A mark in that text was tried first, and a mark one character off emailed the note to the person.
Any other turn's closing text is kept with its end, for whoever the check hands the email to.

A turn that says "Let me look into that" hands its email to the workspace and may go on
filing (2026-12-29). So the email's row is marked while the turn runs (:func:`owe_reply`),
as ``shared.whole_email`` marks the ones it holds: the workspace's reply waits for the end.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, NamedTuple

from shared import (
    answered_messages,
    inbound,
    matter_gate,
    reply_could_not,
    request_index,
    silence,
    smd_owed,
    whole_email,
)
from shared.tool_registration import register_wrapped_tool

logger = logging.getLogger(__name__)


#: The length of each final text its seat sends to nobody, by email, from the
#: turn's end until everything else the turn set going has been tried.
_UNSENT: dict[str, int] = {}

#: Each email's closing text, from the turn's last words until its end is recorded.
_CLOSING: dict[str, str] = {}


class _Left(NamedTuple):
    """An email its turn left to someone else: the turn's note, and what its owed row is written from."""

    note: str
    origin: Any
    session_id: str


#: The emails handed over by the turn now running on them (:func:`hand_over`), until its end is recorded.
_LEFT: dict[str, _Left] = {}

#: A turn at work is written down once in this many seconds, not at every call.
ACTED_EVERY = 60.0
#: When each running turn's email was last written down (monotonic); gone at the turn's end.
_ACTED: dict[str, float] = {}
#: The emails a running turn has an owed row for, and the id that row is under; its mark is cleared at the turn's
#: end. A turn whose end is never seen holds its row no longer than the broker's own limit
#: (``workspace_broker/seat_note.py`` ``TURN_LIMIT``).
_OWED: dict[str, str] = {}

TOOL_NAME = "hand_over_email"
TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "note": {
            "type": "string",
            "description": (
                "What you did, what you found and what is left, for whoever finishes the email. The sender never "
                "sees it."
            ),
        }
    },
    "required": ["note"],
    "additionalProperties": False,
}
TOOL_DESCRIPTION = (
    "Leave the email that opened this turn for someone else to finish, when any part of it is not yours to finish. "
    "Send the sender no reply; do every other act it asks for first, then call this once, last. Whoever finishes the "
    "email reads your note and sends its one reply. Nothing you write after this call is sent to anyone."
)
#: What the call answers: the turn has nothing left to say.
HANDED = "The email is handed over. Send its sender nothing, and end the turn."


def register(ctx: Any) -> None:
    register_wrapped_tool(
        ctx,
        name=TOOL_NAME,
        toolset="reply",
        schema=TOOL_SCHEMA,
        handler=hand_over,
        description=TOOL_DESCRIPTION,
        emoji="",
    )


def hand_over(args: Any, session_id: str = "", **_: Any) -> str:
    """:data:`TOOL_NAME`: this turn's email is someone else's to finish. Its owed row is written now, before anything
    else the turn's end sends, and tried again at that end if the broker did not take it. Never raises."""
    sid = inbound.turn_session(session_id)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid) if sid else None
    email = str(getattr(origin, "message_id", "") or "")
    note_text = str((args if isinstance(args, dict) else {}).get("note") or "").strip()
    if not email:
        return json.dumps({"handed_over": False, "reason": "no email opened this turn"})
    if not note_text:
        return json.dumps({"handed_over": False, "reason": "say in note what is left"})
    before = _LEFT.get(email)
    words = f"{before.note}\n\n{note_text}" if before else note_text
    _LEFT[email] = _Left(words, origin, sid)
    _owe_left(email)
    return json.dumps({"handed_over": True, "instruction": HANDED})


def left(email: Any) -> bool:
    """Whether the turn now running on ``email`` handed it over: nothing more of that turn is a reply to it."""
    return str(email or "") in _LEFT


def _owe_left(email: str) -> None:
    """The owed row of an email its turn left, once: under the email's RFC id, which a lane's own hand-over and the
    NO REPLY check use too, so one email has one row. It is the row a "let me look into that" reply writes."""
    found = _LEFT[email]
    ref = str(getattr(found.origin, "internet_message_id", "") or "") or email
    owed = {
        reply_could_not.METADATA_KEY: "looking_into",
        "in_reply_to": ref,
        "recipient": getattr(found.origin, "sender_address", ""),
    }
    if email not in _OWED and smd_owed.owe_reply(
        "REPLY_SENT", owed, matter=matter_gate.matter_ref_for(found.session_id)
    ):
        _OWED[email] = ref
        smd_owed.seat_turn_open(ref)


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
    the email's turn runs (it is in :data:`_ACTED`): a reply a sweep sends later has no turn to clear a mark.
    An email the turn handed over has its row already, under its RFC id, and gets no second one."""
    email = str(metadata.get("in_reply_to") or "")
    if email in _LEFT and email in _OWED:
        return
    if smd_owed.owe_reply(action_type, metadata, matter=matter) and email in _ACTED:
        _OWED[email] = email
        smd_owed.seat_turn_open(email)


def text_unsent(cfg: Any, origin: Any, text: str) -> None:
    """This seat sends a turn's final text to nobody. A stranger's was never to be sent."""
    if cfg.sender_on_roster(origin.sender_address):
        _UNSENT[origin.message_id] = len(text)


def closing(origin: Any, text: Any) -> str:
    """Keep the turn's last words, before anything is done with them. The id of the email it answers, or ""."""
    if email := str(getattr(origin, "message_id", "") or ""):
        _CLOSING[email] = silence.without_mark(text)
    return email


def owing(origin: Any, stamp: dict[str, str]) -> dict[str, str]:
    """The could-not stamp for a held act's question, which code sends at the end of a turn that handed its email
    over: that line is a sent reply, and the workspace's own reply is refused once the email reads as answered. The
    stamp says it is not the answer. On any other turn, the line's own ``stamp``."""
    handed = left(getattr(origin, "message_id", ""))
    return {reply_could_not.METADATA_KEY: "looking_into"} if handed else stamp


def note(message_id: str, session_id: str, said: bool) -> None:
    """The turn that ``message_id`` opened is over, its own deliveries included;
    ``said``: the turn sent them something, or tried to. "" (a wake, a cron) and
    an email that is not listed are nobody's wait.

    Text that was dropped with nothing sent beside it is logged, so it can be
    counted: ids and a length, never the words."""
    chars = _UNSENT.pop(message_id, 0)
    words = _CLOSING.pop(message_id, "")
    _ACTED.pop(message_id, None)
    if message_id in _LEFT:
        _owe_left(message_id)  # only when the broker did not take it at the call
        words = _LEFT.pop(message_id).note
        if message_id not in _OWED:
            logger.error("hermes-smd-reply: the handed-over email %s has no owed row", message_id)
        handed = words
    else:
        handed = ""
    if ref := _OWED.pop(message_id, ""):
        smd_owed.seat_note(ref, handed)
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
