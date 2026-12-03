"""The documents filed with an SMD reply note (``note_verbs``): what the root
command passes as ``filed``, and which of them a delivery proof vouches for.

A sha vouches only when it is on a ``DELIVERY_PROVEN`` row whose job is a job
in the answered email's thread (2026-12-02, review r39): a document filed on
another matter, or for another request, is no evidence for this note's numbers.
The job's request email is placed in a thread the way the hand-filing gate
places it (``runners/jobs/jobs/hand_filing_gate.py``, which this package cannot
import): its row in the request index ``requests.db``, by its Graph id or its
RFC id, and that row's ``thread_ref`` (the Graph conversation id). Anything
that cannot be read vouches for nothing.
"""

from __future__ import annotations

import os
import re
import sqlite3
from typing import Any

from . import job_lanes, seat_layout

#: The documents a reply note may cite as filed with it, and their text in all.
MAX_FILED = 20
MAX_FILED_CHARS = 2_000_000
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
REQUEST_INDEX_ENV = "SMD_REQUEST_INDEX_DB_PATH"

#: Each lane's job's request email: every lane's jobs are ``<lane>_jobs`` in
#: the audit db, keyed ``id`` (the records lane's ``job_id``). The lanes are
#: ``job_lanes.JOB_LANES``, their one home (``job-lanes.yaml``).
_JOBS_TABLE = {lane: f"{lane}_jobs" for lane in job_lanes.JOB_LANES}
_IDENT = re.compile(r"^[a-z_]+$")
#: The jobs table's key column, read from its own schema (``LaneLedger.ID``).
_KEY_SQL = "SELECT name FROM pragma_table_info(?) WHERE pk=1"
#: One unreadable row must not refuse every note: a row whose metadata is not
#: JSON, or a files entry that is not an object, carries no sha.
_PROVEN_SQL = (
    "SELECT json_extract(a.metadata,'$.lane'), json_extract(a.metadata,'$.job_id'), "
    "CASE WHEN f.type='object' THEN json_extract(f.value,'$.sha256') END "
    "FROM audit_log a, json_each(CASE WHEN json_valid(a.metadata) THEN a.metadata ELSE '{}' END,'$.files') f "
    "WHERE a.action_type='DELIVERY_PROVEN'"
)
_THREAD_SQL = "SELECT thread_ref FROM requests WHERE vendor_message_id=? OR internet_message_id=?"


class FiledRefused(ValueError):
    """``filed`` is malformed; nothing was recorded."""


def filed_of(raw: Any) -> list[dict[str, str]]:
    """``filed``: each document filed with a reply note, ``{sha256, text}``,
    one per sha, ordered by sha. Raises ``FiledRefused``."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_FILED:
        raise FiledRefused(f"filed must list at most {MAX_FILED} documents, each its sha256 and text")
    out: dict[str, str] = {}
    for f in raw:
        sha = str(f.get("sha256") or "").strip().lower() if isinstance(f, dict) else ""
        text = f.get("text") if isinstance(f, dict) else None
        if not _SHA256.match(sha) or not isinstance(text, str):
            raise FiledRefused("each filed document is its sha256 (64 hex) and its text")
        out[sha] = text
    if sum(len(t) for t in out.values()) > MAX_FILED_CHARS:
        raise FiledRefused(f"the filed documents' text is over {MAX_FILED_CHARS} characters in all")
    return [{"sha256": k, "text": out[k]} for k in sorted(out)]


def request_index_path() -> str:
    return os.environ.get(REQUEST_INDEX_ENV) or seat_layout.REQUESTS_DB


def _proofs(audit_db: str, shas: set[str]) -> dict[str, set[tuple[str, str]]]:
    """Each wanted sha's (lane, job_id) pairs from the delivery proofs."""
    out: dict[str, set[tuple[str, str]]] = {}
    conn = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
    try:
        for lane, job_id, sha in conn.execute(_PROVEN_SQL):
            key = str(sha or "").lower()
            if key in shas and lane and job_id:
                out.setdefault(key, set()).add((str(lane), str(job_id)))
    finally:
        conn.close()
    return out


def _select_ref(table: str, key: str) -> str:
    """The job row's request_ref read. S608: the table is a declared lane's and
    the key its own schema's, both checked plain identifiers; the id is bound."""
    return f"SELECT request_ref FROM {table} WHERE {key}=?"  # noqa: S608 - identifiers checked by the caller


def _request_ref(conn: sqlite3.Connection, lane: str, job_id: str) -> str:
    table = _JOBS_TABLE.get(lane)
    if table is None:
        return ""
    try:
        keys = [str(r[0]) for r in conn.execute(_KEY_SQL, (table,)).fetchall()]
        if len(keys) != 1 or not _IDENT.match(keys[0]) or not _IDENT.match(table):
            return ""  # no such table on this seat, or not one plain key
        row = conn.execute(_select_ref(table, keys[0]), (job_id,)).fetchone()
    except sqlite3.OperationalError:
        return ""  # a lane not created on this seat has no jobs
    return str(row[0]) if row and row[0] else ""


def _in_thread(audit_db: str, request_db: str, jobs: set[tuple[str, str]], thread: str) -> set[tuple[str, str]]:
    """The jobs whose request email is in ``thread``."""
    audit = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
    try:
        refs = {job: _request_ref(audit, *job) for job in jobs}
    finally:
        audit.close()
    index = sqlite3.connect(f"file:{request_db}?mode=ro", uri=True, timeout=5.0)
    try:
        here = set()
        for job, ref in refs.items():
            row = index.execute(_THREAD_SQL, (ref, ref)).fetchone() if ref else None
            if row is not None and row[0] and str(row[0]) == thread:
                here.add(job)
    finally:
        index.close()
    return here


def unproven(audit_db: str | None, shas: list[str], thread: str, request_db: str | None = None) -> list[str]:
    """The shas no ``DELIVERY_PROVEN`` row of a job in ``thread`` (the answered
    email's conversation id) carries. Every sha when ``thread`` is unknown or a
    store cannot be read (fail closed)."""
    if not shas:
        return []
    if not audit_db or not thread:
        return list(shas)
    try:
        proofs = _proofs(audit_db, set(shas))
        jobs = {job for pairs in proofs.values() for job in pairs}
        here = _in_thread(audit_db, request_db or request_index_path(), jobs, thread) if jobs else set()
    except sqlite3.Error:
        return list(shas)
    return [s for s in shas if not (proofs.get(s, set()) & here)]


__all__ = ["MAX_FILED", "MAX_FILED_CHARS", "REQUEST_INDEX_ENV", "FiledRefused", "filed_of", "unproven"]
