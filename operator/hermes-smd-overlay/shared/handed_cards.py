"""Request cards for a request the seat handed to the firm's workspace (2026-12-23).

The request cards (``shared/request_cards.py``) learn that a request was answered from the seat's own
``REPLY_SENT`` rows, and that its work ended from the seat's kind task tables. A request handed to the
firm's workspace (``workspace_broker/handed.py``: at intake, reason ``request``; at the no-reply alarm,
reason ``no_reply``; a stopped task; a reply that could not help) has neither: no kind task is written, the
seat sends nothing of its own on it (``whole_email``), and the workspace's one reply goes out through the
broker. So from 2026-12-15, when task requests began going to the workspace at intake, such a request
produced no ``task_done`` card, and from 2026-12-23, with ``whole_email`` on, no card at all: its no-reply
alarm was offered to the broker, found the row already open, and was marked done unsent.

Its cards are read here from the handed request row itself (``smd_owed`` in the same audit db file the task
tables live in, read-only), keyed on the request so the console groups them under it:

* ``handed``: the request is with the workspace, and why (the row's reason, a closed code). One per
  request, also for an email added to another request's open row (``also``).
* ``handed_done``: the row's work ended. Delivered (its reply recorded as sent, or
  :data:`REPLY_WAIT` after the row closed with none recorded, which the card says), answered already,
  nothing asked, covered by another email's reply in the thread, or could not (back with SMD).
* ``handed_waiting``: SMD's NO REPLY for a handed request. Due when no reply has reached the requester
  and nobody on the workspace has picked the row up :data:`UNCLAIMED_AFTER` after it was handed. A row
  the workspace has claimed (or one queued behind a claimed row of the same thread, or one waiting on
  the seat's own turn) is being worked on, which is not a failure: its ending is carded instead, and the
  seat's deadline for the work (``handover.REQUEST_DEADLINE``) ends it could-not if it never finishes.

Only requests the request index holds are carded (every rostered person's email is indexed at intake).
Which emails a row holds is read over :data:`HOLD_BACK`, the whole time the seat still looks at a request,
so an old row keeps the seat's own NO REPLY off its emails. A ``handed`` or ``handed_done`` card is sent
only while that change is within :data:`WINDOW`, so a release does not mail SMD days of old rows at once
or ask it to answer a request delivered long ago; an open row nobody has picked up is alarmed at any age.
Ids, codes and times are read from the row; its envelope's text never leaves this module. Never raises
into the caller for a seat without the table: no table or an older column set reads as no rows.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from records_contract import both_names

from shared import smd_owed, work_kinds

logger = logging.getLogger(__name__)

#: The workspace's monitor looks for new rows every 5 minutes (ops-machine/crontab-workspace), so a row
#: nobody has picked up half an hour after it was handed has nobody on it: the same 30 minutes the seat's
#: own requests are given.
UNCLAIMED_AFTER = timedelta(minutes=30)
#: A row closed as delivered whose reply is not yet recorded as sent is carded this long after it closed,
#: saying so, rather than never.
REPLY_WAIT = timedelta(minutes=30)
#: How long a seat turn on a row's email counts as running: the broker's own bound
#: (``workspace_broker/seat_note.TURN_LIMIT``, pinned equal by the tests), past which it stops waiting on it.
SEAT_TURN_LIMIT = timedelta(minutes=30)
#: How recent a row's opening or ending must be to be carded: long enough to ride out a seat that was
#: down overnight, short enough that the first release mails only the last half day.
WINDOW = timedelta(hours=12)
#: How far back the rows are read: the request index's lookback (``shared/request_cards.LOOKBACK``, 7 days)
#: plus a day, so every request the seat can still alarm on is checked against the row holding it.
HOLD_BACK = timedelta(days=8)

KINDS = ("handed", "handed_done", "handed_waiting")
#: The row reasons (``workspace_broker/handed.py`` ``REASONS``); anything else reads as ``other``.
REASONS = frozenset(
    {
        "change_to_filed",
        "could_not_reply",
        "unfamiliar_request",
        "task_stopped",
        "no_reply",
        "request",
    }
)
#: The kinds of work a row can name (a task request's envelope ``lane``, or a stopped task's kind): the one list.
WORK_KINDS = frozenset(work_kinds.WORK_KINDS)
_STOPPED_KIND_WORK_KIND = {
    "drafting_task_stopped": "drafting",
    "medchron_task_stopped": "medchron",
    "demand_task_stopped": "demand",
}
#: ``closed_why`` of a row the workspace ended (``workspace_broker/handed_settle.closed_why``,
#: ``handover_return._cover``) -> the ending the card names.
_ENDINGS = {
    "handed_delivered": "delivered",
    "handed_already_answered": "already_answered",
    "handed_nothing_asked": "nothing_asked",
}
_COVERED = "handed_covered:"
TAKER_WORKSPACE = "workspace"
TAKER_SMD = "smd"

_ROWS_SQL = (
    "SELECT id, kind, created_at, request_ref, reason, taker, claimed_at, closed_at, closed_why,"
    " conversation_id, envelope_json, deadline_at FROM smd_owed WHERE reason != '' AND substr(created_at,1,19) >= ?"
    " ORDER BY created_at, id"
)
#: Items about a rule, which are no part of an email's reply (the broker's ``RULE_KINDS``, pinned equal by the tests).
RULE_KINDS = frozenset(
    {
        "rule_install_failed",
        "rule_needs_person",
        "rule_not_recorded",
        "rule_stated",
        "rule_stated_unrecorded",
    }
)
_SMD_ITEMS_SQL = (
    "SELECT DISTINCT kind FROM smd_owed WHERE reason = '' AND (request_ref IN (?1, ?2, ?3)"
    " OR (request_graph_id != '' AND request_graph_id = ?3))"
)


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _envelope(raw: object) -> dict:
    return both_names.read_text(raw if isinstance(raw, str) else "")


def _turns(value: object) -> list[object]:
    return list(value.values()) if isinstance(value, dict) else []


def rows(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    """Every handed request row opened within :data:`HOLD_BACK`, with only its ids, codes and times. A seat
    without the table (or with a table older than those columns) has none."""
    horizon = (now - HOLD_BACK).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    try:
        found = conn.execute(_ROWS_SQL, (horizon,)).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc) or "no such column" in str(exc):
            return []
        raise
    out = []
    for oid, kind, created, ref, reason, taker, claimed, closed, why, conv, env_raw, due in found:
        opened = _parse(created)
        if opened is None or not isinstance(ref, str) or not ref:
            continue
        env = _envelope(env_raw)
        kind, reason, why = (both_names.heard(str(said or "")) for said in (kind, reason, why))
        also = env.get("also")
        work_kind = (
            env.get("work_kind")
            if env.get("work_kind") in WORK_KINDS
            else _STOPPED_KIND_WORK_KIND.get(kind)
        )
        out.append(
            {
                "id": str(oid),
                "opened": opened,
                "ref": ref,
                "also": [
                    str(a["request_ref"])
                    for a in (also if isinstance(also, list) else [])
                    if isinstance(a, dict) and isinstance(a.get("request_ref"), str)
                ],
                "reason": reason if reason in REASONS else "other",
                "work_kind": work_kind,
                "taker": str(taker or ""),
                "claimed": bool(claimed),
                "claimed_at": _parse(claimed),
                "deadline": _parse(due),
                "closed": _parse(closed),
                "why": why,
                "conversation": str(conv or ""),
                "seat_turns": [
                    t for t in map(_parse, _turns(env.get("seat_turns_open"))) if t is not None
                ],
            }
        )
    return out


def holders(handed: list[dict]) -> dict[str, dict]:
    """Each email a row holds (its request, or one added to it) -> that row."""
    out: dict[str, dict] = {}
    for row in handed:
        out.setdefault(row["ref"], row)
        for ref in row["also"]:
            out.setdefault(ref, row)
    return out


def holder_of(held: dict[str, dict], req: dict) -> dict | None:
    """The handed request row that holds this indexed request, by its RFC id, or None."""
    ref = req.get("internet_message_id")
    return held.get(ref) if isinstance(ref, str) and ref else None


def smd_items(conn: sqlite3.Connection, req: dict) -> frozenset[str]:
    """The kinds of the items SMD has, or had, for a part of this email. One says that SMD was told about that part,
    never who sends the email's reply; the exception is ``smd_owed.KIND_HANDED``, the email itself as SMD's own item. A
    closed one counts: SMD's decision goes out as its own letter. Rows are under the email's one id
    (``smd_owed.email_ref``) or the mailbox's. The id without brackets is how an operations item was keyed before
    2026-12-30: it goes 8 days after this change's release (:data:`HOLD_BACK`). A seat without the table has none."""
    vid = str(req.get("vendor_message_id") or "")
    ref = smd_owed.email_ref(req.get("internet_message_id"), vid)
    try:
        found = conn.execute(_SMD_ITEMS_SQL, (ref, ref.strip("<>"), vid)).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc) or "no such column" in str(exc):
            return frozenset()
        raise
    return frozenset(both_names.heard(str(kind)) for (kind,) in found) - RULE_KINDS


