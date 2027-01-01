"""The one id an email has in ``smd_owed``, and the one reader of the rows an email has there (2026-12-30).

An email has two ids: its RFC 5322 id, which every copy of it keeps, and the transport's own (Graph's). A row is keyed
on :func:`email_ref` of them, applied at the insert (``smd_owed.record``), with the transport's beside it in
``request_graph_id`` where the caller had it. A reader asks by whichever it holds (:func:`of_email`, :func:`is_email`):
two spellings of one email read by an exact compare is how a handed request was lost beside an item that was there."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from typing import Any

#: An RFC 5322 id, with or without its brackets.
MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")
#: What leads the ``request_ref`` of a stated rule said in a chat, which has no email: the chat's session follows
#: (the overlay's ``shared/smd_owed.py`` ``CHAT_REF``).
CHAT_REF = "session:"
_CHAT = re.compile(rf"^{CHAT_REF}\S{{1,590}}$")


def email_ref(rfc: Any, transport: Any = "") -> str:
    """The email's RFC id in its brackets, or the transport's own id only when there is none."""
    for given in (rfc, transport):
        bare = str(given or "").strip().strip("<>").strip()
        if MESSAGE_ID.match(bare):
            return f"<{bare}>"
    return str(transport or "").strip() or str(rfc or "").strip()


def is_chat(ref: str) -> bool:
    """Whether ``ref`` names a chat's session, not an email."""
    return bool(_CHAT.match(ref))


def _ids(ref: str, graph_id: str) -> tuple[str, ...]:
    """Every id a row of this email may be under.

    The id without its brackets is how an operations item was keyed before 2026-12-30. Such a row is read for the
    seat's hold-back window (8 days from the release of this change) and never rewritten; after it, drop ``bare``."""
    one = email_ref(ref, graph_id)
    bare = one.strip("<>")
    return tuple(dict.fromkeys(i for i in (one, bare, str(graph_id or "").strip()) if i))


def of_email(conn: sqlite3.Connection, ref: str, graph_id: str = "") -> list[sqlite3.Row]:
    """Every ``smd_owed`` row of the email, oldest first, whichever of its ids each is under."""
    ids = _ids(ref, graph_id)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return conn.execute(
        f"SELECT * FROM smd_owed WHERE request_ref IN ({marks}) OR (request_graph_id != '' "  # noqa: S608 - only question marks are put in the text
        f"AND request_graph_id IN ({marks})) ORDER BY created_at",
        (*ids, *ids),
    ).fetchall()


def is_email(row: Mapping[str, Any] | sqlite3.Row, ref: str, graph_id: str = "") -> bool:
    """Whether ``row`` is the email's, by the same rule."""
    return bool({row["request_ref"], row["request_graph_id"]} & set(_ids(ref, graph_id)))


__all__ = ["CHAT_REF", "MESSAGE_ID", "email_ref", "is_chat", "is_email", "of_email"]
