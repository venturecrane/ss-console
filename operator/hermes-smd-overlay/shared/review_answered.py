"""Whether a held files reply's request was answered another way before its
review ran out (2026-12-10).

THE DEFECT (A&P, fields only). A staff records request's reply was held for
SMD's review. Within the hour SMD answered the request by hand: a note job was
delivered in the same thread. The held reply's review then ran out a day later, the
seat wrote ``REPLY_HELD`` ``matter_files_review_expired``, and SMD was paged
"a reply did not go out" for a person who had had their answer for 23 hours.
The heartbeat's own "a later reply answered it" rule could not see it: that
rule compares a reply against the hold row's time, and an expiry row is
written when the wait runs out, after the answer.

So before the expiry pages, the sweeper asks this module whether the request
was answered, from records that already exist:

* :data:`ANSWERED_IN_THREAD`: a reply went out in the request's thread after
  the reply was held: a ``REPLY_SENT`` row in reply to any email of the thread
  (one that told the person the Operator could not do it does not count), or
  any lane's job (a note, a drafting job, ...) whose request
  is an email of the thread and whose reply was marked sent, except the note that
  only says the request is still being worked on (:data:`NOTE_IS_ANSWER`).

It closes the held reply quietly with ``REPLY_HELD``
:data:`ANSWERED_REASON`, which the heartbeat never counts as a shortfall, and
the code on the row's note and on the audit row.

READ-ONLY: the broker's audit db (its job ledgers and ``audit_log``) and the
agent's request index (which emails share a thread). "Could not look" is never
"answered": any error, or a missing file, answers ``""`` and the expiry pages
as before.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared import matter_file_review, request_index, review_task
from shared.reply_hold_reasons import MATTER_FILES_REVIEW_ANSWERED as ANSWERED_REASON

logger = logging.getLogger(__name__)

ANSWERED_IN_THREAD = "answered_in_thread"
CODES = frozenset({ANSWERED_IN_THREAD})

#: The broker's ``note_ledger.NOTE_IS_ANSWER``, word for word (``test_review_answered``
#: holds the two together): a note that only says the request is still being worked on
#: is no answer.
NOTE_IS_ANSWER = "recorded_by != 'stuck-word'"

#: Literal reads, one per ledger (no SQL is composed from input): every job
#: whose reply was marked sent, with the email it answers.
_SENT_SQL = {
    "demand_tasks": "SELECT request_ref, reply_sent_at FROM demand_tasks WHERE reply_sent_at IS NOT NULL",
    "drafting_tasks": "SELECT request_ref, reply_sent_at FROM drafting_tasks WHERE reply_sent_at IS NOT NULL",
    "litigation_tasks": "SELECT request_ref, reply_sent_at FROM litigation_tasks WHERE reply_sent_at IS NOT NULL",
    "medchron_tasks": "SELECT request_ref, reply_sent_at FROM medchron_tasks WHERE reply_sent_at IS NOT NULL",
    "negotiation_tasks": "SELECT request_ref, reply_sent_at FROM negotiation_tasks WHERE reply_sent_at IS NOT NULL",
    "note_tasks": "SELECT request_ref, reply_sent_at FROM note_tasks WHERE reply_sent_at IS NOT NULL"
    f" AND {NOTE_IS_ANSWER}",
}
_REPLIES_SQL = (
    "SELECT ts, json_extract(metadata,'$.in_reply_to'), json_extract(metadata,'$.could_not')"
    " FROM audit_log WHERE action_type = 'REPLY_SENT'"
)


def _bare(value: object) -> str:
    return str(value or "").strip().strip("<>")


def _iso(epoch: object) -> str:
    try:
        return datetime.fromtimestamp(float(epoch or 0), tz=timezone.utc).isoformat()[:19]
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _thread(seeds: set[str], requests_path: str | None) -> set[str]:
    """Every id (bare) of every indexed email in the threads of ``seeds``."""
    ids = {s for s in seeds if s}
    threads: set[str] = set()
    for seed in list(ids):
        own = request_index.read_request(seed, seed, path=requests_path)
        if own:
            ids.update(_bare(own.get(k)) for k in ("vendor_message_id", "internet_message_id"))
            if own.get("thread_ref"):
                threads.add(str(own["thread_ref"]))
    target = requests_path or request_index.db_path()
    for thread in threads:
        for row in request_index._read_rows(  # noqa: SLF001 - the index's own read contract
            target, ("vendor_message_id", "internet_message_id"), "thread_ref = ?", (thread,)
        ):
            ids.update(_bare(v) for v in row.values() if v)
    return {i for i in ids if i}


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _answered_in(conn: sqlite3.Connection, have: set[str], refs: set[str], since: str) -> bool:
    """A reply went out in the thread at or after ``since``."""
    if "audit_log" in have:
        for ts, in_reply_to, could_not in conn.execute(_REPLIES_SQL):
            if could_not or _bare(in_reply_to) not in refs:
                continue
            if str(ts or "")[:19] >= since:
                return True
    for table, sql in _SENT_SQL.items():
        if table not in have:
            continue  # that lane is not on this seat
        try:
            rows = conn.execute(sql).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such column" in str(exc):
                continue  # a ledger older than its reply mark
            raise
        if any(_bare(ref) in refs and str(at or "")[:19] >= since for ref, at in rows):
            return True
    return False


def answered(
    row: dict[str, Any], *, path: Path | None = None, requests_path: str | None = None
) -> str:
    """The code that says a held reply's request was answered another way
    (:data:`ANSWERED_IN_THREAD`), or ``""``.
    Never raises: anything that cannot be read answers ``""``."""
    try:
        return _answered(row, path or review_task.audit_db(), requests_path)
    except Exception:  # noqa: BLE001 - could not look is never answered; the expiry pages
        logger.warning(
            "review_answered: could not read whether the request was answered", exc_info=True
        )
        return ""


def _answered(row: dict[str, Any], path: Path, requests_path: str | None) -> str:
    if not path.is_file():
        return ""
    since = _iso(row.get("created_at"))
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        have = _tables(conn)
        refs = _thread({_bare(row.get("message_id"))}, requests_path)
        in_thread = bool(since) and _answered_in(conn, have, refs, since)
    finally:
        conn.close()
    return ANSWERED_IN_THREAD if in_thread else ""


def close(row: dict[str, Any], word: str | None) -> dict[str, str]:
    """Finish a claimed row leaving review closed (SMD's reject, or the wait
    ran out) and return its ``REPLY_HELD`` reason fields. A reject keeps the
    cause SMD named. An expiry whose request was answered another way keeps
    the code as its note and rides as :data:`ANSWERED_REASON`, which never
    pages. Raises only what the row's status write raises (its claim dropped)."""
    status = matter_file_review.closed_status(word)
    code = answered(row) if status == matter_file_review.STATUS_EXPIRED else ""
    why = matter_file_review.finish_claimed(row, status, note=code)
    return {
        "reason": ANSWERED_REASON if code else f"matter_files_review_{status}",
        **({"answered_by": code} if code else {}),
        **({"reject_reason": why} if why else {}),
    }


__all__ = [
    "ANSWERED_IN_THREAD",
    "ANSWERED_REASON",
    "CODES",
    "NOTE_IS_ANSWER",
    "answered",
    "close",
]