def ending(row: dict) -> str | None:
    """How the row's work ended, as a closed token, or None while it is still the workspace's."""
    if row["closed"] is not None:
        if row["why"].startswith(_COVERED):
            return "covered"
        return _ENDINGS.get(row["why"], "closed")
    if row["taker"] == TAKER_SMD:
        return "could_not"
    return None


def ended_at(row: dict, now: datetime) -> datetime:
    """When the row's work ended: its close, or for one back with SMD (no close time) the latest of its
    handed request, its claim and a deadline that has passed (the deadline sweep's could-not)."""
    if row["closed"] is not None:
        return row["closed"]
    times = [row["opened"], row["claimed_at"]]
    if row["deadline"] is not None and row["deadline"] <= now:
        times.append(row["deadline"])
    return max(t for t in times if t is not None)


def _worked(row: dict, handed: list[dict], now: datetime) -> bool:
    """Whether someone is visibly on the row: the workspace claimed it, it waits behind a claimed open
    row of the same thread (the tick queues it there), or the seat's own turn on the email still runs
    (inside :data:`SEAT_TURN_LIMIT`; a turn a restart lost is not someone on it)."""
    if row["claimed"] or any(now - t < SEAT_TURN_LIMIT for t in row["seat_turns"]):
        return True
    conv = row["conversation"]
    return bool(conv) and any(
        r is not row and r["conversation"] == conv and r["claimed"] and r["closed"] is None
        for r in handed
    )


