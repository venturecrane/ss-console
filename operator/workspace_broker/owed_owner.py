"""Nothing sits and nothing is dropped (review of #4658, from the client seat): every open owed row has an owner,
and a row its own request has since been answered for is closed. Run by the seat's clock (``handover.sweep``).

ONE OWNER FOR EVERY ROW (:func:`adopt`). An owed row took an owner only when its stop was on the hand-over's
allow-list; any other (an unlisted stop, a row from before its stop was listed) sat with no taker, no job and no
reply. Now every open row with no taker, past the unclaimed clock, takes one whatever its kind or code: one the
firm's workspace may take (its listed reason, else ``unfamiliar_request``, each only when the seat's switch has it
on) goes where the one setting says (:func:`default_target`: the hand-work path by default, an inbox task for the
hand process and a page; the automatic hand-over when the seat lists it). SMD, paged, has the named exceptions
(``handover.NOT_HANDED_OVER``: a person's stop or discard, a review hold, a declined spend), a reason the switch
has off, a row with no request email, and an email that already has its one hand-over row. SMD's own tasks (``smd_owed.INTERNAL_KINDS``) and the operations requests,
which close by their own rule, are not owed to the firm and are left as they are.

ONE RULE CLOSES AN ANSWERED ROW (:func:`close_answered`). An open row is closed when its own request email has,
after the row opened, a proven later answer: a delivered job of a lane, or a sent note, for that email (the
lanes' ``reply_sent_at``, set at their first proven send), or a second reply this mailbox sent to it
(``REPLY_SENT``; the first is the acknowledgment the row was recorded with). Ids and codes only (Law 15).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from . import handover

#: How long a row with no taker may wait before it is given one: the hand-over's own unclaimed clock.
UNCLAIMED_AFTER = timedelta(minutes=60)
#: The kinds left as they are: SMD's own tasks and the operations requests (they close by their own rule).
NOT_OWED_TO_THE_FIRM = frozenset({"ops_request"})
#: Each lane's proven answer to one request email after a moment, one literal statement per table.
ANSWERED_SQL: dict[str, str] = {
    "drafting_jobs": "SELECT 1 FROM drafting_jobs WHERE request_ref = ? AND state = 'delivered' AND reply_sent_at > ?",
    "demand_jobs": "SELECT 1 FROM demand_jobs WHERE request_ref = ? AND state = 'delivered' AND reply_sent_at > ?",
    "medchron_jobs": "SELECT 1 FROM medchron_jobs WHERE request_ref = ? AND state = 'delivered' AND reply_sent_at > ?",
    "records_jobs": "SELECT 1 FROM records_jobs WHERE request_ref = ? AND state = 'delivered' AND reply_sent_at > ?",
    "note_jobs": "SELECT 1 FROM note_jobs WHERE request_ref = ? AND reply_sent_at > ?",
}
REPLIES_SQL = (
    "SELECT COUNT(*) FROM audit_log WHERE action_type = 'REPLY_SENT' AND ts >= ? "
    "AND json_extract(metadata, '$.in_reply_to') IN (?, ?)"
)
_OPEN_SQL = (
    "SELECT id, created_at, kind, request_ref, request_graph_id, refusal_code, taker, reason FROM smd_owed "
    "WHERE closed_at IS NULL"
)


def _skip(kind: str) -> bool:
    from .smd_owed import INTERNAL_KINDS

    return kind in INTERNAL_KINDS or kind in NOT_OWED_TO_THE_FIRM


def close_answered(db_path: str, now: datetime | None = None) -> list[str]:
    """Close every open row whose own request email has a proven answer after the row opened; the ids closed."""
    from .smd_owed import _connect

    stamp = handover.stamp(now or datetime.now(timezone.utc))
    closed: list[str] = []
    conn = _connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for row in conn.execute(_OPEN_SQL).fetchall():
            ref, graph, opened = str(row["request_ref"] or ""), str(row["request_graph_id"] or ""), row["created_at"]
            if not ref or _skip(str(row["kind"] or "")):
                continue
            lane = next((t for t, sql in ANSWERED_SQL.items() if t in tables and _one(conn, sql, (ref, opened))), "")
            replies = _count(conn, (opened, ref, graph or ref)) if "audit_log" in tables else 0
            if not lane and replies < 2:
                continue
            why = f"answered_later:{lane.removesuffix('_jobs') or 'reply'}"
            with conn:
                conn.execute(
                    "UPDATE smd_owed SET closed_at = ?, closed_why = ? WHERE id = ? AND closed_at IS NULL",
                    (stamp, why, row["id"]),
                )
            closed.append(str(row["id"]))
    finally:
        conn.close()
    return closed


def _one(conn: sqlite3.Connection, sql: str, args: tuple[str, str]) -> bool:
    try:
        return conn.execute(sql, args).fetchone() is not None
    except sqlite3.OperationalError:
        return False  # a lane's table from before its reply mark: nothing proven there


def _count(conn: sqlite3.Connection, args: tuple[str, str, str]) -> int:
    try:
        return int(conn.execute(REPLIES_SQL, args).fetchone()[0])
    except sqlite3.OperationalError:
        return 0


def owner_of(kind: str, code: str, request_ref: str) -> str:
    """The reason a row with no taker is handed over for, or "" when it is SMD's (paged)."""
    if not request_ref or code in handover.NOT_HANDED_OVER:
        return ""
    reason = handover.reason_for(kind, code)
    if reason:
        return reason
    return handover.UNFAMILIAR_REQUEST if handover.UNFAMILIAR_REQUEST in handover.switched_on() else ""


