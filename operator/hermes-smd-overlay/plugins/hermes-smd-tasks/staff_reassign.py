"""Agent-facing tools for moving a colleague's cases to another colleague
(2026-12-28; ss-console litigation_moves.py).

The model reads the email and passes what it asks for as values, each with the
person's exact words. Code decides everything else: who asked, the email's id
and its text are filled HERE from the turn's verified inbound origin; the
broker checks every quote is in that text, that the sender may ask, and that
the seat has the work switched on; and the first task moves nothing. It makes
the list of what would move, which the broker emails with one question. The
yes to that question is the only thing that calls ``staff_reassign_move``, and
the list it moves is the one the broker holds, never one passed here.
"""

from __future__ import annotations

import json
from typing import Any

from shared.tasks_client import TasksBrokerClient, TasksBrokerError

from .demand import STRING, _origin, _refuse, _schema

_WORDS = {
    "type": "string",
    "description": (
        "The person's exact words for this, copied from their email. Only with the value they are for."
    ),
}


def _mail(session_id: str) -> dict[str, str] | None:
    """Who wrote, the email's id and its own words, from the email that opened this turn; else None."""
    origin = _origin(session_id)
    if origin is None:
        return None
    mail = {
        "requester": origin.sender_address,
        "message_ref": origin.internet_message_id,
        "request_text": origin.reply_text,
    }
    return mail if all((v or "").strip() for v in mail.values()) else None


def _send(action: str, session_id: str, said: str, **values: Any) -> str:
    mail = _mail(session_id)
    if mail is None:
        return _refuse(
            "cases are moved only from the turn of the email that asked, and this turn has no such "
            "email with a sender, an id and words of its own; nothing was queued"
        )
    try:
        resp = TasksBrokerClient().staff_reassign(action, {**mail, **values})
    except TasksBrokerError as exc:
        return _refuse(f"it was not confirmed that the request was queued: {exc}")
    if resp.get("accepted") is not True:
        return _refuse(str(resp.get("reason") or "the request was refused; nothing was queued"))
    if resp.get("state") == "delivered":  # a yes said again
        said = (
            "That move is already done, and its result went to this thread. Nothing new was queued."
        )
    return json.dumps(
        {
            "accepted": True,
            "task_id": resp.get("task_id"),
            "state": resp.get("state"),
            "message": said,
        },
        ensure_ascii=False,
    )


def staff_reassign(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    return _send(
        "staff_reassign_submit",
        session_id,
        "Nothing has moved. The list of what would move is being made; it goes to this thread by "
        "itself with one question, and nothing moves until an administrator says yes to it. Do not "
        "write the list yourself.",
        asked={k: v for k, v in args.items() if v not in (None, "", [])},
    )


def staff_reassign_move(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    return _send(
        "staff_reassign_go",
        session_id,
        "The move is queued, for the cases on the approved list alone. Its result goes to this thread by itself.",
        list=str(args.get("list") or ""),
    )


def _named(key: str, what: str, items: int = 0) -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {key: STRING, "words": _WORDS},
            "required": [key, "words"],
            "additionalProperties": False,
        },
        "description": what,
    }
    return {**out, "maxItems": items} if items else out


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "staff_reassign": (
        "Ask for a colleague's cases to be moved to another colleague (the person assisting, with "
        "their open tasks and calendar events), when a Named Administrator's email asks for it. It "
        "moves nothing: it makes the list of what would move and sends it to the thread with one "
        "question. Read the whole email and pass everything it asks for, each value with the "
        "person's exact words. Every case they want left alone goes in leave, however they put it. "
        "If they limit the move in a way no field here says, pass those words in other_limit_words; "
        'never leave a limit out. When the email answers a list already sent and changes it ("yes, '
        'but leave 2291 with her"), pass list and the whole request as it now stands: everything the '
        "earlier emails asked for that still holds, with this change in it, each value with its words "
        "from whichever of those emails says it. A new list takes the old one's place. It answers "
        "with a task id, or a reason to relay as it comes back.",
        _schema(
            {
                "from": _named("name", "Whose cases move, as the email names them.", 6),
                "to": _named("name", "The one colleague they go to, as the email names them.", 1),
                "attorneys": _named(
                    "name", "Only cases where one of these is the responsible attorney.", 6
                ),
                "leave": _named(
                    "case",
                    "Each case to leave where it is. case is only the case's number or its client's name "
                    '("Lopez", not "the Lopez matter").',
                ),
                "keep_to": _named(
                    "case",
                    "The only cases to move, when the email names them. case is only the case's number or "
                    "its client's name.",
                ),
                "litigation_only": {
                    "type": "boolean",
                    "description": "True when only litigation cases move.",
                },
                "litigation_only_words": _WORDS,
                "statuses": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["Open", "Pending", "Closed"]},
                    "description": "Only when the email says which; open and pending otherwise.",
                },
                "statuses_words": _WORDS,
                "all_events": {
                    "type": "boolean",
                    "description": (
                        "True when every upcoming calendar event of theirs moves, not only those on "
                        "the cases that move. Events on the cases that move always move; words that ask "
                        "for anything else about the calendar go in other_limit_words."
                    ),
                },
                "all_events_words": _WORDS,
                "when": {
                    "type": "string",
                    "enum": ["now", "later"],
                    "description": "later when the email asks for the move at any time but now, with when_words.",
                },
                "when_words": _WORDS,
                "other_limit_words": {
                    "type": "string",
                    "description": "The person's exact words for any other limit or condition on the move.",
                },
                "list": {
                    "type": "string",
                    "description": "The eight characters in the [act ...] tag of the list this email answers.",
                },
            },
            ["when"],
        ),
        staff_reassign,
    ),
    "staff_reassign_move": (
        "Move the cases on a list an administrator has just said yes to. Call it only when this turn "
        "tells you that act is confirmed; the list moved is the one they were shown.",
        _schema({"list": STRING}, ["list"]),
        staff_reassign_move,
    ),
}

__all__ = ["TOOLS", "staff_reassign", "staff_reassign_move"]
