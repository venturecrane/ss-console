"""An email the Operator's turn left to someone else has one holder in ``smd_owed`` (2026-12-30).

:func:`hand_over_email` opens its handed request row, or adds the note to the one it has, whatever other items the email
has. An item says SMD was told about a part of the email; this row says who sends its reply. So the row's note names
each part SMD answers (:func:`smds_parts`), and no item keeps the row from opening."""

from __future__ import annotations

import sqlite3
from typing import Any, Callable

from records_contract import both_names

from . import seat_note, smd_owed
from .email_ref import email_ref, of_email
from .smd_owed import KIND_HANDED, RULE_KINDS

#: The owed row's line on the email's handed request row, and what the audit row carries of SMD's own: no words of the note.
HANDED_DETAIL = "the Operator's turn handed the email over; what is left is in the note on it"
#: What code tells whoever finishes the email of each part SMD has (:func:`smds_parts`): the item's kind, no more.
SMDS_PART = "SMD answers: "


def smds_parts(conn: sqlite3.Connection, request_ref: str, graph_id: str = "") -> list[str]:
    """One fixed line for each open item SMD itself has of the email, for whoever finishes the rest: a part SMD
    answers, which they leave alone. An item about a rule (:data:`RULE_KINDS`) is no part of the reply."""
    aside = RULE_KINDS | {KIND_HANDED}
    kinds = [
        both_names.heard(str(r["kind"]))
        for r in of_email(conn, request_ref, graph_id)
        if not r["reason"] and r["closed_at"] is None and r["kind"] not in aside
    ]
    return [f"{SMDS_PART}{kind}" for kind in dict.fromkeys(kinds)]


def with_parts(conn: sqlite3.Connection, envelope: Any, request_ref: str, graph_id: str) -> Any:
    """A new handed request row's envelope, with SMD's parts on the email's note when SMD has any."""
    parts = smds_parts(conn, request_ref, graph_id)
    if not parts:
        return envelope
    told = dict(envelope or {})
    seat_note.put(told, request_ref, "", parts)
    return told


def hand_over_email(
    db_path: str | None, append: Callable[[dict[str, Any]], Any] | None, request_ref: str, note: str, **fields: Any
) -> bool:
    """THE ONE HOLDER of an email the Operator's turn left to someone else, whatever other items the email has: its
    handed request row, opened now or already there, with ``note`` on it (a later one after the first). When there is
    no such row to put it on (the reason is off on this seat, or the email's row has ended), the email is SMD's own
    item with the note, paged once. True when one of them is on record with the note. Never raises."""
    graph_id = str(fields.get("request_graph_id") or "")
    ref, body = email_ref(request_ref, graph_id), str(note or "").strip()
    if not body:
        return False
    if seat_note.hold(db_path, ref, body, graph_id):
        return True
    fields["envelope"] = {**(fields.get("envelope") or {}), seat_note.KEY: [{"request_ref": ref, "text": body}]}
    opened = smd_owed.record(db_path, None, KIND_HANDED, ref, HANDED_DETAIL, page=False, **fields)
    if opened and seat_note.hold(db_path, ref, body, graph_id):
        return True
    said = " ".join(body.split())
    return smd_owed.record(db_path, append, KIND_HANDED, ref, said, smds=True, alert_detail=HANDED_DETAIL, **fields)


def left_waiting(
    db_path: str | None, append: Any, kind: str, ref: str, request: dict[str, Any], fields: dict[str, Any]
) -> bool:
    """An email the turn did not finish: handed with its note, or answered by a reply that left the person
    waiting. ``ref`` is its RFC id, or where there is none the transport's own (the reply row's ``in_reply_to``)."""
    if not smd_owed._TRANSPORT_ID.match(ref):
        raise ValueError("request_ref must be the answered email's id")
    if kind == KIND_HANDED:
        return hand_over_email(db_path, append, ref, str(request.get("text") or ""), **fields)
    return smd_owed.owe_not_fulfilled(db_path, append, ref, request.get("code"), **fields)
