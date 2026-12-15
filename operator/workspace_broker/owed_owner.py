"""Nothing sits unseen (review of #4658, from the client seat): an open owed row with no owner is NOTICED. Run by
the seat's clock (``handover.sweep``).

An owed row took an owner only when its stop was on the hand-over's allow-list; any other (an unlisted stop, a row
from before its stop was listed) sat with no taker, no job and no reply, and nothing said so. Now every open row
with no taker an hour after it was recorded, whatever its kind or code, pages SMD ONCE ("owed row with no owner",
its codes), and the hourly triage lists it as a MISS (``owed_no_owner``, ``bin/lib/work_health_owed.py``). Code
changes nothing about the row: who takes it, and whether it is answered, is a person's call (and its closing, a
``work-health-closed.yaml`` entry). A row older than :data:`PAGE_WITHIN` is never paged in a burst: the triage
lists it, once per run, as every other open row. SMD's own tasks (``smd_owed.INTERNAL_KINDS``) and the operations
requests, which close by their own rule, are not owed to the firm and are left out. Ids and codes only (Law 15).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from . import handover

#: How long a row with no taker may wait before it is noticed: the hand-over's own unclaimed clock.
UNCLAIMED_AFTER = timedelta(minutes=60)
#: The oldest row paged; an older one is listed by the triage alone (no burst of pages on the first sweep).
PAGE_WITHIN = timedelta(days=2)
#: The kinds left out: SMD's own tasks and the operations requests (they close by their own rule).
NOT_OWED_TO_THE_FIRM = frozenset({"ops_request"})
NOTICED_SQL = "CREATE TABLE IF NOT EXISTS owed_noticed (owed_id TEXT PRIMARY KEY, at TEXT NOT NULL)"
_OPEN_SQL = (
    "SELECT o.id, o.created_at, o.kind, o.request_ref, o.refusal_code FROM smd_owed o "
    "LEFT JOIN owed_noticed n ON n.owed_id = o.id "
    "WHERE o.closed_at IS NULL AND o.taker = '' AND o.reason = '' AND n.owed_id IS NULL "
    "AND o.created_at <= ? AND o.created_at >= ? ORDER BY o.created_at"
)


def notice(db_path: str, append: Callable[[dict[str, Any]], Any] | None, now: datetime | None = None) -> list[str]:
    """Page SMD once for each open row with no owner, recorded between :data:`PAGE_WITHIN` and
    :data:`UNCLAIMED_AFTER` ago; the ids paged. A page that did not land is tried on the next sweep."""
    from .smd_owed import INTERNAL_KINDS, _connect, alert_row

    at = now or datetime.now(timezone.utc)
    paged: list[str] = []
    conn = _connect(db_path)
    try:
        conn.execute(NOTICED_SQL)
        window = (handover.stamp(at - UNCLAIMED_AFTER), handover.stamp(at - PAGE_WITHIN))
        for row in conn.execute(_OPEN_SQL, window).fetchall():
            kind = str(row["kind"] or "")
            if kind in INTERNAL_KINDS or kind in NOT_OWED_TO_THE_FIRM:
                continue
            detail = f"owed row with no owner: {kind}:{row['refusal_code'] or kind}"
            try:
                landed = bool(append and append(alert_row(kind, str(row["id"]), str(row["request_ref"] or ""), detail)))
            except Exception:  # noqa: BLE001 - an unlanded page is tried again on the next sweep
                landed = False
            if landed:
                with conn:
                    conn.execute(
                        "INSERT OR IGNORE INTO owed_noticed (owed_id, at) VALUES (?, ?)",
                        (row["id"], handover.stamp(at)),
                    )
                paged.append(str(row["id"]))
    finally:
        conn.close()
    return paged


__all__ = ["NOTICED_SQL", "PAGE_WITHIN", "UNCLAIMED_AFTER", "notice"]
