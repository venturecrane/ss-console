"""A matter's delivered work, including what SMD filed by hand (2026-12-03).

WHY (A&P, invented values here). An attorney quoted a joint demand letter SMD
had filed by hand into two matters the day before. The Operator answered that
"the demand job did not complete and no document was filed" on one of them,
and that his quote "did not come from my reply in this thread". It had read
its job rows alone: the job had stopped, so its row said failed, and SMD's
filing and SMD's note never reached the answer.

The Captain's rule: documents SMD files by hand, and the replies sent for them,
are the Operator's own work. Whether something was done or filed is read by
code from every record of it, never from a job row's state alone:

* a job row a lane marked ``delivered``;
* a ``DELIVERY_PROVEN`` row (the far end read back by id, size and hash) for a
  job in any state: SMD's hand filing of a stopped job writes one
  (``runners/jobs/jobs/hand_delivery.py``);
* an SMD note (``note_jobs``) that names the matter, or answers an email in the
  thread: the words SMD had the Operator send about the work.

The turn also has what this mailbox sent in the thread (``thread_recent``'s
``sent``, with attachment names). :func:`delivered_work` is the one read; the
thread context and the reply's negation check (overlay
``shared/filed_claims.py``) both stand on it. Every read is read-only, and a
store this seat never made reads as no rows.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

logger = logging.getLogger(__name__)

#: A lane whose job ends in a filed deliverable named by matter number, by the
#: lane name a ``DELIVERY_PROVEN`` row carries: its table, what the deliverable
#: is called (``""``: the row's ``document_class``), its read of delivered rows
#: on matters and its read of one job. Written out per lane: no SQL is composed.
MATTER_LANES: dict[str, tuple[str, str, str, str]] = {
    "drafting": (
        "drafting_jobs",
        "",
        "SELECT updated_at, delivery_json, document_class AS klass, matter_number FROM drafting_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND matter_number IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
        "SELECT state, delivery_json, document_class AS klass, matter_number, request_ref FROM drafting_jobs "
        "WHERE id=?",
    ),
    "demand": (
        "demand_jobs",
        "demand",
        "SELECT updated_at, delivery_json, NULL AS klass, matter_number FROM demand_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND matter_number IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
        "SELECT state, delivery_json, NULL AS klass, matter_number, request_ref FROM demand_jobs WHERE id=?",
    ),
    "medchron": (
        "medchron_jobs",
        "medical chronology",
        "SELECT updated_at, delivery_json, NULL AS klass, matter_number FROM medchron_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND matter_number IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
        "SELECT state, delivery_json, NULL AS klass, matter_number, request_ref FROM medchron_jobs WHERE id=?",
    ),
}
MAX_MATTERS = 5
MAX_ITEMS = 20
_MATTER_NUMBER = re.compile(r"^[0-9]{3,12}$")
_NOTE_SCAN = 200

_PROOF_SQL = (
    "SELECT a.ts, json_extract(a.metadata,'$.lane'), json_extract(a.metadata,'$.job_id') "
    "FROM audit_log a WHERE a.action_type='DELIVERY_PROVEN' AND a.ts >= ? "
    "ORDER BY a.ts DESC LIMIT 200"
)


def matter_numbers(raw: Any) -> list[str]:
    """The matter numbers a request names, at most :data:`MAX_MATTERS`; others dropped."""
    if not isinstance(raw, list):
        return []
    out = [str(m).strip() for m in raw if isinstance(m, (str, int)) and _MATTER_NUMBER.match(str(m).strip())]
    return list(dict.fromkeys(out))[:MAX_MATTERS]


def _files(raw: Any) -> list[str]:
    try:
        files = (json.loads(raw or "{}") or {}).get("files") or []
    except (ValueError, AttributeError):
        return []
    return [str(f.get("name") or "")[:200] for f in files if isinstance(f, dict) and f.get("name")]


def _item(at: Any, document: str, matter: Any, files: list[str], *, by_hand: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "at": str(at or ""),
        "document": document or "document",
        "matter": str(matter or ""),
        "files": files,
    }
    if by_hand:
        out["by_hand"] = True
    return out


def _wanted(row: sqlite3.Row, matters: list[str], refs: list[str]) -> bool:
    return str(row["matter_number"] or "") in matters or str(row["request_ref"] or "") in refs


def _delivered_rows(conn: sqlite3.Connection, tables: set[str], matters: list[str], since: str) -> list[dict[str, Any]]:
    """Lane rows marked delivered on these matters (the thread's own lanes are
    ``thread_recent.delivered_for_refs``)."""
    if not matters:
        return []
    out: list[dict[str, Any]] = []
    for table, label, sql, _one in MATTER_LANES.values():
        if table not in tables:
            continue
        try:
            rows = conn.execute(sql, (since, json.dumps(matters))).fetchall()
        except sqlite3.Error as exc:
            logger.warning("matter_work: %s not read (%s)", table, type(exc).__name__)
            continue
        out += [
            _item(
                r["updated_at"],
                label or str(r["klass"] or ""),
                r["matter_number"],
                _files(r["delivery_json"]),
                by_hand=False,
            )
            for r in rows
        ]
    return out


def hand_filed(
    conn: sqlite3.Connection, tables: set[str], matters: list[str], refs: list[str], since: str
) -> list[dict[str, Any]]:
    """Jobs whose row is NOT ``delivered`` but whose filing is proven
    (``DELIVERY_PROVEN``): what SMD filed by hand for a stopped job. Each on
    these matters or for a request email among ``refs``."""
    if "audit_log" not in tables or not (matters or refs):
        return []
    try:
        proofs = conn.execute(_PROOF_SQL, (since,)).fetchall()
    except sqlite3.Error as exc:
        logger.warning("matter_work: proofs not read (%s)", type(exc).__name__)
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for at, lane, job_id in proofs:
        where = MATTER_LANES.get(str(lane or ""))
        if where is None or where[0] not in tables or (str(lane), str(job_id)) in seen:
            continue
        seen.add((str(lane), str(job_id)))
        _table, label, _rows, one = where
        try:
            row = conn.execute(one, (str(job_id),)).fetchone()
        except sqlite3.Error:
            continue
        if row is None or str(row["state"] or "") == "delivered" or not _wanted(row, matters, refs):
            continue
        out.append(
            _item(
                at, label or str(row["klass"] or ""), row["matter_number"], _files(row["delivery_json"]), by_hand=True
            )
        )
    return out


def _notes(conn: sqlite3.Connection, tables: set[str], matters: list[str], since: str) -> list[dict[str, Any]]:
    """SMD notes whose words name one of these matters."""
    if "note_jobs" not in tables or not matters:
        return []
    try:
        rows = conn.execute(
            "SELECT created_at, text FROM note_jobs WHERE created_at >= ? ORDER BY created_at DESC LIMIT ?",
            (since, _NOTE_SCAN),
        ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("matter_work: notes not read (%s)", type(exc).__name__)
        return []
    out: list[dict[str, Any]] = []
    for at, text in rows:
        for number in matters:
            if re.search(rf"(?<![0-9]){re.escape(number)}(?![0-9])", str(text or "")):
                out.append(_item(at, "note from SMD", number, [], by_hand=True))
    return out


def tables_of(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def delivered_work(db_path: str, *, matters: list[str], since: str) -> list[dict[str, Any]]:
    """Every record of work delivered on these matters at or after ``since``,
    oldest first, the newest :data:`MAX_ITEMS`: delivered job rows, hand
    filings and SMD notes naming them. Raises when the store cannot be opened:
    "could not look" is never "nothing filed"."""
    wanted = matter_numbers(matters)
    if not wanted:
        return []
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = tables_of(conn)
        out = (
            _delivered_rows(conn, tables, wanted, since)
            + hand_filed(conn, tables, wanted, [], since)
            + _notes(conn, tables, wanted, since)
        )
    finally:
        conn.close()
    out.sort(key=lambda f: f["at"])
    return out[-MAX_ITEMS:]


__all__ = ["MATTER_LANES", "MAX_ITEMS", "MAX_MATTERS", "delivered_work", "hand_filed", "matter_numbers", "tables_of"]
