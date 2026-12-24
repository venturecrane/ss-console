"""The request control's requests that are stuck, held or flagged on a seat.

The Coordinator's record (``operator/control/coordinator``) is the source. The seat's loop writes what needs SMD out of
it each round (``control/live/waiting.py``: ids, states, codes and times), and the ``smd_owed`` runtime read carries it
as ``control``. A seat the control never ran on carries none, and has no line here. One line a request, until it moves
on or SMD closes it in ``work-health-closed.yaml`` (``job: <request id>``).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bin.lib.work_health import Item, hhmm, item, span

#: The loop writes every few seconds; a release holds it back for minutes.
LOOP_STOPPED_AFTER = timedelta(minutes=30)
#: The Coordinator's states (control/coordinator/limits.py) whose raised request is over or cannot go on by itself.
_STUCK, _CLOSED = "stuck", "closed"
_TODO = (
    "Read the request's record on the seat and its folder on the firm's workspace (~/workrunner/control/homes/{id}), "
    "fix what stopped it, and see it file and reply. Close it in work-health-closed.yaml (job: {id}) only if it was "
    "answered another way."
)


def _gap(seat: str, key: str, now: datetime, what: str, todo: str) -> Item:
    return item(seat, "unreadable", f"control:{key}", now, what, todo)


def _line(seat: str, r: dict[str, Any], now: datetime) -> Item:
    since = datetime.fromtimestamp(float(r["since"]), timezone.utc)
    one, state, codes = str(r["id"]), str(r["state"]), ", ".join(str(c) for c in r.get("codes") or [])
    at = f"since {hhmm(since)}, {span(now - since)} ago"
    if state == _CLOSED:
        what = f"The request control ended request {one} and flagged it ({codes}), {at}."
    elif state == _STUCK:
        what = f"The request control's request {one} is stuck and will not go on by itself ({codes}), {at}."
    else:
        what = f"The request control's request {one} is waiting in state {state} ({codes}), {at}."
    kind = "job_stuck" if state == _STUCK else "job_held"
    return item(seat, kind, f"control:{one}:{state}", since, what, _TODO.format(id=one), job=one)


def control_items(
    seat: str, open_owed: Optional[dict], now: datetime, closed: Optional[set[tuple[str, str]]] = None
) -> list[Item]:
    said = (open_owed or {}).get("control")
    if not isinstance(said, dict):
        return []
    try:
        age = timedelta(seconds=float(said["age_s"]))
        items = [_line(seat, r, now) for r in said["requests"] if not (closed and (seat, str(r["id"])) in closed)]
    except (KeyError, TypeError, ValueError):
        what = "Could not read which of the request control's requests are waiting on this seat."
        return [_gap(seat, "unreadable", now, what, "Read control-waiting.json in the seat's jobs run directory.")]
    if age >= LOOP_STOPPED_AFTER:
        what = f"The request control's loop on this seat last ran {span(age)} ago, so no email it holds moves on."
        items.append(_gap(seat, "loop", now - age, what, "Read the seat's log for request_control and restart it."))
    return items


__all__ = ["LOOP_STOPPED_AFTER", "control_items"]
