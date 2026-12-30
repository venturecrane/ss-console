"""New drafting that waits for the firm's yes: decided when the workspace reads a request's row, before it is claimed.

A held row keeps ``smd_owed.hold_at``, and nothing of it has begun. Its next read after the amount is approved, or the
next cycle starts, releases it, and its deadline runs from then. Anything that cannot be read holds nothing."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import closing
from typing import Any

from . import drafting_usage as rules
from . import drafting_usage_events as events
from . import drafting_usage_mail as mail
from . import drafting_usage_seat as seat
from . import drafting_usage_store as store
from . import handover, handover_return
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

#: The word a held row is answered with (``eight/plumbing``: ``AWAITING``).
AWAITING = "awaiting_approval"
#: How long a request may stay held once nothing holds it, and how often an email that did not go is tried.
_HOUR_S = 3600.0
#: Since when each held row has been free to start, and when each seat's emails were last tried, by this process.
_FREE_SINCE: dict[str, float] = {}
_TRIED: dict[str, float] = {}


def row(broker: BrokerContext, db: str, owed_id: str) -> dict[str, Any]:
    """The request's row as the workspace reads it: claimed, or not begun and with the word it waits under."""
    held = word(broker, handover_return.read_open(db, owed_id))
    got = handover_return.read_row(db, owed_id, claim=not held)
    return {**got, "seat_paused": held} if held else got


def word(broker: BrokerContext, row: sqlite3.Row) -> str:
    """:data:`AWAITING` for a row that waits, stamped held; "" for one that goes on, released if it was held."""
    held = False
    try:
        now = seat.read(broker)
        held = now is not None and _waits(now, row)
    except Exception as exc:  # noqa: BLE001 - what cannot be read holds nothing, and SMD is told
        seat.unread(broker, exc)
    if held or row["hold_at"]:
        _stamp(seat.db_of(broker), row, held)
    return AWAITING if held else ""


def _waits(now: seat.Seat, row: sqlite3.Row) -> bool:
    work_kinds = [str(t["lane"]) for t in handover.tasks_of(json.loads(row["envelope_json"] or "{}"))]
    with closing(store.connect(now.db)) as conn:
        follows = store.follows_delivery(conn, row["id"], row["conversation_id"], now.at)
    return rules.waits(
        work_kinds, begun=bool(row["claimed_at"]), follows_delivery=follows, t=now.totals, settings=now.settings
    )


def _stamp(db: str, row: sqlite3.Row, held: bool) -> None:
    with closing(store.connect(db)) as conn, conn:
        if held:
            conn.execute("UPDATE smd_owed SET hold_at = ? WHERE id = ? AND hold_at = ''", (seat.now(), row["id"]))
        else:
            conn.execute(
                "UPDATE smd_owed SET hold_at = '', deadline_at = ? WHERE id = ? AND closed_at IS NULL",
                (handover.deadline_from(reason=row["reason"]), row["id"]),
            )


def tick(broker: BrokerContext) -> None:
    """On the seat's clock: an email that is due and has not gone is tried, once an hour, and SMD is told of a request
    still held an hour after nothing holds it. Never raises."""
    try:
        now = seat.read(broker)
        if now is None:
            return
        clock = time.monotonic()
        if clock - _TRIED.get(now.db, -_HOUR_S) >= _HOUR_S:
            _TRIED[now.db] = clock
            mail.send_due(broker, now)
        _late(broker, now, clock)
    except Exception as exc:  # noqa: BLE001 - never stops the seat's clock, and SMD is told
        seat.unread(broker, exc)


def _late(broker: BrokerContext, now: seat.Seat, clock: float) -> None:
    free = {r["id"] for r in events.held(now.db) if not _waits(now, r)}
    for owed in set(_FREE_SINCE) - free:
        del _FREE_SINCE[owed]
    for owed in free:
        if clock - _FREE_SINCE.setdefault(owed, clock) >= _HOUR_S:
            detail = "this drafting request may start and the workspace has not started it for an hour"
            seat.page_once(broker, seat.HELD_LATE, owed, detail)
