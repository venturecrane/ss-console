"""The matters a records request's thread is bound to: what the Operator already sent in it, read from the
seat's own stores, never from any text.

WHY (the $0 proof, 2026-12-10). An attorney replied to the Operator's own email about a matter, and the
matter number was only in the quoted Operator message. The seat cuts quoted history (a quote is never the
request's own words), so the request named no matter, and the reply would have told him so, in a thread
where the Operator had itself written on that matter.

A reply on a thread the Operator wrote in carries that thread's matter. :func:`matters` reads, read only:

* the request's THREAD: its conversation in the request index (``requests.thread_ref``, the provider's
  conversation id, the same for every message in one thread), else the one the broker read at submit and
  kept on the records job (``records_jobs.delivery_json.conversation_id``);
* the EARLIER requests in that thread (the index), and which of them the Operator answered in the thread (a
  reply sent to it, ``replies.in_reply_to``, or its first reply's opening, ``requests.opening_at``);
* each lane job on one of those requests and its matter (the lane ledgers in the audit db). A job binds its
  matter when the Operator wrote in the thread about it: it was delivered, or its request was answered.

Never read: the request's quoted text, a forwarded message (a forward opens a thread of its own, which no
Operator message is in), the request's own job, or a matter a model passed. Two or more matters bound is
ambiguous: the caller holds (``matter.from_thread``), never guesses. A store file that is not on this seat,
or a table or column an older file lacks, binds nothing; a store that is there and cannot be read raises
(could not look is never "no matter").
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

from .. import seat_layout

# The seat's two stores and the env that points at them, named once.
REQUEST_INDEX_ENV = "SMD_REQUEST_INDEX_DB_PATH"
DEFAULT_REQUEST_INDEX = seat_layout.REQUESTS_DB
AUDIT_DB_ENV = "SMD_AUDIT_DB_PATH"
DEFAULT_AUDIT_DB = seat_layout.AUDIT_DB

#: Each lane whose job is about one matter (``thread_recent._DELIVERING``): the columns its read needs, and
#: the read, one whole literal query per lane (no SQL is composed): the request refs, the state, the matter,
#: and, for a records job, the thread the broker read at submit.
LANES: dict[str, tuple[frozenset[str], str]] = {
    "drafting_jobs": (
        frozenset({"request_ref", "state", "matter_number"}),
        "SELECT request_ref, state, matter_number, '', '' FROM drafting_jobs "
        "WHERE matter_number IS NOT NULL AND matter_number != ''",
    ),
    "demand_jobs": (
        frozenset({"request_ref", "state", "matter_number"}),
        "SELECT request_ref, state, matter_number, '', '' FROM demand_jobs "
        "WHERE matter_number IS NOT NULL AND matter_number != ''",
    ),
    "medchron_jobs": (
        frozenset({"request_ref", "state", "matter_number"}),
        "SELECT request_ref, state, matter_number, '', '' FROM medchron_jobs "
        "WHERE matter_number IS NOT NULL AND matter_number != ''",
    ),
    "records_jobs": (
        frozenset({"request_ref", "state", "matter_id", "message_ref", "delivery_json"}),
        "SELECT request_ref, state, matter_id, message_ref, delivery_json FROM records_jobs "
        "WHERE matter_id IS NOT NULL AND matter_id != ''",
    ),
}
#: A table's column names, the table named as a parameter.
_COLUMNS_SQL = "SELECT name FROM pragma_table_info(?)"
#: The thread the broker read at submit for the request's own records job (it may name no matter).
_OWN_THREAD_SQL = (
    "SELECT delivery_json FROM records_jobs WHERE (message_ref = ? OR request_ref = ?) AND delivery_json IS NOT NULL"
)
_TABLES_SQL = "SELECT name FROM sqlite_master WHERE type='table'"
#: The index's requests with a thread, and whether the Operator answered each in the thread: with the
#: ``replies`` table (every reply sent, 2026-10-26), and without it (an older file).
_INDEX_SQL = (
    "SELECT vendor_message_id, internet_message_id, thread_ref, opening_at IS NOT NULL OR EXISTS "
    "(SELECT 1 FROM replies p WHERE p.in_reply_to = r.vendor_message_id) "
    "FROM requests r WHERE thread_ref IS NOT NULL AND thread_ref != ''"
)
_INDEX_OLD_SQL = (
    "SELECT vendor_message_id, internet_message_id, thread_ref, opening_at IS NOT NULL "
    "FROM requests WHERE thread_ref IS NOT NULL AND thread_ref != ''"
)
_OWN_THREAD_NEEDS = frozenset({"message_ref", "request_ref", "delivery_json"})
_INDEX_NEEDS = frozenset({"vendor_message_id", "internet_message_id", "thread_ref", "opening_at"})


def _open(path: str) -> sqlite3.Connection | None:
    if not path or not os.path.isfile(path):
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(r[0]) for r in conn.execute(_COLUMNS_SQL, (table,)).fetchall()}


def _delivery_thread(raw: Any) -> str:
    try:
        doc = json.loads(raw or "{}")
    except ValueError:
        return ""
    return str(doc.get("conversation_id") or "") if isinstance(doc, dict) else ""


class _Index:
    """The request index: each request's thread, and whether the Operator answered it."""

    def __init__(self, path: str) -> None:
        self.rows: list[tuple[str, str, str, bool]] = []  # (graph id, rfc id, thread, answered)
        conn = _open(path)
        if conn is None:
            return
        try:
            if not _INDEX_NEEDS <= _columns(conn, "requests"):
                return  # a file from before the thread was kept: it binds nothing
            if "in_reply_to" in _columns(conn, "replies"):
                found = conn.execute(_INDEX_SQL).fetchall()
            else:
                found = conn.execute(_INDEX_OLD_SQL).fetchall()
            self.rows = [(str(a or ""), str(b or ""), str(c or ""), bool(d)) for a, b, c, d in found]
        finally:
            conn.close()

    def threads_of(self, own: set[str]) -> set[str]:
        return {t for g, r, t, _a in self.rows if g in own or (r and r in own)}


