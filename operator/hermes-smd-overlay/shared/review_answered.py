"""Whether a held files reply's request was answered another way before its
review ran out (2026-12-10).

THE DEFECT (A&P, fields only). A staff records request's reply was held for
SMD's review. Within the hour SMD answered the request by hand: a note job was
delivered in the same thread and the records job was stopped
(``stopped_by_smd``). The held reply's review then ran out a day later, the
seat wrote ``REPLY_HELD`` ``matter_files_review_expired``, and SMD was paged
"a reply did not go out" for a person who had had their answer for 23 hours.
The heartbeat's own "a later reply answered it" rule could not see it: that
rule compares a reply against the hold row's time, and an expiry row is
written when the wait runs out, after the answer.

So before the expiry pages, the sweeper asks this module whether the request
was answered, from records that already exist:

* :data:`STOPPED_HAND_ANSWER`: the request's records job ended
  ``stopped_by_smd`` and SMD answered it by hand: the stop's own words say so,
  or an answer was delivered in the thread;
* :data:`ANSWERED_IN_THREAD`: a reply went out in the request's thread after
  the reply was held: a ``REPLY_SENT`` row in reply to any email of the thread
  (one that told the person the Operator could not do it does not count), or
  any lane's job (a note, a drafting job, a records job, ...) whose request
  is an email of the thread and whose reply was marked sent.

Either closes the held reply quietly with ``REPLY_HELD``
:data:`ANSWERED_REASON`, which the heartbeat never counts as a shortfall, and
the code on the row's note and on the audit row.

READ-ONLY: the broker's audit db (its job ledgers and ``audit_log``) and the
agent's request index (which emails share a thread). "Could not look" is never
"answered": any error, or a missing file, answers ``""`` and the expiry pages
as before.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared import matter_file_review, request_index, review_job
from shared.reply_hold_reasons import MATTER_FILES_REVIEW_ANSWERED as ANSWERED_REASON

logger = logging.getLogger(__name__)

ANSWERED_IN_THREAD = "answered_in_thread"
STOPPED_HAND_ANSWER = "stopped_by_smd_hand_answer"
CODES = frozenset({ANSWERED_IN_THREAD, STOPPED_HAND_ANSWER})

#: A records lane row's session (``hermes-smd-reply.LANE_SESSION_PREFIX``).
_LANE_PREFIX = "records:"

#: SMD's own words at a stop that say the request WAS answered by hand
#: (``smd_stop``: ``stopped_by_smd: by <who>: <why>``). Past tense on purpose:
#: "stopped so we can finish it by hand" says a person still owes the answer,
#: and pages unless the thread shows one.
_HAND_ANSWER = re.compile(
    r"\b(?:answered|replied|sent|delivered)\b[^.;]{0,40}\bby hand\b"
    r"|\bhand[- ]?(?:answered|replied|sent|delivered)\b"
    r"|\banswered (?:it |them |her |him )?(?:by|with|in|through)\b",
    re.IGNORECASE,
)

#: Literal reads, one per ledger (no SQL is composed from input): every job
#: whose reply was marked sent, with the email it answers.
_SENT_SQL = {
    "casefile_jobs": "SELECT request_ref, reply_sent_at FROM casefile_jobs WHERE reply_sent_at IS NOT NULL",
    "demand_jobs": "SELECT request_ref, reply_sent_at FROM demand_jobs WHERE reply_sent_at IS NOT NULL",
    "drafting_jobs": "SELECT request_ref, reply_sent_at FROM drafting_jobs WHERE reply_sent_at IS NOT NULL",
    "litigation_jobs": "SELECT request_ref, reply_sent_at FROM litigation_jobs WHERE reply_sent_at IS NOT NULL",
    "medchron_jobs": "SELECT request_ref, reply_sent_at FROM medchron_jobs WHERE reply_sent_at IS NOT NULL",
    "negotiation_jobs": "SELECT request_ref, reply_sent_at FROM negotiation_jobs WHERE reply_sent_at IS NOT NULL",
    "note_jobs": "SELECT request_ref, reply_sent_at FROM note_jobs WHERE reply_sent_at IS NOT NULL",
    "records_jobs": "SELECT request_ref, reply_sent_at FROM records_jobs WHERE reply_sent_at IS NOT NULL",
}
_RECORDS_SQL = "SELECT job_id, request_ref, message_ref, state, reason FROM records_jobs"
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


def _records_jobs(
    conn: sqlite3.Connection, have: set[str], job_id: str, refs: set[str]
) -> list[tuple]:
    if "records_jobs" not in have:
        return []
    return [
        r
        for r in conn.execute(_RECORDS_SQL)
        if str(r[0]) == job_id or _bare(r[1]) in refs or _bare(r[2]) in refs
    ]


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
    (:data:`STOPPED_HAND_ANSWER`, :data:`ANSWERED_IN_THREAD`), or ``""``.
    Never raises: anything that cannot be read answers ``""``."""
    try:
        return _answered(row, path or review_job.audit_db(), requests_path)
    except Exception:  # noqa: BLE001 - could not look is never answered; the expiry pages
        logger.warning(
            "review_answered: could not read whether the request was answered", exc_info=True
        )
        return ""


def _answered(row: dict[str, Any], path: Path, requests_path: str | None) -> str:
    if not path.is_file():
        return ""
    since = _iso(row.get("created_at"))
    session = str(row.get("session_id") or "")
    job_id = session[len(_LANE_PREFIX) :] if session.startswith(_LANE_PREFIX) else ""
    seeds = {_bare(row.get("message_id"))}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        have = _tables(conn)
        jobs = _records_jobs(conn, have, job_id, _thread(seeds, requests_path))
        seeds |= {_bare(r[1]) for r in jobs} | {_bare(r[2]) for r in jobs}
        refs = _thread(seeds, requests_path)
        jobs = _records_jobs(conn, have, job_id, refs)
        in_thread = bool(since) and _answered_in(conn, have, refs, since)
    finally:
        conn.close()
    stopped = [r for r in jobs if r[3] == "failed" and str(r[4] or "").startswith("stopped_by_smd")]
    if stopped and (in_thread or any(_HAND_ANSWER.search(str(r[4] or "")) for r in stopped)):
        return STOPPED_HAND_ANSWER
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
    "STOPPED_HAND_ANSWER",
    "answered",
    "close",
]
