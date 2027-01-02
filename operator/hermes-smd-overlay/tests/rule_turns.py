"""An email turn the way the seat runs one (2026-11-20).

A turn answers the email its own prompt bound
(``SESSION_INBOUND_ORIGIN.bound_this_turn``). This helper binds one through the
real object, so a test drives the path the seat drives. Names and ids are invented.
"""

from __future__ import annotations

from core.gatekeeper.inbound import SESSION_INBOUND_ORIGIN, InboundOrigin


def bound_turn(session: str, sender: str, message_id: str, inbox: str = "op@x") -> None:
    """The email ``message_id`` from ``sender`` opened THIS turn of ``session``
    (a fresh session each call: the session's earlier turns are forgotten)."""
    SESSION_INBOUND_ORIGIN._origins.pop(session, None)
    SESSION_INBOUND_ORIGIN._prompt_ids_seen.pop(session, None)
    SESSION_INBOUND_ORIGIN.record(
        session, InboundOrigin(sender_address=sender, message_id=message_id, inbox_id=inbox)
    )
    SESSION_INBOUND_ORIGIN.note_turn_prompt(session, message_id)
