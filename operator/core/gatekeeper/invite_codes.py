"""The tool an administrator uses to ask for an invite code, on a guide or demo seat.

The Broker makes the code and emails it to the administrator in the thread they asked in. This process never holds it,
so it is in no result, log or Record.

Code decides who may ask and what kind they get, here and again in the Broker. The turn must have been opened by a
verified email from an exact administrator, and must have read nothing from outside. A champion's code needs the
administrator's own words naming that person; the model has no say in it.

Anyone else is told only where access comes from. They never learn that this seat makes codes, or that they were
refused one (``tests/guide-code-capability-not-disclosed.test.ts``)."""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import sender_enrollment as se
from core.gatekeeper.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT

from shared.customer_config import CustomerConfig

logger = logging.getLogger(__name__)

TOOL_ISSUE = "invite_code_issue"

DECLINE = "Access to the guide comes from SMD Services, at team@smd.services."
DEMO_DECLINE = "Access to this Operator comes from SMD Services, at team@smd.services."
_REPLY_WITH = "REPLY WITH THIS ONE SENTENCE, word for word, and add nothing else: "

TOOLS: dict[str, tuple[str, dict[str, Any]]] = {
    TOOL_ISSUE: (
        "Issue an invite code for one named person (for example 'I need a code for Jane "
        "Smith'). Call it for whoever asks for a code; it decides who may have one, not "
        "you. A code is emailed to the asker in this thread by the platform; you never "
        "see it and must never write one. Pass the person's name exactly as given. The "
        "result either says the code was sent, or gives one sentence to reply with word "
        "for word (send exactly that and nothing else), or gives a refusal: pass a "
        "refusal on in your own words, unchanged in meaning.",
        {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "The person's name, as the administrator gave it.",
                    "minLength": 1,
                    "maxLength": se.NAME_MAX,
                },
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 90,
                    "description": "How many days the code works. Default 14.",
                },
                "max_uses": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "description": "How many people may connect with it. Default 1.",
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    ),
}

_REFUSED = "{tool} refused: {why} No code was issued."
_DONE = (
    "DONE: {kind} code {code_id} for {name} was emailed to you in this thread. "
    "Tell the administrator it is in their inbox, in one line, and add nothing else."
)


def _refused(why: str) -> str:
    return _REFUSED.format(tool=TOOL_ISSUE, why=why)


def _bounded(value: Any, default: int, high: int) -> int | None:
    if value is None:
        return default
    return value if type(value) is int and 1 <= value <= high else None


def seat_config() -> CustomerConfig | None:
    """This seat's settings, or None when they cannot be read."""
    try:
        return CustomerConfig.from_volume()
    except Exception:  # noqa: BLE001 - unreadable settings switch nothing on
        return None


def issue_handler(args: dict[str, Any], **hook: Any) -> str:
    """One sentence for the model: what was sent, what to say, or why not. Never raises."""
    session_id = str(hook.get("session_id") or "")
    config = seat_config()
    demo = config is not None and se.is_demo(config.raw)
    not_admin = _REPLY_WITH + (DEMO_DECLINE if demo else DECLINE)
    origin = SESSION_INBOUND_ORIGIN.get(session_id)
    if config is None or not se.enabled_in(config.raw) or origin is None or not origin.message_id:
        return not_admin
    if not config.sender_is_admin(origin.sender_address):
        return not_admin
    if SESSION_TAINT.is_tainted(session_id):
        return _refused("this conversation read outside content; ask for the code in a new email of your own.")
    args = args if isinstance(args, dict) else {}
    name = args.get("name")
    if not isinstance(name, str) or not se.valid_name(name):
        return _refused(se.NAME_REFUSAL)
    days, uses = _bounded(args.get("days"), 14, 90), _bounded(args.get("max_uses"), 1, 100)
    if days is None or uses is None:
        return _refused("days runs from 1 to 90 and max uses from 1 to 100.")
    kind = se.KIND_REPRESENTATIVE if demo else se.kind_for(origin.reply_text, name)
    try:
        result = se.issue(
            message_id=origin.message_id,
            admin=origin.sender_address,
            name=name,
            days=days,
            max_uses=uses,
            kind=kind,
        )
    except Exception as exc:  # noqa: BLE001 - the administrator is told, and asks again
        logger.warning("invite codes: the Broker could not issue one (%s)", type(exc).__name__)
        result = None
    issued = result if isinstance(result, dict) else {}
    code_id = str(issued.get("code_id") or "")
    if not code_id or issued.get("sent") is not True:
        return _refused("the code could not be issued and sent.")
    logger.info("invite codes: code %s issued to an administrator", code_id)
    return _DONE.format(kind=kind, code_id=code_id, name=name)
