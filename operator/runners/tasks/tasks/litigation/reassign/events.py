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
  - when the email asks for every calendar event (``all_events``), every
    upcoming event naming a FROM person moves, on any case or on none: what an
    office manager means when someone leaves. Those on another case or on no
    case are named as such in the list the administrator says yes to;
  - an event on a case the person said to leave stays with it, always;
  - otherwise an event on another case, or on no case at all (a staff meeting,
    a day off), is not part of the cases asked about: it is left as it is and
    counted by which of the two it is, so the reply can say what was left.
* a repeating event cannot be changed through the practice system's API
  (the connector refuses its PUT, ``event_update.merge_event_update``): it is
  never on the list, and both the list and the reply say how many stay;
* THE APPROVED RUN (``plan_approved``) moves only the events on the list, and
  counts the ones that were put on those cases since.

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
OTHER_CASE, NO_CASE, LEFT_CASE = "another case", "no case", "a case left alone"
#: An event put on an approved case after the list was made.
SINCE = "since the list"
#: Why an event that should have moved did not.
REPEATING, READ_BACK = "repeating", "no change on read-back"
#: Why an event is done: moved by this task, or left (gone, past, or someone
#: took the FROM person off it before this task wrote it).
MOVED, LEFT = "moved", "left"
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


def _naming(rows: list[dict[str, Any]], day: dt.date, from_ids: set[str]) -> list[tuple[dict[str, Any], str, bool]]:
    """(row, matter id, whether it repeats) of each upcoming event naming a FROM person, once each."""
    out, seen = [], set()
    for r in rows:
        eid = r["id"].strip()
        if eid in seen or r.get("isDeleted") or not upcoming(r, day):
            continue
        if set(staff_ids(r.get("attendees"))) & from_ids:
            seen.add(eid)
            out.append((r, matter_of(r), r.get("type") not in (None, "Normal")))
    return out


def plan(
    rows: list[dict[str, Any]], day: dt.date, from_ids: set[str], cases: set[str], all_events: bool,
    left: frozenset[str] | set[str] = frozenset(),
) -> dict[str, Any]:  # fmt: skip
    """Which upcoming events naming a FROM person move, which are left outside
    the request and why, and how many repeat (they stay). ``move`` holds
    ``[event id, matter id]`` pairs: the events stage keeps only those whose
    case actually moved (``in_moved_cases``)."""
    move, repeating = [], 0
    outside = {OTHER_CASE: 0, NO_CASE: 0, LEFT_CASE: 0}
    naming = _naming(rows, day, from_ids)
    for r, mid, repeats in naming:
        if mid in left:
            outside[LEFT_CASE] += 1
        elif not (all_events or mid in cases):
            outside[OTHER_CASE if mid else NO_CASE] += 1
        elif repeats:
            repeating += 1
        else:
            move.append([r["id"].strip(), mid])
    return _planned(len(naming), move, repeating, outside, all_events)


def plan_approved(
    rows: list[dict[str, Any]], day: dt.date, from_ids: set[str], cases: set[str], all_events: bool, on_list: set[str]
) -> dict[str, Any]:
    """Of the upcoming events naming a FROM person, those on the approved list."""
    move, repeating, outside = [], 0, {SINCE: 0}
    naming = _naming(rows, day, from_ids)
    for r, mid, repeats in naming:
        if r["id"].strip() in on_list and not repeats:
            move.append([r["id"].strip(), mid])
        elif all_events or mid in cases:
            repeating += repeats
            outside[SINCE] += not repeats
    return _planned(len(naming), move, repeating, outside, all_events)


def _planned(
    naming: int, move: list[list[str]], repeating: int, outside: dict[str, int], every: bool
) -> dict[str, Any]:
    return {
        "naming_from": naming,
        "move": move,
        "repeating": repeating,
        "outside": {k: v for k, v in outside.items() if v},
        "scope": "all" if every else "cases",
    }


