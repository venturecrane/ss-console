"""An operations request stays SMD's decision until it is decided (2026-12-12).

WHY. A firm person's ask that only SMD can decide (a change the Operator cannot
make, a spend past an allowance) is recorded as an ``ops_request`` row and
emailed to SMD once. Until 12-12 nothing else happened: an unanswered row
lapsed after seven days into a letter to the firm saying nobody at SMD had
answered. On ashton-price every real request since 11-12 ended that way or was
closed by hand, and the one letter sent was false: the work the firm asked for
had been delivered five days earlier, so the attorney asked again.

WHAT THIS DOES, on every establishment sweep (the broker runs one on each
establishment verb, and the seat's outcome sweeper calls one every 30 seconds)
and on each lane daemon's ``handover_sweep`` tick (which can read the mailbox),
so a request already open when this shipped is covered at its next check:

1. ANSWERED IS CLOSED. An open request is closed quietly, as answered, through
   the store's existing quiet close (``close_ops_by_smd``: no letter, the firm
   already has its answer) when a record delivered at or after the ask answers
   it: one started from the very email that asked (a note SMD sent in reply to
   it), or, where the mailbox can be read, one whose request email is in the
   same conversation (the ask was a follow-up in the thread of the work it was
   about). A job records its email as a Graph id or an RFC Message-ID; both
   are looked up (:func:`lookup_ref`).
2. UNDECIDED IS OWED. Every request still open has one open ``smd_owed`` row of
   kind ``ops_request``, the path SMD's other owed decisions take: the audit row
   pages SMD once (the heartbeat's ``proof:smd_owed``), and the hourly triage
   lists it with no lookback until it is decided.
3. DECIDED CLOSES THE OWED ROW. When the request ends (SMD answered "done" or
   "no", it was closed by SMD, or step 1 closed it), its owed row is closed.

The lapse letter is gone for this kind (``pending_rule_store.sweep`` no longer
lapses an ``ops_request`` row): an undecided ask is never ended by the clock.

Ids only on every row this writes (Law 15). Never raises: a pass that cannot
reconcile leaves the rows as they were, and the next pass tries again.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from . import smd_owed
from .audit_ledger import _iso_utc

logger = logging.getLogger(__name__)

KIND = smd_owed.KIND_OPS
#: Who the quiet close names: the broker, from a delivered record, not a person.
CLOSED_BY = "workspace-broker"

#: Each lane table whose delivered row answers a request: ``(table, id column,
#: the time it was delivered)``. A table the seat does not have delivered nothing.
LANES: tuple[tuple[str, str, str], ...] = (
    ("note_jobs", "id", "COALESCE(reply_sent_at, created_at)"),
    ("drafting_jobs", "id", "updated_at"),
    ("medchron_jobs", "id", "updated_at"),
    ("demand_jobs", "id", "updated_at"),
    ("litigation_jobs", "id", "updated_at"),
    ("records_jobs", "job_id", "updated_at"),
)
#: One query per table, built from the literal names above only (a table name
#: cannot be a bound parameter). ``records_jobs`` also keeps the reply email it
#: answered (``message_ref``), so both of its ids are read.
_DELIVERED_SINCE = {
    table: (
        f"SELECT {key}, request_ref{', message_ref' if table == 'records_jobs' else ''} "  # noqa: S608 - table and column names are the literal LANES above; the time is bound
        f"FROM {table} WHERE state='delivered' AND {at} >= ?"
    )
    for table, key, at in LANES
}

#: (an email id as :func:`lookup_ref` forms it) -> the conversation ids the
#: mailbox holds it in, empty when it holds none. Raises when it cannot look.
Threads = Callable[[str], frozenset[str]]

_OPEN_OPS = (
    "SELECT proposal_id, origin_json, created_at FROM pending_rules WHERE kind='ops_request' "
    "AND consumed_at IS NULL AND declined_at IS NULL AND lapse_notified_at IS NULL "
    "AND smd_closed_at IS NULL ORDER BY created_at"
)

#: Conversation ids never change, so a looked-up email is kept (bounded).
_CACHE_MAX = 2000
_CACHE: dict[str, frozenset[str]] = {}


def request_ref(origin_json: Any) -> str:
    """The request email's id from a row's stored origin anchor, or ""."""
    try:
        anchor = json.loads(origin_json) if isinstance(origin_json, str) and origin_json else {}
    except ValueError:
        return ""
    if not isinstance(anchor, dict):
        return ""
    return str(anchor.get("graph_message_id") or anchor.get("message_id") or "").strip()


def lookup_ref(ref: str) -> str:
    """One email id in the form the mailbox lookup reads: an RFC Message-ID
    (it has an '@') bracketed, a Graph id as it is."""
    ref = str(ref or "").strip()
    return f"<{ref.strip('<>')}>" if "@" in ref else ref


def _iso(epoch: float) -> str:
    dt = datetime.fromtimestamp(float(epoch), UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def delivered_since(conn: sqlite3.Connection, since_epoch: float) -> list[tuple[str, tuple[str, ...]]]:
    """``("<table> <id>", (its email ids))`` for every record delivered at or
    after ``since_epoch`` (the ask's own recording)."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    since = _iso(since_epoch)
    found: list[tuple[str, tuple[str, ...]]] = []
    for table, sql in _DELIVERED_SINCE.items():
        if table not in tables:
            continue
        try:
            rows = conn.execute(sql, (since,)).fetchall()
        except sqlite3.OperationalError:  # an older table without a column: nothing we can link
            continue
        found += [(f"{table} {r[0]}", tuple(str(v) for v in tuple(r)[1:] if v)) for r in rows]
    return found


def answered_by(
    ask_ref: str,
    candidates: list[tuple[str, tuple[str, ...]]],
    threads: Threads | None,
    cache: dict[str, frozenset[str]] | None = None,
) -> str:
    """The first delivered record that answers the ask, or "".

    The same email always answers it. With ``threads``, so does a record whose
    email is in one of the ask's conversations. Raises when the mailbox cannot
    be read (the caller keeps the ask open and tries again)."""
    if not ask_ref:
        return ""
    for name, refs in candidates:
        if ask_ref in refs:
            return name
    if threads is None or not candidates:
        return ""
    memo = _CACHE if cache is None else cache
    ask_threads = _threads(ask_ref, threads, memo)
    if not ask_threads:
        return ""
    for name, refs in candidates:
        if any(_threads(ref, threads, memo) & ask_threads for ref in refs):
            return name
    return ""


def _threads(ref: str, threads: Threads, cache: dict[str, frozenset[str]]) -> frozenset[str]:
    if ref in cache:
        return cache[ref]
    found = frozenset(threads(lookup_ref(ref)))  # raises when it cannot look: nothing kept
    if found:  # an email the mailbox does not hold yet is looked up again next time
        if len(cache) >= _CACHE_MAX:
            cache.pop(next(iter(cache)))
        cache[ref] = found
    return found


def detail(proposal_id: str) -> str:
    return f"[ops {proposal_id}] a firm person's request only SMD can decide; nobody has decided it"


def reconcile(
    db_path: str | None,
    append: Callable[[dict[str, Any]], Any] | None,
    close: Callable[[str, str, str], bool],
    threads: Threads | None = None,
) -> dict[str, int]:
    """One pass of steps 1 to 3. ``close(proposal_id, closed_by, reason)`` is the
    store's quiet close; ``threads`` the mailbox's conversation lookup, or None.
    Returns the counts it changed. Never raises."""
    counts = {"answered": 0, "owed": 0, "owed_closed": 0}
    if not db_path:
        return counts
    try:
        conn = smd_owed._connect(db_path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "pending_rules" not in tables:
                return counts
            open_rows = [(str(r[0]), request_ref(r[1]), float(r[2])) for r in conn.execute(_OPEN_OPS).fetchall()]
            candidates = {pid: delivered_since(conn, at) for pid, _ref, at in open_rows}
            owed = {
                _proposal(r[1]): str(r[0])
                for r in conn.execute(
                    "SELECT id, envelope_json FROM smd_owed WHERE kind=? AND closed_at IS NULL", (KIND,)
                ).fetchall()
            }
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("ops_owed: the open operations requests could not be read", exc_info=True)
        return counts
    still_open: dict[str, str] = {}
    for pid, ref, _at in open_rows:
        try:
            why = answered_by(ref, candidates[pid], threads)
        except Exception:  # noqa: BLE001 - the mailbox could not be read: still open, tried again
            logger.warning("ops_owed: the thread of [ops %s] could not be read", pid, exc_info=True)
            why = ""
        if why and close(pid, CLOSED_BY, f"answered by {why}"):
            counts["answered"] += 1
            continue
        still_open[pid] = ref
    for pid, ref in still_open.items():
        if pid not in owed and smd_owed.record(db_path, append, KIND, ref, detail(pid), envelope={"proposal_id": pid}):
            counts["owed"] += 1
    ended = [owed_id for pid, owed_id in owed.items() if pid not in still_open]
    if ended:
        counts["owed_closed"] = _close_owed(db_path, ended)
    return counts


def _proposal(envelope_json: Any) -> str:
    try:
        found = json.loads(envelope_json or "{}")
    except ValueError:
        return ""
    return str(found.get("proposal_id") or "") if isinstance(found, dict) else ""


def _close_owed(db_path: str, owed_ids: list[str]) -> int:
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                return sum(
                    conn.execute(
                        "UPDATE smd_owed SET closed_at=?, closed_why=? WHERE id=? AND closed_at IS NULL",
                        (_iso_utc(), "the operations request ended", owed_id),
                    ).rowcount
                    for owed_id in owed_ids
                )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("ops_owed: an ended request's owed row could not be closed", exc_info=True)
        return 0


__all__ = [
    "CLOSED_BY",
    "KIND",
    "LANES",
    "answered_by",
    "delivered_since",
    "detail",
    "lookup_ref",
    "reconcile",
    "request_ref",
]
