"""What the record of our own deliveries says (``handed_deliveries.files_json``): which documents an earlier request
on a matter was given, and whose each one was.

WHOSE: the person it was made for, sent by the workspace with each file it delivers (``person``, their address;
``attorney``, their name, from a workspace a release behind). A later correction of the
document teaches that person's own work and nobody else's (``rule_reach_said.made_for``). A delivery recorded before
2026-12-30 names none, so nothing is learned from it.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import handed, handed_correct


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


def deliveries(db_path: str) -> list[dict[str, Any]]:
    """Every delivery, oldest first, with the request it answered: ``{owed_id, envelope_json, document_class, files}``."""
    from .handed_return import _connect  # at call time: it imports this file

    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT d.owed_id, o.envelope_json, o.document_class, d.files_json FROM handed_deliveries d "
            "JOIN smd_owed o ON o.id = d.owed_id ORDER BY d.delivered_at"
        ).fetchall()
    finally:
        conn.close()
    given = [(dict(r), json.loads(r["files_json"] or "[]")) for r in rows]
    return [{**r, "files": [f for f in files if isinstance(f, dict) and f.get("file_id")]} for r, files in given]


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


__all__ = ["attorney_of", "deliveries", "handed_on_matter", "people_of"]