def _card(key: str, kind: str, base: dict, received: datetime, at: datetime, extra: dict) -> dict:
    """One card in the request cards' wire shape (``shared.request_cards``)."""
    return {
        "card_key": key,
        "kind": kind,
        **base,
        "event_at": at.astimezone(timezone.utc).isoformat(),
        "minutes": max(0, int((at - received).total_seconds() // 60)),
        "reply_opening": None,
        "matter": None,
        "tools": [],
        "replies": 0,
        "refused": 0,
        "failed": 0,
        "task": None,
        **extra,
    }


def refused_kind(card: dict, status: int) -> bool:
    """Whether the console refused a handed card as a kind it does not know (a 4xx: its deploy is behind
    the seat's). The send leg then holds that kind for the rest of the tick."""
    if not (400 <= status < 500 and card.get("kind") in KINDS):
        return False
    logger.error(
        "request_cards: console refused a %s card (%d); holding that kind", card["kind"], status
    )
    return True


def _done_card(
    row: dict,
    ended: str,
    key: str,
    base: dict,
    received: datetime,
    handed_at: datetime,
    how: dict,
    reached: bool,
    now: datetime,
) -> dict | None:
    """The ``handed_done`` card of a row whose work ended, or None while it is not due (its reply on the
    way, inside :data:`REPLY_WAIT`) or no longer carded (the ending older than :data:`WINDOW`)."""
    at = ended_at(row, now)
    if now - at >= WINDOW:
        return None
    if ended == "delivered" and not reached and now - at < REPLY_WAIT:
        return None  # the reply is on its way: carded once it is recorded, or at REPLY_WAIT
    # A task ending the kind table counts (``.claude/bin/lanes``): delivered, or could not. An email found
    # answered already, asking nothing, covered by another's reply, or closed by SMD delivered no task of
    # its own and names no outcome.
    state = {"delivered": "delivered", "could_not": "failed"}.get(ended)
    task = (
        {"work_kind": row["work_kind"], "state": state, "reason": ended, "id": None, "kind": None}
        if row["work_kind"] and state
        else None
    )
    extra = {
        "replies": 1 if reached else 0,
        "task": task,
        "handed": {**how, "ending": ended, "reply_sent": reached},
    }
    return _card(key, "handed_done", base, received, max(at, handed_at), extra)


def cards(
    requests: list[dict],
    handed: list[dict],
    replied: set[str],
    done: set[str],
    now: datetime,
    card_key,
    base_of,
) -> list[dict]:
    """The handed, handed_done and handed_waiting cards due now. ``replied``: every request (by its
    vendor id) a reply has reached, from the seat or through the broker. ``card_key(vid, kind)`` and
    ``base_of(req)`` are ``shared.request_cards``'s, so these cards are keyed and worded as every other."""
    held = holders(handed)
    by_row: dict[str, list[str]] = {}
    for req in requests:
        row = holder_of(held, req)
        if row is not None:
            by_row.setdefault(row["id"], []).append(str(req["vendor_message_id"]))
    out: list[dict] = []
    for req in requests:
        row = holder_of(held, req)
        if row is None:
            continue
        vid = str(req["vendor_message_id"])
        received = datetime.fromtimestamp(float(req["received_at"]), tz=timezone.utc)
        base = base_of(req)
        added = req.get("internet_message_id") != row["ref"]
        handed_at = max(row["opened"], received)
        reached = any(v in replied for v in by_row.get(row["id"], [vid]))
        how = {
            "reason": row["reason"],
            "work_kind": row["work_kind"],
            "added": added,
            "claimed": row["claimed"],
        }
        if card_key(vid, "handed") not in done and now - handed_at < WINDOW:
            extra = {"handed": {**how, "ending": None, "reply_sent": None}}
            out.append(_card(card_key(vid, "handed"), "handed", base, received, handed_at, extra))
        ended = ending(row)
        if ended is not None and card_key(vid, "handed_done") not in done:
            key = card_key(vid, "handed_done")
            card = _done_card(row, ended, key, base, received, handed_at, how, reached, now)
            if card is not None:
                out.append(card)
        if (
            ended is None
            and not reached
            and not _worked(row, handed, now)
            and now - handed_at >= UNCLAIMED_AFTER
            and card_key(vid, "handed_waiting") not in done
        ):
            extra = {"handed": {**how, "ending": None, "reply_sent": False}}
            key = card_key(vid, "handed_waiting")
            out.append(_card(key, "handed_waiting", base, received, now, extra))
    return out


__all__ = [
    "KINDS",
    "REPLY_WAIT",
    "UNCLAIMED_AFTER",
    "WINDOW",
    "cards",
    "ending",
    "holder_of",
    "holders",
    "rows",
    "smd_items",
]