#: THE ONE SETTING for where an ownerless row the firm's workspace may take goes: a top-level list in the seat's
#: authored ``lane-proofs.yaml``. Absent (the default), the hand-work path: one inbox task on the workspace for the
#: hand process a person runs, and a page. ``[workspace]``, the automatic hand-over, which files on its own: not
#: the default while its second reader is not trusted alone (the $0 proof of 2026-12-15 passed 8 of 9 flawed
#: results). Flipping it needs no code.
TARGET_KEY = "ownerless_rows_to"
TAKER_HAND_WORK = "hand_work"


def default_target() -> str:
    """``workspace`` when the seat's setting says so, else ``hand_work``."""
    from . import lane_takers

    return (
        handover.TAKER_WORKSPACE
        if handover.TAKER_WORKSPACE in lane_takers.authored_list(TARGET_KEY)
        else (TAKER_HAND_WORK)
    )


def adopt(
    db_path: str, append: Callable[[dict[str, Any]], Any] | None, now: datetime | None = None
) -> dict[str, list[str]]:
    """Give every open row with no taker, past :data:`UNCLAIMED_AFTER`, its owner. ``{"workspace": [...],
    "hand_work": [...], "smd": [...]}``. A row the firm's workspace may take goes where :func:`default_target`
    says: the automatic hand-over (no page: its own deadline pages), or the hand-work path (paged, and one inbox
    task on the workspace, ``ops-finisher-tick``). Any other row is SMD's, paged. A row whose page did not land is
    left as it was, to be tried on the next sweep."""
    from .smd_owed import _connect, alert_row

    at = now or datetime.now(timezone.utc)
    due = handover.stamp(at - UNCLAIMED_AFTER)
    target = default_target()
    out: dict[str, list[str]] = {handover.TAKER_WORKSPACE: [], TAKER_HAND_WORK: [], handover.TAKER_SMD: []}
    conn = _connect(db_path)
    try:
        rows = [r for r in conn.execute(_OPEN_SQL).fetchall() if not r["taker"] and not r["reason"]]
        for row in rows:
            kind, ref = str(row["kind"] or ""), str(row["request_ref"] or "")
            if _skip(kind) or str(row["created_at"] or "") > due:
                continue
            reason = owner_of(kind, str(row["refusal_code"] or "") or kind, ref)
            if reason and target == handover.TAKER_WORKSPACE and handover.held_for(conn, ref, frozenset()) != "handed":
                try:
                    with conn:
                        conn.execute(
                            "UPDATE smd_owed SET taker = ?, reason = ?, deadline_at = ? WHERE id = ? AND taker = ''",
                            (handover.TAKER_WORKSPACE, reason, handover.deadline_from(at), row["id"]),
                        )
                    out[handover.TAKER_WORKSPACE].append(str(row["id"]))
                    continue
                except sqlite3.IntegrityError:
                    pass  # the email's one hand-over row opened meanwhile: SMD's, below
            taker = TAKER_HAND_WORK if reason and target == TAKER_HAND_WORK else handover.TAKER_SMD
            who = (
                "the hand process has it (an inbox task on the workspace)" if taker == TAKER_HAND_WORK else "SMD's now"
            )
            detail = f"owed with no owner since {row['created_at']}; {who} ({kind}:{row['refusal_code'] or kind})"
            try:
                landed = bool(append and append(alert_row(kind, str(row["id"]), ref, detail)))
            except Exception:  # noqa: BLE001 - an unlanded page is tried again on the next sweep
                landed = False
            if landed:
                with conn:
                    conn.execute("UPDATE smd_owed SET taker = ? WHERE id = ? AND taker = ''", (taker, row["id"]))
                out[taker].append(str(row["id"]))
    finally:
        conn.close()
    return out


__all__ = [
    "ANSWERED_SQL",
    "REPLIES_SQL",
    "TAKER_HAND_WORK",
    "TARGET_KEY",
    "UNCLAIMED_AFTER",
    "adopt",
    "close_answered",
    "default_target",
    "owner_of",
]
