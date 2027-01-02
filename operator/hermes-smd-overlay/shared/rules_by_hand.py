"""What a reply says about a standing rule, and the record SMD keeps of one.

A RULE ANY OF THE CLIENT'S STAFF WRITES APPLIES AT ONCE, and they take it back the
same way, in their own words (Captain, 2026-12-08 for administrators, 2026-12-27
for everyone). Nobody confirms it and nobody else releases it. ``establish_propose``
records the rule in the same turn, and ``establish_undo`` takes one back; each
returns the one sentence for the reply only once it is true
(``shared.stated_rules``). The reply says nothing else about rules: no id, no
read-back, no list, no lapse or outcome letter, and no promise of a later
confirmation (Captain, 2026-12-02: "we need to not be so robotic").

A rule the seat does not record itself goes to SMD (``shared.smd_owed``, kind
``rule_stated``, which nobody at the firm waits on), and one whose write failed
pages (``rule_stated_unrecorded``); the person is then told nothing about later work.

THE NAME. ``logic_in_code.rules_by_hand`` switched this on seat by seat while a rule
was still read back and confirmed. That route is gone, and so is the setting.

Never raises.
"""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import inbound

from shared import provenance, request_index, smd_owed, turn_says

logger = logging.getLogger(__name__)

#: What the model is told when the broker did not record the rule.
NONE_INSTRUCTION = (
    "Say nothing about this rule in your reply: no id, no read-back, no request to confirm, "
    "no promise. Answer anything else the email asked."
)

#: The standing note on every attributed turn.
NUDGE = (
    "When anyone who writes to you says, in any words, how they want documents made or "
    "saved, or your emails to everyone here written, from now on, that is a standing rule: call "
    "establish_propose once per rule. It returns the one sentence your reply carries about it. Never ask them which documents, "
    "or tell anyone how to word a rule or a change to one. Say nothing else about the rule: no "
    "id, no tag, no read-back, no request to confirm, no list of rules, and never a promise about "
    'later work ("from now on", "going forward") unless that sentence is it. Never say a rule was '
    "changed, removed or undone unless a tool returned the sentence that says so."
)

#: The tools whose sentence quotes words the broker found in the person's own email, and those sentences alone.
QUOTING_TOOLS = frozenset({"establish_propose", "establish_undo"})
_QUOTING_SAYS = turn_says.TurnSays()


def note_quoting(tool: Any, session_id: str, message_id: str, say: str) -> None:
    """Keep a stated rule's sentence for :func:`without_quoted`."""
    if tool in QUOTING_TOOLS:
        _QUOTING_SAYS.note(session_id, message_id, say.strip())


def without_quoted(text: str, session_id: str, message_id: str) -> str:
    """``text`` for the content floor: this email's stated-rule sentences taken out. Every other required block is
    read, since one may carry the model's words."""
    return turn_says.without_says(text, _QUOTING_SAYS.get(session_id, message_id))


def _origin(session_id: Any) -> Any | None:
    try:
        resolved = provenance.resolve_session(session_id if isinstance(session_id, str) else None)
        return inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(resolved) if resolved else None
    except Exception:  # noqa: BLE001 - no origin records nothing
        return None


#: The marks on an email's row that ``shared.own_reply`` reads after the reply: SMD has an item for it, and the name of
#: the item opened when one of its rules went back to the agent.
SMD_HAS, SENT_BACK = "smd_has_rule", "rule_sent_back"


def note(message_id: str, mark: str, value: Any = None) -> Any:
    """Keep ``value`` under ``mark`` on the email's row, or read it; None when neither could be done."""
    try:
        return request_index.reading(message_id, mark, value) if message_id else None
    except Exception:  # noqa: BLE001 - then SMD may be told twice, never not at all
        logger.warning("rules_by_hand: an email's mark was not kept", exc_info=True)
        return None


def record(
    session_id: Any,
    what: str,
    send: Any = None,
    kind: str = smd_owed.KIND_RULE,
    do: str = "record it by hand",
    chat_sender: str = "",
) -> bool:
    """Record the owed item against this turn's email, ``do`` being what SMD does about it. True only when
    written. ``chat_sender``: who the turn is with, for one with no email; the item then names the chat."""
    origin = _origin(session_id)
    if origin is None:
        chat = provenance.resolve_session(session_id if isinstance(session_id, str) else None)
        named = f"{smd_owed.CHAT_REF}{chat}" if chat and chat_sender else ""
        return bool(named) and owe(named, chat_sender, what, kind, do, send)
    message_id = str(getattr(origin, "message_id", "") or "")
    ref = getattr(origin, "internet_message_id", "") or message_id
    written = owe(ref, str(getattr(origin, "sender_address", "") or ""), what, kind, do, send)
    if written:
        note(message_id, SMD_HAS, True)
    return written


def owe(ref: Any, sender: str, what: str, kind: str, do: str, send: Any = None) -> bool:
    """:func:`record` for an email named by its own id, whose turn may be over."""
    # "send them nothing" is how work-health tells a row opened since 2026-12-02
    # from an older one whose person was promised a confirmation
    # (bin/lib/work_health_owed.py NO_SEND).
    detail = f"{what}; {do}, send them nothing; from {sender or '(sender unknown)'}"
    return smd_owed.record(kind, ref, detail, send=send)


def propose_tool(*args: Any) -> str:
    """``establish_propose`` (``shared.stated_rules.propose_tool``)."""
    from shared import stated_rules  # it reads this module's sentence and owed record

    return stated_rules.propose_tool(*args)


__all__ = [
    "NUDGE",
    "QUOTING_TOOLS",
    "note",
    "note_quoting",
    "owe",
    "propose_tool",
    "record",
    "without_quoted",
]
