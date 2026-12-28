"""Rules recorded by hand, behind ``logic_in_code.rules_by_hand``
(``shared/logic_in_code.py``; 2026-11-20).

When the switch is ``enforce``, a firm person who states a drafting rule is told
once, in a sentence code wrote, how it was taken and nothing else about rules: no
id, no read-back, no "reply yes", no list, no lapse or outcome letter, and no
promise of a later confirmation (Captain, 2026-12-02: "we need to not be so
robotic"; if a rule is not applied the documents show it, and if the firm
wonders, they ask). SMD's own task to record the rule is kept durably
(``shared.smd_owed``, kind ``rule_stated``, which nobody at the firm waits on)
and SMD records it by hand, sending the firm nothing more. If the broker cannot
keep that task, nothing is said about the rule.

A RULE ANY OF THE CLIENT'S STAFF WRITES APPLIES AT ONCE, and they take it back the
same way, in their own words (Captain, 2026-12-08 for administrators, 2026-12-27
for everyone). ``establish_propose`` records the rule in the same turn, and
``establish_undo`` takes one back; each returns the one sentence for the reply only
once it is true (``shared.stated_rules``). A rule the seat does not record itself
goes to SMD, and one whose write failed pages (``rule_stated_unrecorded``); the
person is then told nothing about later work.

Only an exact ``enforce`` turns it on. Absent, ``observe``, or a config that
cannot be read is the behavior before this existed.

Never raises.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from shared import inbound, logic_in_code, provenance, rule_confirm, smd_owed, turn_says

logger = logging.getLogger(__name__)

#: The acknowledgment of a reply about a rule the Operator read back before this
#: switch was on (:func:`reply_for`), the reply's required block (``shared.turn_says``).
#: A rule stated now gets its own sentence (``shared.stated_rules``). It promises no later message and asks nothing back.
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
    "When anyone who writes to you says, in any words, how they want documents written from now on "
    "rather than only this once, that is a standing rule: call establish_propose once per rule. It "
    "returns the one sentence your reply carries about it. Never ask them which documents, and "
    "never tell anyone how to word a rule or a change to one. Say nothing else about the rule: no "
    "id, no tag, no read-back, no request to confirm, no list of rules, and never a promise about "
    'later work ("from now on", "going forward") unless that sentence is it. Never say a rule was '
    "changed, removed or undone unless a tool returned the sentence that says so."
)

#: What establish_pending and a rule's establish_submit return while it is on.
NOTHING_NOTE = (
    "Nothing to list or commit: rules are recorded by hand on this seat. Say nothing about "
    "rules beyond the one sentence establish_propose returns."
)


#: The tools whose sentence quotes words the broker found in the person's own email, and those sentences alone.
QUOTING_TOOLS = frozenset({"establish_propose", "establish_undo"})
_QUOTING_SAYS = turn_says.TurnSays()


def note_quoting(tool: Any, session_id: str, message_id: str, say: str) -> None:
    """Keep a stated rule's sentence for :func:`without_quoted`. Nothing with the switch off."""
    if tool in QUOTING_TOOLS and on():
        _QUOTING_SAYS.note(session_id, message_id, say.strip())


def without_quoted(text: str, session_id: str, message_id: str) -> str:
    """``text`` for the content floor: this email's stated-rule sentences taken out. Every other required block is
    read, since one may carry the model's words."""
    return turn_says.without_says(text, _QUOTING_SAYS.get(session_id, message_id))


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


def record(
    session_id: Any,
    what: str,
    send: Any = None,
    kind: str = smd_owed.KIND_RULE,
    do: str = "record it by hand",
) -> bool:
    """Record the owed item against this turn's email, ``do`` being what SMD does about it. True only when
    written."""
    origin = _origin(session_id)
    if origin is None:
        return False
    ref = getattr(origin, "internet_message_id", "") or getattr(origin, "message_id", "")
    sender = str(getattr(origin, "sender_address", "") or "")
    # "send them nothing" is how work-health tells a row opened since 2026-12-02
    # from an older one whose person was promised a confirmation
    # (bin/lib/work_health_owed.py NO_SEND).
    detail = f"{what}; {do}, send them nothing; from {sender or '(sender unknown)'}"
    return smd_owed.record(kind, ref, detail, send=send)


def propose_tool(*args: Any) -> str:
    """``establish_propose`` while the switch is on (``shared.stated_rules.propose_tool``)."""
    from shared import stated_rules  # it reads this module's sentence and owed record

    return stated_rules.propose_tool(*args)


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
    "QUOTING_TOOLS",
    "SAY",
    "note_quoting",
    "on",
    "propose_tool",
    "record",
    "reply_for",
    "reply_note",
    "without_quoted",
]
