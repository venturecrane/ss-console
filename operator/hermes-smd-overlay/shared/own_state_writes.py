"""The writes that change only the Operator's own working state, never the firm's systems or its work (2026-12-22).

A tool the registry classes as a write (``shared.action_classes``: ``INTERNAL_WRITE``, ``COMMITMENT``,
``DESTRUCTIVE``) either acts for the firm (a file moved or filed on a matter, a memo, a task, a calendar entry, a
document rendered, a lane job submitted, a mailbox thread archived) or only keeps the Operator's own place: its
to-do list, its scratch files, its memory of a person, a question to whoever runs the session, a count a check
recorded. The registry's classes do not tell the two apart; this set does, and it is the one home of that line.

Read by ``shared.whole_email``: a turn's count of outside-text reads starts again only after an act for the firm
(:func:`acts_for_the_firm`), so a turn that touches its to-do list between reads still reaches the bound. A write
tool not named here counts as an act for the firm: a new tool of the Operator's own needs its line here, and
``tests/test_whole_email.py`` holds every name here to a write-class tool of the registry.
"""

from __future__ import annotations

from shared.action_classes import ActionClass, classify_tool

#: Writes of the Operator's own working state on the seat: none reaches a firm system or a person.
OWN_STATE_WRITES = frozenset(
    {
        "clarify",  # a question to the session's own operator, through its callback
        "todo",  # the turn's own to-do list
        "write_file",  # a scratch file on the seat
        "patch",  # a scratch file on the seat
        "remember",  # space memory (ADR 0091)
        "record_peer_preference",  # how a person likes to be written to
        "record_store_write",  # the seat's own record store
        "tone_check",  # the count of misses a check found
        "training_record",  # counts from the turn's verified email
        "correction_capture",  # a correction to the Operator itself, proposed for SMD
        "reply_bind",  # what this turn's reply lane may answer
        "escalation_append",  # SMD's escalation ledger
        "escalation_reply_ack",  # SMD's escalation ledger
        "operator_help_note",  # the seat's own help state
    }
)

_WRITE_CLASSES = frozenset(
    {ActionClass.INTERNAL_WRITE, ActionClass.COMMITMENT, ActionClass.DESTRUCTIVE}
)


def write_class(tool_name: str) -> bool:
    """A tool the registry classes as a write; False for a banned or unclassifiable name."""
    try:
        return classify_tool(tool_name).action_class in _WRITE_CLASSES
    except Exception:  # noqa: BLE001 - a banned or unclassifiable name is not a write this module decides
        return False


def acts_for_the_firm(tool_name: str) -> bool:
    """A write that acts on the firm's systems or work: any write-class tool not in :data:`OWN_STATE_WRITES`."""
    return write_class(tool_name) and str(tool_name or "").strip().lower() not in OWN_STATE_WRITES


__all__ = ["OWN_STATE_WRITES", "acts_for_the_firm", "write_class"]
