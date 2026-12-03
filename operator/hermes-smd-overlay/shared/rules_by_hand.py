"""Rules recorded by hand, behind ``logic_in_code.rules_by_hand``
(``shared/logic_in_code.py``; 2026-11-20).

When the switch is ``enforce``, a firm person who states a drafting rule, or
replies about one, is told :data:`SAY` once and nothing else about rules: no
id, no read-back, no "reply yes", no list, no lapse or outcome letter, and no
promise of a later confirmation (Captain, 2026-12-02: "we need to not be so
robotic"; if a rule is not applied the documents show it, and if the firm
wonders, they ask). SMD's own task to record the rule is kept durably
(``shared.smd_owed``, kind ``rule_stated``, which nobody at the firm waits on)
and SMD records it by hand, sending the firm nothing more. If the broker cannot
keep that task, nothing is said about the rule.

Only an exact ``enforce`` turns it on. Absent, ``observe``, or a config that
cannot be read is the behavior before this existed.

Never raises.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from shared import inbound, logic_in_code, provenance, rule_confirm, smd_owed

logger = logging.getLogger(__name__)

#: The one acknowledgment, the reply's required block (``shared.turn_says``). It
#: promises no later message and asks nothing back.
SAY = "Got it, we'll do it that way from now on."

#: What the model is told when the broker did not record the rule.
NONE_INSTRUCTION = (
    "Say nothing about this rule in your reply: no id, no read-back, no request to confirm, "
    "no promise. Answer anything else the email asked."
)

#: The turn's instruction when the email answered a rule read-back or carried a
#: rule tag, and the broker recorded it.
REPLY_NOTE = (
    "This email is about a drafting rule. Nothing was confirmed or changed. Your reply must "
    f'contain this sentence exactly, as its own paragraph: "{SAY}" Say nothing else about '
    "rules: no id, no tag, no read-back, no list, no request to confirm. Answer anything else "
    "the email asked."
)

#: The turn's instruction when that record could not be written.
REPLY_NONE_NOTE = (
    "This email is about a drafting rule. Nothing was confirmed or changed. " + NONE_INSTRUCTION
)

#: The standing note on every attributed turn while the switch is on, in place
#: of the read-back instructions.
NUDGE = (
    "When someone tells you how work should read from now on, call establish_propose with the "
    "rule in their words. It returns the one sentence your reply carries about it. Say nothing "
    "else about the rule: no id, no tag, no read-back, no request to confirm, no list of rules."
)

#: What establish_pending and a rule's establish_submit return while it is on.
NOTHING_NOTE = (
    "Nothing to list or commit: rules are recorded by hand on this seat. Say nothing about "
    "rules beyond the one sentence establish_propose returns."
)


def on() -> bool:
    """True only when the seat authors ``rules_by_hand: enforce``."""
    try:
        sw = logic_in_code.load_switch(logic_in_code.RULES_BY_HAND)
    except Exception:  # noqa: BLE001 - unreadable is off, today's behavior
        return False
    return sw.error is None and sw.mode == logic_in_code.ENFORCE


def _origin(session_id: Any) -> Any | None:
    try:
        resolved = provenance.resolve_session(session_id if isinstance(session_id, str) else None)
        return inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(resolved) if resolved else None
    except Exception:  # noqa: BLE001 - no origin records nothing
        return None


def record(session_id: Any, what: str, send: Any = None) -> bool:
    """Record the owed item against this turn's email. True only when written."""
    origin = _origin(session_id)
    if origin is None:
        return False
    ref = getattr(origin, "internet_message_id", "") or getattr(origin, "message_id", "")
    sender = str(getattr(origin, "sender_address", "") or "")
    # "send them nothing" is how work-health tells a row opened since 2026-12-02
    # from an older one whose person was promised a confirmation
    # (bin/lib/work_health_owed.py NO_SEND).
    detail = f"{what}; record it by hand, send them nothing; from {sender or '(sender unknown)'}"
    return smd_owed.record(smd_owed.KIND_RULE, ref, detail, send=send)


def propose_answer(session_id: Any, send: Any = None) -> dict[str, str]:
    """``establish_propose``'s whole result while the switch is on."""
    if record(session_id, "rule stated", send=send):
        return {"say": SAY}
    return {"say": "none", "instruction": NONE_INSTRUCTION}


def reply_note(session_id: Any, send: Any = None) -> str:
    """The pre-turn instruction for an email about a rule."""
    return REPLY_NOTE if record(session_id, "reply about a rule", send=send) else REPLY_NONE_NOTE


def reply_for(
    session_id: Any, message: Any, open_rows: Callable[[], list[dict[str, Any]]]
) -> str | None:
    """The pre-turn note when the switch is on and the email is about a rule: it
    carries a rule tag, or it is a bare "yes" (no act tag) while a rule of this
    person's is open (``open_rows``, the broker's open rows). It confirms
    nothing. None otherwise, and always None with the switch off."""
    if not on() or not isinstance(message, str):
        return None
    if not rule_confirm.find_tags(message, ("rule",)):
        if (
            rule_confirm.find_tags(message, ("act",))
            or not rule_confirm.read_own_text(message).affirmative
        ):
            return None
        if not any(str(r.get("kind") or "rule") == "rule" for r in open_rows()):
            return None
    return reply_note(session_id)


__all__ = [
    "NUDGE",
    "NOTHING_NOTE",
    "SAY",
    "on",
    "propose_answer",
    "record",
    "reply_for",
    "reply_note",
]
