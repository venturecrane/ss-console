"""An operations request stays SMD's decision until it is decided (2026-12-12).

WHY. A firm person's ask that only SMD can decide (a change the Operator cannot
make, a spend past an allowance) is recorded as an ``ops_request`` row and
emailed to SMD once. Until 12-12 nothing else happened: an unanswered row
lapsed after seven days into a letter to the firm saying nobody at SMD had
answered. On ashton-price, of the three recorded since 11-12, the one letter
sent was false (the work had been delivered five days earlier, so the attorney
asked again), and another, answered by SMD's note nine minutes after it was
asked, had to be closed by hand to stop the same letter.

WHAT THIS DOES, on every establishment sweep (the broker runs one on each
establishment verb, and the seat's outcome sweeper calls one every 30 seconds)
and on each kind daemon's ``handed_sweep`` tick (which can read the mailbox),
so a request already open when this shipped is covered at its next check:

1. SMD'S NOTE CLOSES IT. An open request is closed quietly, as answered,
   through the store's existing quiet close (``close_ops_by_smd``: no letter,
   the firm already has its answer) when a note SMD sent after the ask answers
   it: a note in reply to the very email that asked (every sweep), or, where the
   mailbox can be read, a note in the same conversation. A note is SMD's own
   answer, written by a person at SMD; nothing else closes a request.

   A TASK DELIVERED IN ITS THREAD NEVER CLOSES ONE (both reviews of the first
   build, 12-12): a task delivered in its thread, or from its email, is as often
   the other half of a two-part email as the answer. Closing then would end an
   ask nobody decided, and block SMD's later "done" or "no". Such an ask stays on
   SMD's list, where one look decides it.

   THE DOCUMENT IT NAMES, DELIVERED, CLOSES IT (2026-12-13, ``ops_concern``). A
   request recorded with a kind of work and a matter number is about that document. When
   a task of that kind of work on that matter is delivered after the request was
   recorded, by any route, the request is closed quietly as delivered: no letter,
   nothing re-asked (one seat's open ask about a chronology outlived the
   chronology's delivery, and the firm was later told it had not been started).
   A request that names no kind of work and matter is never closed by a task.
2. UNDECIDED IS OWED. Every request still open has one ``smd_owed`` row of kind
   ``ops_request``, the path SMD's other owed decisions take: the audit row
   pages SMD once (the heartbeat's ``proof:smd_owed``), the two-hour reminder
   and the hourly triage list it until it is decided.
3. DECIDED CLOSES THE OWED ROW. When the request ends (SMD answered "done" or
   "no", it was closed by SMD, or step 1 closed it), every open owed row it has
   is closed.

The lapse letter is gone for this kind (``pending_rule_store.sweep`` no longer
lapses an ``ops_request`` row): an undecided ask is never ended by the clock.

One pass at a time per broker (:data:`_LOCK`; a pass that finds one running
returns at once): the broker is a threaded server and several daemons tick
together, so two passes must not both see a request with no owed row and both
page. An owed row is opened once per request, ever. Ids only on every row this writes (Law 15).
Never raises: a pass that cannot reconcile leaves the rows as they were, and the
next pass tries again.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from . import ops_concern, smd_owed
from core.recorder.ids import iso_utc as _iso_utc

logger = logging.getLogger(__name__)

KIND = smd_owed.KIND_OPS
#: Who the quiet close names: the broker, from SMD's note, not a person.
CLOSED_BY = "workspace-broker"

#: SMD's notes delivered at or after a time, with the email each answered. The
#: time is when the reply went (``reply_sent_at``), else when the note was made.
_NOTES_SINCE = (
    "SELECT id, request_ref FROM note_tasks WHERE state='delivered' AND COALESCE(reply_sent_at, created_at) >= ?"
)

#: (an email id as :func:`lookup_ref` forms it) -> the conversation ids the
#: mailbox holds it in, empty when it holds none. Raises when it cannot look.
Threads = Callable[[str], frozenset[str]]

_OPEN_OPS = (
    "SELECT proposal_id, origin_json, created_at, instructed_by, text, payload_json FROM pending_rules "
    "WHERE kind='ops_request' "
    "AND consumed_at IS NULL AND declined_at IS NULL AND lapse_notified_at IS NULL "
    "AND smd_closed_at IS NULL ORDER BY created_at"
)

#: A Graph message id's alphabet (``reply_binding._GRAPH_ID``); an RFC id has an '@'.
_GRAPH_ID = re.compile(r"^[A-Za-z0-9=_+/-]{16,512}$")
#: Conversation ids never change, so a found email is kept (bounded); an email
#: the mailbox did not hold is asked again after :data:`_MISS_SECONDS`.
_CACHE_MAX = 2000
_MISS_SECONDS = 600.0
_CACHE: dict[str, frozenset[str]] = {}
_MISSES: dict[str, float] = {}
_LOCK = threading.Lock()


def _norm(ref: Any) -> str:
    return str(ref or "").strip().strip("<>").strip()


def ask_refs(origin_json: Any) -> frozenset[str]:
    """Every id the row's stored origin anchor holds for the asking email, brackets dropped."""
    try:
        anchor = json.loads(origin_json) if isinstance(origin_json, str) and origin_json else {}
    except ValueError:
        return frozenset()
    if not isinstance(anchor, dict):
        return frozenset()
    found = {_norm(anchor.get(k)) for k in ("graph_message_id", "message_id", "internet_message_id")}
    return frozenset(found - {""})


