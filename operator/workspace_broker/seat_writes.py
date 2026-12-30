"""What the Operator Agent wrote to the client's system on a request's matter since its email arrived, read from the
seat's own write record each time the workspace reads the row (``handover_return.read_row``).

THE MISS (2026-12-29). The seat's turn put papers in a document's folder and told the person they were in; the same
request also went to the workspace, which was told nothing of it, did the real work and sent a different answer. The
note a turn ends with (:mod:`.seat_note`) is what the model chose to say, and it is lost with the turn.

THE RECORD. Every write the connector sends leaves two ``SMOKEBALL_WRITE`` rows in the audit log, its intent and its
outcome (``smokeball_connector/write_record.py``), whose writer the broker verified. Nothing is kept here: the account
is read again on every read of the row, so a write that lands later, or a gateway that restarted, changes nothing.
Success is a 2xx outcome. A 4xx was refused and is not told. Anything else (no outcome, no status, a 5xx) may have
happened, and is told as not known. A file is there only once its bytes are: they are a write of their own.

The writes are those on the row's matters (its tasks', or the seat's guess) by the Operator Agent, never SMD's or the
workspace's. The record names no email, so another email's work on the same matter is told too, and the words say so.
Ids only (Law 15). Whether the person was answered is in the thread the workspace reads, and is not said here.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from . import seat_note

logger = logging.getLogger(__name__)

DONE = (
    "From the Operator's record of its own changes, not from its note: made on matter {matter} since this email "
    "arrived, for this email or another one:"
)
UNKNOWN = (
    "Tried on matter {matter} since this email arrived, and not known to have happened. Look on the matter first; "
    "what is not there is still to be done, and is yours:"
)
NOTHING = "The Operator's record of its own changes shows none on matter {matter} since this email arrived."
UNREAD = (
    "The Operator's record of its own changes on this matter could not be read. Look on the matter for what is done "
    "before doing or saying any of it."
)
_FILE = re.compile(r"/matters/[^/]+/documents/files(?:/([^/]+))?(/content)?")
_WORDS = {"POST": "made", "PUT": "changed", "PATCH": "changed", "DELETE": "deleted"}


def _arrived(conn: sqlite3.Connection, ids: set[str]) -> str:
    """When the seat first recorded the email arriving; "" when it has no record of it."""
    row = conn.execute(
        "SELECT MIN(ts) FROM audit_log WHERE action_type = 'INBOUND_RECEIVED'"
        " AND json_extract(metadata, '$.vendor_message_id') IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(ids)),),
    ).fetchone()
    return str(row[0] or "")


def _writes(conn: sqlite3.Connection, matter: str, since: str) -> list[dict[str, Any]]:
    """The Operator Agent's writes on ``matter`` since then, one each (its outcome over its intent), oldest first."""
    found: dict[str, dict[str, Any]] = {}
    for (raw,) in conn.execute(
        "SELECT metadata FROM audit_log WHERE action_type = 'SMOKEBALL_WRITE' AND ts >= ? AND actor = 'operator'"
        " AND matter_ref = ? ORDER BY rowid",
        (since, matter),
    ):
        meta = json.loads(raw)
        if meta.get("phase") in ("intent", "result"):
            found[meta["write_id"]] = {**found.get(meta["write_id"], {}), **meta}
    return list(found.values())


def _outcome(write: dict[str, Any]) -> str:
    status = write.get("status") or 0
    return "done" if 200 <= status < 300 else "refused" if 400 <= status < 500 else "unknown"


def _said(writes: list[dict[str, Any]]) -> dict[str, list[str]]:
    """The writes in words, by outcome. A new file is one act: its record and then its bytes."""
    said: dict[str, list[str]] = {"done": [], "refused": [], "unknown": []}
    new: dict[str, str] = {}  # each new file's folder, until its bytes are told
    for w in writes:
        outcome, method, path = _outcome(w), w["method"], w["path"]
        file, folder = _FILE.fullmatch(path), w.get("folder_id")
        into = f" in folder {folder}" if folder else ""
        if file and method == "POST" and outcome == "done" and w.get("returned_id"):
            new[w["returned_id"]] = into
        elif file and method == "POST":  # no id came back: its bytes were never sent, though its record may exist
            said["refused" if outcome == "refused" else "unknown"].append(f"put a new file{into}")
        elif file and file[2]:
            into = new.pop(file[1], None)
            words = f"put file {file[1]}{into}" if into is not None else f"gave file {file[1]} new contents"
            # A refused upload leaves the new file's empty record behind: something to look at, not nothing.
            said["unknown" if into is not None and outcome == "refused" else outcome].append(words)
        elif file and file[1]:
            said[outcome].append(f"{_WORDS[method]} file {file[1]}{', now' + into if into else ''}")
        else:
            got = f", id {w['returned_id']}" if w.get("returned_id") else ""
            said[outcome].append(f"{_WORDS[method]} {path.split('/matters/')[-1].partition('/')[2] or path}{got}{into}")
    said["unknown"] += [f"put file {f}{into}" for f, into in new.items()]
    return said


def account(db_path: str, ids: set[str], matters: list[str]) -> str:
    """The account for a row whose email has ``ids``, on each of ``matters``; "" with no matter to look on. A
    matter with no change is told too: a note or a reply may claim one. Never raises."""
    if not matters:
        return ""
    parts: list[str] = []
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            since = _arrived(conn, ids)
            if not since:
                return UNREAD
            for matter in matters:
                said = _said(_writes(conn, matter, since))
                for words, lines in ((DONE, said["done"]), (UNKNOWN, said["unknown"])):
                    if lines:
                        parts.append("\n".join([words.format(matter=matter), *(f"- {line}" for line in lines)]))
                if not (said["done"] or said["unknown"]):
                    parts.append(NOTHING.format(matter=matter))
        finally:
            conn.close()
    except (sqlite3.Error, ValueError, KeyError, TypeError):
        logger.warning("seat_writes: the write record could not be read", exc_info=True)
        return UNREAD
    return "\n\n".join(parts)


def beside(db_path: str, row: sqlite3.Row, envelope: dict[str, Any], matters: list[Any]) -> dict[str, Any]:
    """The row's envelope as this read answers it: ``envelope`` with the account after the seat's own notes."""
    ids = {str(row[k] or "").strip() for k in ("request_ref", "request_graph_id")} - {""}
    told = account(db_path, ids, [str(m) for m in dict.fromkeys(matters) if m])
    mine = [{"request_ref": row["request_ref"], "text": told}] if told else []
    notes = [*(envelope.get(seat_note.KEY) or []), *mine]
    return {**envelope, seat_note.KEY: notes} if mine else envelope


__all__ = ["DONE", "NOTHING", "UNKNOWN", "UNREAD", "account", "beside"]
