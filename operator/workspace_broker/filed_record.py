"""Whether each job asked for in a thread is filed, read from the filed record.

WHY (A&P, 2026-12-03; invented values in the tests). Two replies were untrue
to what was filed, for one reason. A litigation status list stopped and SMD
filed it by hand; the firm's next email in that thread, about that list, was
answered with a question asking whose cases were meant, because the turn saw
only jobs whose row said ``delivered``. The same day an attorney quoted a joint
demand SMD had filed by hand, and the reply said the demand job "did not
complete and no document was filed". Both read a job row's state, and a job
row's state is not whether its work was filed.

What is filed is read from the record the filing itself wrote, never from a
list someone keeps:

* the job's row says ``delivered`` (its lane filed it and recorded so);
* a ``DELIVERY_PROVEN`` row names the job: the far end was read back by id,
  size and hash. The lanes write it, and so does SMD's recording of a delivery
  made by hand (``runners/jobs/jobs/hand_delivery.py``), whatever the row's
  state;
* the case system's own write record: every write to the firm's Smokeball by
  anyone but the jobs runner is recorded by the connector client before it is
  sent, or it is not sent (``smokeball_connector/write_record.py``, the
  ``SMOKEBALL_WRITE`` rows). A file's bytes landing (``PUT
  /matters/<id>/documents/files/<id>/content``, a result with a 2xx status and
  no error) on the matter the job files into, at or after the job was asked
  for, by a hand of SMD's (not the Operator's own turn, not a reconciler), is
  that job's work filed by hand.

:func:`thread_jobs` answers, for the request emails of one thread, each job in
a lane whose job ends in a filed deliverable: what it is, its matter or scope,
and ``filed`` (``"delivered"``, ``"proven"``, ``"by_hand"`` or ``""``). The
thread context shows the firm's filed work from it (``thread_recent``) and the
reply's check reads it before a reply may say that something is not filed
(overlay ``shared/filed_claims.py``). Every read is read-only; a lane whose
table this seat never made reads as no jobs, and a store that cannot be opened
raises: "could not look" is never "not filed".
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

logger = logging.getLogger(__name__)

#: The lanes whose job ends in a deliverable the firm gets in the request's
#: thread, and what the deliverable is called (``""``: the row's
#: ``document_class``). Their tables are ``<lane>_jobs``.
LANES: dict[str, str] = {
    "drafting": "",
    "demand": "demand",
    "medchron": "medical chronology",
    "litigation": "litigation status list",
    "casefile": "case file status",
    "records": "documents from the matter's file",
}
LITIGATION_REPORTS = {"deadlines": "deadlines report", "reassign": "staff reassignment"}
MAX_JOBS = 40
MAX_REFS = 50
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
#: A file's bytes landing in a matter: the one write that is a filing.
_CONTENT_PATH = re.compile(r"^/matters/([0-9a-fA-F-]{36})/documents/files/[^/]+/content$")
#: Writers whose writes are not the work of a job: the Operator's own turn
#: (its writes are its own replies' work), and code that reconciles the seat.
_NOT_HAND = re.compile(r"^(?:operator|webhook-reconciler|seed-staging-matter)\b")

#: Each lane's rows for these request emails, every state, written out per
#: lane: no SQL is composed.
_JOBS_SQL: dict[str, str] = {
    "drafting": (
        "SELECT * FROM drafting_jobs WHERE updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20"
    ),
    "demand": (
        "SELECT * FROM demand_jobs WHERE updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20"
    ),
    "medchron": (
        "SELECT * FROM medchron_jobs WHERE updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20"
    ),
    "litigation": (
        "SELECT * FROM litigation_jobs WHERE updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20"
    ),
    "casefile": (
        "SELECT * FROM casefile_jobs WHERE updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20"
    ),
    "records": (
        "SELECT * FROM records_jobs WHERE updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20"
    ),
}
_PROVEN_SQL = (
    "SELECT json_extract(metadata,'$.lane'), json_extract(metadata,'$.job_id') FROM audit_log "
    "WHERE action_type='DELIVERY_PROVEN' AND ts >= ? AND json_valid(metadata)"
)
_WRITES_SQL = (
    "SELECT ts, actor, matter_ref, json_extract(metadata,'$.path'), json_extract(metadata,'$.status'), "
    "json_extract(metadata,'$.error') FROM audit_log "
    "WHERE action_type='SMOKEBALL_WRITE' AND ts >= ? AND json_valid(metadata) "
    "AND json_extract(metadata,'$.phase')='result' AND json_extract(metadata,'$.method')='PUT'"
)


def _names(raw: Any) -> list[str]:
    try:
        files = (json.loads(raw or "{}") or {}).get("files") or []
    except (ValueError, AttributeError, TypeError):
        return []
    return [str(f.get("name") or "")[:200] for f in files if isinstance(f, dict) and f.get("name")]


def _col(row: sqlite3.Row, name: str) -> str:
    return str(row[name] or "") if name in row.keys() else ""


def _proven(conn: sqlite3.Connection, tables: set[str], since: str) -> set[tuple[str, str]]:
    if "audit_log" not in tables:
        return set()
    return {(str(lane), str(job)) for lane, job in conn.execute(_PROVEN_SQL, (since,)) if lane and job}


def _hand_writes(conn: sqlite3.Connection, tables: set[str], since: str) -> list[tuple[str, str]]:
    """``(ts, matter id)`` of each file's bytes a hand of SMD's landed in a matter."""
    if "audit_log" not in tables:
        return []
    out: list[tuple[str, str]] = []
    for ts, actor, matter, path, status, error in conn.execute(_WRITES_SQL, (since,)):
        m = _CONTENT_PATH.match(str(path or ""))
        if not m or error or not isinstance(status, int) or not 200 <= status < 300:
            continue
        if _NOT_HAND.match(str(actor or "")):
            continue
        out.append((str(ts or ""), str(matter or m.group(1)).lower()))
    return out


def _job(lane: str, row: sqlite3.Row) -> dict[str, Any]:
    what = LANES[lane] or _col(row, "document_class") or "document"
    if lane == "litigation" and _col(row, "report"):
        what = LITIGATION_REPORTS.get(_col(row, "report"), what)
    matter = _col(row, "matter_number")
    out: dict[str, Any] = {
        "lane": lane,
        "job_id": _col(row, "id") or _col(row, "job_id"),
        "asked_at": _col(row, "created_at"),
        "at": _col(row, "updated_at"),
        "state": _col(row, "state"),
        "document": what,
        "matter": "" if _UUID.match(matter) else matter,
        "files": _names(_col(row, "delivery_json")),
        # The matter the job's work is filed into: a drafting or demand job
        # may file into the firm's library matter, a list lane always does.
        "_into": (_col(row, "file_to_matter_id") or _col(row, "matter_id")).lower(),
    }
    if "scope_json" in row.keys():
        out["scope_json"] = _col(row, "scope_json")
        out["requester"] = _col(row, "requester")
    return out


def _filed(job: dict[str, Any], proven: set[tuple[str, str]], writes: list[tuple[str, str]]) -> str:
    if job["state"] == "delivered":
        return "delivered"
    if (job["lane"], job["job_id"]) in proven:
        return "proven"
    # The records lane sends documents, it files none: only its row says.
    if job["lane"] != "records" and job["_into"] and job["asked_at"]:
        if any(matter == job["_into"] and ts >= job["asked_at"] for ts, matter in writes):
            return "by_hand"
    return ""


def thread_jobs(db_path: str, refs: list[str], since: str) -> list[dict[str, Any]]:
    """Every job in a delivering lane asked for by one of these request emails
    (internet message ids) and touched at or after ``since``, oldest first,
    each with ``filed``. Raises when the store cannot be opened."""
    wanted = json.dumps([r for r in refs if isinstance(r, str) and r][:MAX_REFS])
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        jobs: list[dict[str, Any]] = []
        for lane in LANES:
            table = f"{lane}_jobs"
            if table not in tables:
                continue
            try:
                rows = conn.execute(_JOBS_SQL[lane], (since, wanted)).fetchall()
            except sqlite3.Error as exc:
                logger.warning("filed_record: %s not read (%s)", table, type(exc).__name__)
                continue
            jobs += [_job(lane, r) for r in rows]
        if not jobs:
            return []
        first = min(j["asked_at"] for j in jobs if j["asked_at"]) if any(j["asked_at"] for j in jobs) else since
        proven = _proven(conn, tables, min(first, since))
        writes = _hand_writes(conn, tables, min(first, since))
    finally:
        conn.close()
    for j in jobs:
        j["filed"] = _filed(j, proven, writes)
        del j["_into"]
    jobs.sort(key=lambda j: j["at"])
    return jobs[-MAX_JOBS:]


__all__ = ["LANES", "LITIGATION_REPORTS", "MAX_JOBS", "thread_jobs"]
