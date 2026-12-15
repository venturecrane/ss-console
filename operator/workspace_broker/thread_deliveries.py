"""THE ONE HOME of what a thread has already delivered (review of #4658, round 3): every document a delivery of
this email conversation filed on the matter, read from EVERY delivery record the seat keeps, each with the sha it
was delivered at, when, and the delivery that filed it. ADVISORY: it informs the workspace and its reader, and
never stops a hand-over.

* the lanes' own deliveries: a delivered job of a filing lane on the row's matter whose request email is in this
  conversation (its delivery report paired with its last ``DELIVERY_PROVEN`` read-back by id, the drafting
  ledger's own rule, ``drafting_ledger.pair_proven``), and the job the row names (its ``revise_of`` or ``job_id``)
  when delivered. A delivered job with no request email is in no thread and is skipped;
* the hand-overs' own deliveries (``handover_deliveries``): every other row of this conversation that recorded one.

Every delivery is ordered by when it was delivered and the newest of each file id is kept: a revision is a new
version of the same file id. A mailbox lookup is made once per email; one that fails leaves that job out and
marks the history incomplete (``complete: False``), and the hand-over goes on. A delivered document whose read-back
cannot be paired is still listed, with no sha. Ids, names, times and hashes only (Law 15).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from typing import Any

_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
#: The lanes that file documents on a matter, each one literal statement: its delivered jobs on one matter.
DELIVERED_SQL: dict[str, str] = {
    "drafting_jobs": "SELECT id, request_ref, delivery_json, updated_at FROM drafting_jobs WHERE matter_id = ? AND "
    "state = 'delivered' ORDER BY created_at DESC LIMIT 20",
    "demand_jobs": "SELECT id, request_ref, delivery_json, updated_at FROM demand_jobs WHERE matter_id = ? AND "
    "state = 'delivered' ORDER BY created_at DESC LIMIT 20",
    "medchron_jobs": "SELECT id, request_ref, delivery_json, updated_at FROM medchron_jobs WHERE matter_id = ? AND "
    "state = 'delivered' ORDER BY created_at DESC LIMIT 20",
}
#: One delivered job by its id, in each filing lane.
ONE_SQL: dict[str, str] = {
    "drafting_jobs": "SELECT id, request_ref, delivery_json, updated_at FROM drafting_jobs WHERE id = ? AND "
    "state = 'delivered'",
    "demand_jobs": "SELECT id, request_ref, delivery_json, updated_at FROM demand_jobs WHERE id = ? AND "
    "state = 'delivered'",
    "medchron_jobs": "SELECT id, request_ref, delivery_json, updated_at FROM medchron_jobs WHERE id = ? AND "
    "state = 'delivered'",
}
PROVEN_SQL = (
    "SELECT metadata, ts FROM audit_log WHERE action_type='DELIVERY_PROVEN' "
    "AND json_extract(metadata,'$.lane')=? AND json_extract(metadata,'$.job_id')=? ORDER BY rowid DESC LIMIT 1"
)
HANDOVER_SQL = (
    "SELECT d.owed_id, d.files_json, d.delivered_at FROM handover_deliveries d JOIN smd_owed o ON o.id = d.owed_id "
    "WHERE o.conversation_id = ? AND o.id != ?"
)


def _lane_files(conn: sqlite3.Connection, tables: set[str], table: str, row: sqlite3.Row) -> list[dict[str, Any]]:
    from .drafting_ledger import pair_proven

    lane = table.removesuffix("_jobs")
    delivery = json.loads(row[2]) if row[2] else {}
    files = [f for f in (delivery.get("files") if isinstance(delivery, dict) else None) or [] if isinstance(f, dict)]
    proof = conn.execute(PROVEN_SQL, (lane, str(row[0]))).fetchone() if "audit_log" in tables else None
    at = str((proof[1] if proof else None) or row[3] or "")
    paired = pair_proven(files, (json.loads(proof[0]) or {}).get("files") if proof else None)
    if paired is not None:
        return [{**f, "delivery": str(row[0]), "at": at} for f in paired]
    return [
        {"file_id": str(f["file_id"]), "name": str(f.get("name") or ""), "role": str(f.get("role") or ""),
         "sha256": "", "delivery": str(row[0]), "at": at}
        for f in files if f.get("file_id") and f.get("name")
    ]  # fmt: skip


def thread_deliveries(
    db_path: str,
    *,
    owed_id: str,
    env: dict[str, Any],
    conversation_id: str,
    matter_id: str,
    thread_of: Callable[[str], str] | None,
) -> dict[str, Any]:
    """``{"files": [...], "complete": bool}``: every document this thread delivered before the row ``owed_id``,
    the newest delivery of each file id, oldest first, each ``{file_id, name, role, sha256 ("" when its read-back
    cannot be paired), delivery, at}``. ``complete`` is False when a mailbox lookup failed (that job left out)."""
    found: list[dict[str, Any]] = []
    complete = True
    threads: dict[str, str | None] = {}

    def thread(ref: str) -> str | None:
        nonlocal complete
        if ref not in threads:
            try:
                threads[ref] = thread_of(ref) if thread_of is not None else None
            except Exception:  # noqa: BLE001 - "could not look": that job left out, the history marked incomplete
                threads[ref], complete = None, False
        return threads[ref]

    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        named = str(env.get("revise_of") or env.get("job_id") or "")
        seen: set[str] = set()
        for table in (t for t in DELIVERED_SQL if t in tables):
            rows = list(conn.execute(DELIVERED_SQL[table], (matter_id,)).fetchall()) if matter_id else []
            if _ULID.match(named):
                rows += conn.execute(ONE_SQL[table], (named,)).fetchall()
            for row in rows:
                if str(row[0]) in seen:
                    continue
                if str(row[0]) != named:
                    ref = str(row[1] or "")
                    if not ref or not conversation_id or thread(ref) != conversation_id:
                        continue  # no request email (in no thread), or another thread's, or not known
                seen.add(str(row[0]))
                found += _lane_files(conn, tables, table, row)
        if conversation_id and "handover_deliveries" in tables:
            for delivery, files_json, at in conn.execute(HANDOVER_SQL, (conversation_id, owed_id)):
                for f in json.loads(files_json or "[]"):
                    if isinstance(f, dict) and f.get("file_id"):
                        found.append({"file_id": str(f["file_id"]), "name": str(f.get("name") or ""), "role": "",
                                      "sha256": str(f.get("sha256") or ""), "delivery": str(delivery),
                                      "at": str(at or "")})  # fmt: skip
    finally:
        conn.close()
    newest: dict[str, dict[str, Any]] = {}
    for f in sorted(found, key=lambda f: f["at"]):
        newest.pop(f["file_id"], None)
        newest[f["file_id"]] = f
    return {"files": list(newest.values()), "complete": complete}


__all__ = ["DELIVERED_SQL", "HANDOVER_SQL", "ONE_SQL", "PROVEN_SQL", "thread_deliveries"]
