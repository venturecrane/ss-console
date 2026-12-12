"""Was the delivered chronology's later version SMD's own re-file?

WHY (2026-12-03): a redo found the delivered chronology in the matter no longer
matched the bytes filed at delivery. The seat's audit log showed the later
version was SMD's own root re-file (a SMOKEBALL_WRITE by root whose body sha
equals the current bytes), not the attorney's edit. The redo goes on either
way (``redo_form.EDITED_NOTE``); this only lets the note say whose change it
was. Read only; any trouble reading the log answers False (the note then says
only that the document changed).
"""

from __future__ import annotations

import json
import os
import sqlite3

from .. import seat_layout

#: Added to the note when the audit log proves the change was SMD's own.
REFILE_SENTENCE = "The change was SMD's own re-file."


def smd_refiled(matter_id: str, file_id: str, sha256: str, audit_db: str | None = None) -> bool:
    """True when the audit log holds a root SMOKEBALL_WRITE that put a new
    version of this file whose body sha equals ``sha256`` and finished without
    an error."""
    from ..records.thread import AUDIT_DB_ENV

    db = audit_db or os.environ.get(AUDIT_DB_ENV) or seat_layout.AUDIT_DB
    path = f"/matters/{matter_id}/documents/files/{file_id}/content"
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return False
    try:
        rows = conn.execute(
            "SELECT actor, metadata FROM audit_log WHERE action_type='SMOKEBALL_WRITE' AND input_digest = ? "
            "AND json_extract(metadata,'$.path') = ?",
            (sha256, path),
        ).fetchall()
    except sqlite3.Error:
        return False
    finally:
        conn.close()
    for actor, meta in rows:
        try:
            m = json.loads(meta or "{}")
        except ValueError:
            continue
        if (
            actor != "operator"
            and m.get("peer_uid") == 0
            and m.get("phase") == "result"
            and m.get("method") == "PUT"
            and not m.get("error")
        ):
            return True
    return False