def lookup_ref(ref: str) -> str:
    """One email id in the form the mailbox lookup reads, or "" for an id that
    names no email (a scheduled note's ``new:<key>``): an RFC Message-ID
    bracketed, a Graph id as it is."""
    ref = _norm(ref)
    if "@" in ref and " " not in ref:
        return f"<{ref}>"
    return ref if _GRAPH_ID.match(ref) else ""


def _iso(epoch: float) -> str:
    dt = datetime.fromtimestamp(float(epoch), UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def notes_since(conn: sqlite3.Connection, since_epoch: float) -> list[tuple[str, str]]:
    """``(note id, the email it answered)`` for every note SMD sent at or after the ask."""
    try:
        rows = conn.execute(_NOTES_SINCE, (_iso(since_epoch),)).fetchall()
    except sqlite3.OperationalError:  # no note kind on this seat: no note answered anything
        return []
    return [(str(r[0]), _norm(r[1])) for r in rows if r[1]]


def delivered_since(conn: sqlite3.Connection, payload_json: Any, since_epoch: float) -> str:
    """``"<kind> job <id>"`` when the request names a kind of work and a matter and a task of
    that kind of work on that matter was delivered at or after the ask, else ""."""
    try:
        payload = json.loads(payload_json) if isinstance(payload_json, str) and payload_json else {}
    except ValueError:
        return ""
    concern = ops_concern.parse(payload) if isinstance(payload, dict) else {}
    work_kind, matter = concern.get(ops_concern.WORK_KIND), concern.get(ops_concern.MATTER)
    if not (work_kind and matter):
        return ""
    tasks = ops_concern.delivered_tasks(conn, work_kind, matter, since=_iso(since_epoch))
    return f"{work_kind} job {tasks[-1]['task_id']}" if tasks else ""


def answered_by(
    refs: frozenset[str],
    notes: list[tuple[str, str]],
    threads: Threads | None,
    cache: dict[str, frozenset[str]] | None = None,
) -> str:
    """``"note <id>"`` for the first note that answers the ask, or "".

    A note to the asking email always answers it. With ``threads``, so does a
    note in one of the asking email's conversations. A lookup that fails for one
    email is skipped (that email cannot be placed this pass), never the pass."""
    for note_id, ref in notes:
        if ref in refs:
            return f"note {note_id}"
    if threads is None or not notes:
        return ""
    memo = _CACHE if cache is None else cache
    ask_threads: frozenset[str] = frozenset()
    for ref in sorted(refs):
        ask_threads |= _threads(ref, threads, memo)
    if not ask_threads:
        return ""
    for note_id, ref in notes:
        if _threads(ref, threads, memo) & ask_threads:
            return f"note {note_id}"
    return ""


def _threads(ref: str, threads: Threads, cache: dict[str, frozenset[str]]) -> frozenset[str]:
    if ref in cache:
        return cache[ref]
    wanted = lookup_ref(ref)
    if not wanted or time.monotonic() < _MISSES.get(ref, float("-inf")):
        return frozenset()
    try:
        found = frozenset(threads(wanted))
    except Exception:  # noqa: BLE001 - this email cannot be placed now; the next pass asks again
        logger.warning("ops_owed: the thread of one email could not be read", exc_info=True)
        return frozenset()
    if found:
        if len(cache) >= _CACHE_MAX:
            cache.pop(next(iter(cache)))
        cache[ref] = found
    else:
        if len(_MISSES) >= _CACHE_MAX:
            _MISSES.pop(next(iter(_MISSES)))
        _MISSES[ref] = time.monotonic() + _MISS_SECONDS
    return found


def detail(proposal_id: str, asked_by: str = "", ask: str = "") -> str:
    """The owed row's line for SMD, judged on a phone: who asked and what they
    asked SMD to decide, in the words the Operator recorded (which name the
    matter when the person did), and the tag the card carries. Read only by
    SMD's triage; the audit row carries :func:`alert_detail` instead."""
    who = " ".join(str(asked_by or "").split()) or "a firm person"
    words = " ".join(str(ask or "").split())
    head = f"[ops {proposal_id}] {who} asked SMD to decide: "
    room = smd_owed.DETAIL_MAX - len(head) - 2
    if len(words) > room:
        words = words[: max(room - 3, 0)].rstrip() + "..."
    return f'{head}"{words}"' if words else f"{head}(no words recorded)"


def alert_detail(proposal_id: str) -> str:
    """The audit row's line: the tag only, never the firm's words (Law 15)."""
    return f"[ops {proposal_id}] a firm person's request only SMD can decide; nobody has decided it"


def reconcile(
    db_path: str | None,
    append: Callable[[dict[str, Any]], Any] | None,
    close: Callable[[str, str, str], bool],
    threads: Threads | None = None,
    wait: float = 0.0,
) -> dict[str, int]:
    """One pass of steps 1 to 3, one pass at a time. ``close(proposal_id,
    closed_by, reason)`` is the store's quiet close; ``threads`` the mailbox's
    conversation lookup, or None; ``wait`` how long to wait for a running pass
    (the ask's own step waits, so its owed row exists before the reply is
    audited). Returns the counts it changed. Never raises."""
    counts = {"answered": 0, "delivered": 0, "owed": 0, "owed_closed": 0}
    if not db_path:
        return counts
    # A pass already running (a kind tick reading the mailbox) does this pass's
    # work: a sweep returns at once rather than holding up the verb that ran it.
    if not (_LOCK.acquire(timeout=wait) if wait > 0 else _LOCK.acquire(blocking=False)):
        return counts
    try:
        _pass(db_path, append, close, threads, counts)
    except Exception:  # noqa: BLE001 - never fails the verb or the tick that ran it; the next pass retries
        logger.warning("ops_owed: the operations requests could not be reconciled", exc_info=True)
    finally:
        _LOCK.release()
    return counts


def _pass(
    db_path: str,
    append: Callable[[dict[str, Any]], Any] | None,
    close: Callable[[str, str, str], bool],
    threads: Threads | None,
    counts: dict[str, int],
) -> None:
    conn = smd_owed._connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "pending_rules" not in tables:
            return
        found = conn.execute(_OPEN_OPS).fetchall()
        open_rows = [(str(r[0]), ask_refs(r[1]), float(r[2])) for r in found]
        asks = {str(r[0]): (str(r[3] or ""), str(r[4] or "")) for r in found}
        notes = {pid: notes_since(conn, at) for pid, _refs, at in open_rows}
        delivered = {str(r[0]): delivered_since(conn, r[5], float(r[2])) for r in found}
        withdrawn = {
            str(r[0])
            for r in conn.execute(
                "SELECT proposal_id FROM pending_rules WHERE kind='ops_request' AND consumed_at IS NULL "
                "AND declined_at IS NULL AND smd_closed_at IS NULL AND lapsed_at IS NOT NULL"
            )
        }
        owed_rows = conn.execute("SELECT id, envelope_json, closed_at FROM smd_owed WHERE kind=?", (KIND,)).fetchall()
    finally:
        conn.close()
    ever_owed = {_proposal(r[1]) for r in owed_rows}
    open_owed: dict[str, list[str]] = {}
    for r in owed_rows:
        if r[2] is None:
            open_owed.setdefault(_proposal(r[1]), []).append(str(r[0]))
    still_open: dict[str, frozenset[str]] = {}
    for pid, refs, _at in open_rows:
        why = answered_by(refs, notes[pid], threads)
        if why and close(pid, CLOSED_BY, f"answered by SMD's {why}"):
            counts["answered"] += 1
            continue
        if delivered[pid] and close(pid, CLOSED_BY, f"delivered by {delivered[pid]}"):
            counts["delivered"] += 1
            continue
        still_open[pid] = refs
    for pid, refs in still_open.items():
        # Once per request: an owed row SMD closed by hand is not opened again.
        if pid in ever_owed:
            continue
        rfc, graph_id = (next((r for r in sorted(refs) if ("@" in r) is wanted), "") for wanted in (True, False))
        line, told = detail(pid, *asks[pid]), alert_detail(pid)
        fields: dict[str, Any] = {"envelope": {"proposal_id": pid}, "request_graph_id": graph_id}
        if smd_owed.record(db_path, append, KIND, rfc or graph_id, line, alert_detail=told, **fields):
            counts["owed"] += 1
    # A request withdrawn because its card never left the seat stays owed: SMD
    # never saw it, and the person was told the Operator would look into it.
    ended = [
        owed_id for pid, ids in open_owed.items() if pid not in still_open and pid not in withdrawn for owed_id in ids
    ]
    if ended:
        counts["owed_closed"] = _close_owed(db_path, ended)


def _proposal(envelope_json: Any) -> str:
    try:
        found = json.loads(envelope_json or "{}")
    except ValueError:
        return ""
    return str(found.get("proposal_id") or "") if isinstance(found, dict) else ""


def _close_owed(db_path: str, owed_ids: list[str]) -> int:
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


__all__ = [
    "CLOSED_BY",
    "KIND",
    "alert_detail",
    "answered_by",
    "ask_refs",
    "delivered_since",
    "detail",
    "lookup_ref",
    "notes_since",
    "reconcile",
]
