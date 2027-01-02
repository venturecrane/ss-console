"""What the Record says of an email that arrived: where it came from, who sent it and which message it was.

Never its words, only their digest, and never an address: the sender is written as the hash of their address, because
a copy of the Record leaves the seat and the firm, which holds its people's addresses, can work the hash out again."""

from __future__ import annotations

from typing import Any

from core.gatekeeper import inbound
from core.gatekeeper.seat import Seat
from core.recorder.contract import sender_key


def header_marks(email: Any) -> dict[str, bool]:
    """Marks an email whose headers Microsoft did not return, on whichever entry it gets."""
    return {"headers_unread": True} if email is not None and email.headers_unread else {}


def write(seat: Seat, envelope: inbound.InboundEnvelope, email: Any, *, session_id: str = "") -> None:
    """One ``INBOUND_RECEIVED`` entry. ``email`` is None for a delivery that is no email."""
    metadata: dict[str, Any] = {
        "per_inbound_received": True,
        "customer": seat.slug or "",
        **envelope.audit_metadata(),
        **header_marks(email),
    }
    if email is not None:
        key = sender_key(email.from_addr)
        if key:
            metadata["sender_key"] = key
        if email.message_id:
            metadata["vendor_message_id"] = email.message_id
    seat.record("INBOUND_RECEIVED", metadata, session_id=session_id or None)
