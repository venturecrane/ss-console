"""A rehearsal's row closed as nothing asked: the seat's own facts (``workspace_broker/nothing_asked.py``) read on the
case's mail (rehearse_seat.py ``rh_handover_deliver``)."""

from __future__ import annotations

from typing import Any

NOTHING_ASKED = "nothing_asked"


def _refusal(seat: Any) -> str:
    """The row's reason, a message of ours before its email and whether the last asked anything, the email's files, a
    question mark in its words."""
    from workspace_broker import nothing_asked

    email = seat.mail["request"]
    at = str(email.get("received_at") or "")
    row = seat.row()
    if nothing_asked.a_request(str(row.get("reason") or ""), str(row.get("refusal_code") or ""), row.get("envelope")):
        return nothing_asked.A_REQUEST
    ours = [m for m in seat.visible() if not seat._firm(m) and str(m.get("received_at")) < at]
    if not ours:
        return nothing_asked.NO_EARLIER
    if email.get("attachments"):
        return nothing_asked.A_FILE
    if not (words := str(email.get("text") or "").strip()):
        return nothing_asked.NO_WORDS
    if nothing_asked.questions(words, str(email.get("subject") or ""), [str(m.get("subject") or "") for m in ours]):
        return nothing_asked.A_QUESTION
    last = max(ours, key=lambda m: str(m.get("received_at")))
    return nothing_asked.OUR_QUESTION if nothing_asked.asks(str(last.get("text") or "")) else ""


def close(seat: Any, files: list[Any], message: Any) -> dict[str, Any]:
    """``seat`` (a rehearsal's) with its row closed and nothing sent, or the seat's refusal."""
    if why := "unworded" if files or message is not None else _refusal(seat):
        return {"ok": False, "error": why}
    seat._close(f"handover_{NOTHING_ASKED}", NOTHING_ASKED)
    return {"ok": True, "delivered": True, "already": False, "reply": "none"}


__all__ = ["NOTHING_ASKED", "close"]
