"""`events`: the calendar events that move with the staff reassignment.

What moves (the first client's office manager, 2026-12-14: the outgoing
paralegal's upcoming calendar was moved to the new one by hand, 1,827 events,
every one by replacing her with him among the event's attendees):

* only events from the firm's today on (``timezone`` in the litigation
  settings). A past event is the record of who was there and is left as it is.
  The listing asks the practice system for ``From=<today>``; each row's own
  start date is checked again here, so a past event the listing returns anyway
  is still left alone;
* only events with a FROM person among the attendees; the FROM person is
  replaced by the TO person, every other attendee kept in order, once each;
* THE SCOPE, read from the email's own words as the cases are:
  - an event on a case that moves (``plan.json`` ``move``) follows its case;
  - when the email asks for every calendar event (``all_events``, the broker's
    reading of "all calendar events", "her whole calendar"), every upcoming
    event naming a FROM person moves, on any case or on none: what an office
    manager means when someone leaves;
  - otherwise an event on another case, or on no case at all (a staff meeting,
    a day off), is not part of the cases asked about: it is left as it is and
    counted by which of the two it is, so the reply can say what was left.
* a repeating event cannot be changed through the practice system's API
  (the connector refuses its PUT, ``event_update.merge_event_update``): it is
  counted as not moved, by that reason, and holds the job as ours.

THE WRITE is the connector's own full-replace body (``merge_event_update``:
the event's matter link, times, zone, description and LawToolBox data re-sent
from a fresh read), journaled, and read back: the practice system applies an
event PUT some seconds after it answers (6 of 1,827 on 2026-12-14), so the
read-back is the bounded ``converge`` loop, never one read.

RESUMABLE: an event whose read-back showed the change is appended to
``data/events_done.jsonl`` at once, so a run cut short by the sitting's wall
goes on with only the events left.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Callable

from ...arrivals import paged
from .select import staff_ids, swapped

DONE = "events_done.jsonl"
#: Why an event left as it was is outside the request.
OTHER_CASE, NO_CASE = "another case", "no case"
#: Why an event that should have moved did not.
REPEATING, READ_BACK = "repeating", "no change on read-back"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def today(zone: str) -> dt.date:
    from zoneinfo import ZoneInfo

    return dt.datetime.now(ZoneInfo(zone)).date()


def matter_of(row: dict[str, Any]) -> str:
    """The event's matter id, lowercased, or "" for an event on no matter."""
    m = row.get("matter")
    mid = m.get("id") if isinstance(m, dict) else row.get("matterId")
    return str(mid).strip().lower() if isinstance(mid, str) and mid.strip() else ""


def upcoming(row: dict[str, Any], day: dt.date) -> bool:
    """On or after ``day`` by the event's own start date (the firm's local
    clock as written). A row with no readable start is not upcoming."""
    start = str(row.get("startTime") or "")
    return bool(_DATE.match(start)) and start[:10] >= day.isoformat()


def listing(get: Callable[..., Any], day: dt.date) -> list[dict[str, Any]]:
    rows = paged(get, "/events", From=f"{day.isoformat()}T00:00:00", ExcludeDeletedEvents=True)
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"].strip()]


def plan(
    rows: list[dict[str, Any]], day: dt.date, from_ids: set[str], cases: set[str], all_events: bool
) -> dict[str, Any]:
    """Which upcoming events naming a FROM person move, which are left outside
    the request and why, and which cannot be written (repeating)."""
    move: list[str] = []
    repeating: list[str] = []
    outside = {OTHER_CASE: 0, NO_CASE: 0}
    naming = 0
    for r in rows:
        if r.get("isDeleted") or not upcoming(r, day) or not set(staff_ids(r.get("attendees"))) & from_ids:
            continue
        naming += 1
        mid = matter_of(r)
        if not (all_events or mid in cases):
            outside[OTHER_CASE if mid else NO_CASE] += 1
            continue
        (move if r.get("type") in (None, "Normal") else repeating).append(r["id"].strip())
    return {
        "naming_from": naming,
        "move": list(dict.fromkeys(move)),
        "repeating": list(dict.fromkeys(repeating)),
        "outside": {k: v for k, v in outside.items() if v},
        "scope": "all" if all_events else "cases",
    }


def done_ids(data: Path) -> set[str]:
    p = data / DONE
    if not p.is_file():
        return set()
    out = set()
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.add(str(json.loads(line)["id"]))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def mark_done(data: Path, eid: str) -> None:
    with (data / DONE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": eid}) + "\n")


def writer_for(
    get: Callable[..., Any], send: Callable[[str, str, dict[str, Any]], bool], from_ids: set[str], to: str
) -> Callable[[str], None]:
    """One event's write, from a fresh read: nothing is sent when no FROM
    person is on it any more (moved already, or changed by someone since)."""
    from smokeball_connector.event_update import merge_event_update

    def write(eid: str) -> None:
        cur = get(f"/events/{eid}")
        if not isinstance(cur, dict) or cur.get("isDeleted"):
            return
        ids = staff_ids(cur.get("attendees"))
        if not set(ids) & from_ids:
            return
        try:
            body, _link = merge_event_update(cur, attendees=swapped(ids, from_ids, to))
        except ValueError:  # turned repeating since the plan: left for the read-back to report
            return
        send("PUT", f"/events/{eid}", body)

    return write


def checker(get: Callable[..., Any], from_ids: set[str], to: str, data: Path) -> Callable[[str], bool]:
    """The read-back: TO on the event and no FROM person, or the event gone
    (deleted by someone meanwhile: nothing left to move). Each event that
    shows is recorded as done at once."""

    def check(eid: str) -> bool:
        cur = get(f"/events/{eid}")
        if not isinstance(cur, dict):
            return False
        ids = staff_ids(cur.get("attendees"))
        ok = bool(cur.get("isDeleted")) or (to in ids and not set(ids) & from_ids)
        if ok:
            mark_done(data, eid)
        return ok

    return check


__all__ = [
    "DONE",
    "NO_CASE",
    "OTHER_CASE",
    "READ_BACK",
    "REPEATING",
    "checker",
    "done_ids",
    "listing",
    "mark_done",
    "matter_of",
    "plan",
    "today",
    "upcoming",
    "writer_for",
]
