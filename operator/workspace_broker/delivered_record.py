"""What the record of our own deliveries says (``handed_deliveries.files_json``): which documents an earlier request
on a matter was given, whose each one was, and what the workspace saved for the requests of one email thread.

WHOSE: the person it was made for, sent by the workspace with each file it delivers (``person``, their address;
``attorney``, their name, from a workspace a release behind). A later correction of the
document teaches that person's own work and nobody else's (``rule_reach_said.made_for``). A delivery recorded before
2026-12-30 names none, so nothing is learned from it.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from . import handed, handed_correct

logger = logging.getLogger(__name__)


def people_of(db_path: str, owed_ids: list[str] | None = None) -> dict[str, str]:
    """Whom each delivered file was made for, as its newest delivery naming one says, and ``""`` when none does; of these
    requests alone when given."""
    from .handed_return import _connect  # at call time: it imports this file

    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT owed_id, files_json FROM handed_deliveries ORDER BY delivered_at").fetchall()
    finally:
        conn.close()
    files = (
        f for r in rows if owed_ids is None or r["owed_id"] in owed_ids for f in json.loads(r["files_json"] or "[]")
    )
    out: dict[str, str] = {}
    for f in files:
        if isinstance(f, dict) and f.get("file_id"):
            file_id = str(f["file_id"])
            out[file_id] = str(f.get("person") or f.get("attorney") or "") or out.get(file_id, "")
    return out


def attorney_of(db_path: str, file_id: str) -> str | None:
    """Whose document a file we delivered was; None when no delivery says."""
    return people_of(db_path).get(file_id) or None


def handed_on_matter(
    db_path: str, matter: str, work_kind: str, klass: str | None, owed_id: str
) -> list[dict[str, Any]]:
    """Every document an earlier hand-over made for a task of the same lane and matter, newest first by when its bytes
    were delivered or last corrected (``handed_correct``), of the same document class
    (``klass`` None: of any; a task's own, or its row's from before tasks), each
    ``{role, file_id, name, size, sha256}`` as its delivery read it back; [] when none or unread."""
    from .handed_return import _connect, _envelope, _tasks  # at call time: it imports this file

    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT o.envelope_json, o.document_class, d.files_json, d.delivered_at FROM handed_deliveries d "
            "JOIN smd_owed o ON o.id = d.owed_id WHERE d.owed_id != ?",
            (owed_id,),
        ).fetchall()
    except sqlite3.Error:
        return []  # no hand-over delivered yet on this seat: its table is not there
    finally:
        conn.close()
    out = []
    for r in rows:
        env = _envelope(r["envelope_json"])
        tasks = {t["id"]: t for t in _tasks(db_path, env)}
        first = next(iter(tasks.values()))
        for f in json.loads(r["files_json"] or "[]"):
            t = tasks.get(f.get("task"), first) if isinstance(f, dict) else first
            of = t.get("document_class", "") if handed.TASKS in env else r["document_class"]
            if t["work_kind"] != work_kind or t["matter_id"] != matter or klass not in (None, of):
                continue
            if isinstance(f, dict) and f.get("file_id") and f.get("name"):
                at = handed_correct.recorded_at(f, r["delivered_at"])
                out.append((at, {"role": "draft", "file_id": str(f["file_id"]), "name": str(f["name"]),
                                 "size": f.get("bytes"), "sha256": f.get("sha256")}))  # fmt: skip
    return [f for _at, f in sorted(out, key=lambda x: x[0], reverse=True)]


def saved_in_thread(
    conn: sqlite3.Connection, conversation_id: str, refs_json: str, since: str, labels: dict[str, str]
) -> list[dict[str, Any]]:
    """The documents the workspace saved since ``since`` for the requests of one email thread: one entry for each piece
    of work of each delivery, ``{at, document, matter, files}``, the document called by ``labels`` (by kind of work),
    else its class. A request is the thread's by its row's conversation, or by its email being one of the thread's
    (``refs_json``) where the row names no conversation. Names only, never the reply's words, and no folder: the record
    holds none. A delivery that saved nothing (an answer, a quiet ending) has no entry. [] when the record cannot be
    read, so it never costs the caller what else it reads."""
    try:
        rows = conn.execute(
            "SELECT o.envelope_json, o.document_class, o.matter_number, d.files_json, d.delivered_at "
            "FROM handed_deliveries d JOIN smd_owed o ON o.id = d.owed_id WHERE d.delivered_at >= ? "
            "AND (o.conversation_id = ? OR (o.conversation_id = '' "
            "AND o.request_ref IN (SELECT value FROM json_each(?)))) ORDER BY d.delivered_at DESC LIMIT 20",
            (since, conversation_id, refs_json),
        ).fetchall()
        return [entry for row in rows for entry in _saved(row, labels)]
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.warning("delivered_record: the thread's deliveries were not read (%s)", type(exc).__name__)
        return []


def _saved(row: sqlite3.Row, labels: dict[str, str]) -> list[dict[str, Any]]:
    """One delivery's entries (:func:`saved_in_thread`). A file that names no task is the first's."""
    from .handed_return import _envelope, _inferred  # at call time: it imports this file

    env = _envelope(row["envelope_json"])
    tasks = {t["id"]: t for t in handed.tasks_of(env)}
    names: dict[str, list[str]] = {}
    for f in json.loads(row["files_json"] or "[]"):
        if f.get("name"):
            task = f["task"] if f.get("task") in tasks else next(iter(tasks))
            names.setdefault(task, []).append(str(f["name"])[:200])
    of_row = "" if len(tasks) > 1 or _inferred(env) else row["matter_number"]
    out = []
    for task, files in names.items():
        t = tasks[task]
        klass = t.get("document_class", "") if handed.TASKS in env else row["document_class"]
        what = labels.get(t["work_kind"]) or klass or "document"
        out.append({"at": row["delivered_at"], "document": what, "matter": t.get("matter_number") or of_row,
                    "files": files})  # fmt: skip
    return out


__all__ = ["attorney_of", "handed_on_matter", "people_of", "saved_in_thread"]