def _lane_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every lane job with a matter: its request refs, its state, its matter and (records) its thread."""
    tables = {str(r[0]) for r in conn.execute(_TABLES_SQL)}
    out: list[dict[str, Any]] = []
    for table, (needs, sql) in LANES.items():
        if table not in tables or not needs <= _columns(conn, table):
            continue  # a lane this seat never ran, or an older table: it binds nothing
        for ref, state, matter, message_ref, delivery in conn.execute(sql):
            out.append({
                "refs": {str(ref or ""), str(message_ref or "")} - {""}, "state": str(state or ""),
                "matter": " ".join(str(matter).split()), "thread": _delivery_thread(delivery),
            })  # fmt: skip
    return out


def matters(env: dict[str, Any]) -> list[str]:
    """The distinct matters (as the ledgers hold them: a number, or a matter id) that the Operator wrote
    about in this request's thread, before this request. ``[]`` when the thread binds none."""
    own = {str(env.get("message_ref") or ""), str(env.get("internet_message_id") or "")} - {""}
    if not own:
        return []
    index = _Index(os.environ.get(REQUEST_INDEX_ENV) or DEFAULT_REQUEST_INDEX)
    conn = _open(os.environ.get(AUDIT_DB_ENV) or DEFAULT_AUDIT_DB)
    jobs: list[dict[str, Any]] = []
    threads = index.threads_of(own)
    if conn is not None:
        try:
            jobs = _lane_rows(conn)
            if not threads and _OWN_THREAD_NEEDS <= _columns(conn, "records_jobs"):
                for ref in own:
                    found = conn.execute(_OWN_THREAD_SQL, (ref, ref)).fetchall()
                    threads |= {t for t in (_delivery_thread(r[0]) for r in found) if t}
        finally:
            conn.close()
    if not threads:
        return []
    earlier = {
        ref: answered for g, r, t, answered in index.rows if t in threads for ref in (g, r) if ref and ref not in own
    }
    bound: dict[str, None] = {}
    for j in jobs:
        if j["refs"] & own:
            continue  # the request's own job: what it names is the request's question, not the thread's answer
        in_thread = bool(j["refs"] & set(earlier)) or (j["thread"] in threads)
        wrote = j["state"] == "delivered" or any(earlier.get(ref) for ref in j["refs"])
        if in_thread and wrote:
            bound[j["matter"]] = None
    return list(bound)


__all__ = ["AUDIT_DB_ENV", "LANES", "REQUEST_INDEX_ENV", "matters"]