def where(move: list[list[str]], cases: set[str]) -> dict[str, int]:
    """The events that move, by whether they are on a case that moves, on another case, or on none."""
    out = {"on_cases": 0, "another_case": 0, "no_case": 0}
    for _eid, mid in move:
        out["on_cases" if mid in cases else "another_case" if mid else "no_case"] += 1
    return out


def in_moved_cases(ev: dict[str, Any], moved: set[str], on_list: set[str]) -> tuple[list[str], int]:
    """(the event ids of ``ev["move"]`` still in scope, how many fell out). An
    event of a case on the approved list follows it only when the case MOVED:
    one that is someone else's since, or could not move, keeps its events as
    they are, counted outside the request. An event on another case, or on
    none, moves only when every event was asked for."""
    keep = [e for e, mid in ev["move"] if mid in moved or (ev["scope"] == "all" and mid not in on_list)]
    return keep, len(ev["move"]) - len(keep)


def done_ids(data: Path) -> dict[str, str]:
    """{event id: why}: ``moved`` (TO on it, no FROM person), or ``left`` (gone,
    past, or no FROM person on it before this task wrote it)."""
    p = data / DONE
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            out[str(row["id"])] = str(row.get("why") or MOVED)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def mark_done(data: Path, eid: str, why: str) -> None:
    with (data / DONE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": eid, "why": why}) + "\n")


class Mover:
    """One event's write and its read-back, sharing what this run did to it.

    The write reads the event fresh and sends nothing when there is nothing
    left to do: deleted, now in the past (a resumed or reopened run on a later
    day: the plan's day has gone by), or no FROM person on it any more (moved
    already, or changed by someone since). Such an event is recorded as done at
    once, as is one whose read already shows the change, so a run cut short
    resumes with only the rest. An event that cannot be written (it turned
    repeating since the plan) is kept in ``refused``.

    The read-back passes when no FROM person is on the event and, where this
    run sent a PUT, TO is on it; or the event is gone or past."""

    def __init__(
        self, get: Callable[..., Any], send: Callable[..., bool],
        from_ids: set[str], to: str, data: Path, day: dt.date,
    ) -> None:  # fmt: skip
        self.get, self.send, self.from_ids, self.to, self.data, self.day = get, send, from_ids, to, data, day
        self.sent: set[str] = set()
        self.refused: set[str] = set()

    def _settled(self, cur: Any, eid: str) -> str | None:
        """Why nothing is left to move on it (``moved`` or ``left``), or None."""
        if not isinstance(cur, dict):
            return None
        if cur.get("isDeleted") or not upcoming(cur, self.day):
            return LEFT
        ids = staff_ids(cur.get("attendees"))
        if set(ids) & self.from_ids:
            return None
        if self.to in ids:
            return MOVED
        return None if eid in self.sent else LEFT

    def write(self, eid: str) -> None:
        from smokeball_connector.event_update import merge_event_update

        cur = self.get(f"/events/{eid}")
        why = self._settled(cur, eid)
        if why:
            mark_done(self.data, eid, why)
            return
        if not isinstance(cur, dict):
            return
        ids = staff_ids(cur.get("attendees"))
        try:
            body, _link = merge_event_update(cur, attendees=swapped(ids, self.from_ids, self.to))
        except ValueError:  # turned repeating since the plan: the API will not take it
            self.refused.add(eid)
            return
        self.sent.add(eid)
        self.send("PUT", f"/events/{eid}", body, before={"attendees": ids})

    def check(self, eid: str) -> bool:
        if eid in self.refused:
            return False
        why = self._settled(self.get(f"/events/{eid}"), eid)
        if why:
            mark_done(self.data, eid, why)
        return why is not None


__all__ = [
    "DONE",
    "LEFT",
    "LEFT_CASE",
    "MOVED",
    "NO_CASE",
    "OTHER_CASE",
    "READ_BACK",
    "REPEATING",
    "SINCE",
    "Mover",
    "done_ids",
    "in_moved_cases",
    "listing",
    "mark_done",
    "matter_of",
    "plan",
    "plan_approved",
    "today",
    "upcoming",
    "where",
]
