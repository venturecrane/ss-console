"""What waits because a client has the Operator paused: said as that, and never as work for SMD to finish.

Read by the hourly triage (work-health.py) from the stop level each heartbeat carries to the console
(``fleet_status.sticky_stop_level``). ``HARD_STOP`` alone is a pause: a level the seat could not read (``unknown``) is
a fault to mend, so its lines stay as they are. The seat raises the same stop itself on a cost or failure limit, and
the level does not say which, so the line says where to look when the client pressed nothing.

When a pause ended is the console's own record of the resume (``operator_pause_events``): the seat writes no row of it.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Mapping

from bin.lib.work_health import Config, Item, parse_ts

#: Each seat's status row, with when its client last resumed it.
STATUS_SQL = (
    "SELECT customer_slug, last_heartbeat_ts, process_uptime_seconds, connectors_json, sticky_stop_level, "
    "(SELECT MAX(created_at) FROM operator_pause_events AS p "
    "WHERE p.customer_slug = fleet_status.customer_slug AND p.action = 'resume') AS resumed_at FROM fleet_status"
)
#: The kind of the seat's own line for work that waits: not one the Captain is reminded of (work_health_waiting).
KIND = "waiting_on_resume"
_SAYS = "paused, waiting on resume."
_TODO = (
    "Nothing: it goes on by itself once the Operator is resumed, and nothing is to be saved or sent for it before. "
    "If nobody at the client paused it, see why it stopped (runbook sticky-stop-clear)."
)


def seats(status: Mapping[str, Mapping[str, Any]]) -> frozenset[str]:
    """The seats whose last heartbeat said the Operator is stopped."""
    return frozenset(slug for slug, row in status.items() if row.get("sticky_stop_level") == "HARD_STOP")


def waits(it: Item) -> Item:
    """``it`` as work that waits on the resume, with its key, its task and its onset kept."""
    return replace(it, what=f"{it.what.rstrip()} {_SAYS}", todo=_TODO, page=None)


def tasks(found: list[Item], status: Mapping[str, Any], cfg: Config, now: datetime) -> list[Item]:
    """The seat's task lines. One that has not moved is waiting under a pause, not stuck; after the resume its kind's
    own limit counts again from there, so the time it was held is never called slow."""
    if status.get("sticky_stop_level") == "HARD_STOP":
        return [waits(it) if it.kind == "job_stuck" else it for it in found]
    resumed = parse_ts(status.get("resumed_at"))
    return [it for it in found if it.kind != "job_stuck" or resumed is None or now >= resumed + _limit(it, cfg)]


def _limit(it: Item, cfg: Config) -> timedelta:
    """How long the kind of a ``job_stuck`` line, keyed ``<seat>|job_stuck|<kind>:<task>:<state>``, gives that state."""
    work_kind, *_task, state = it.key.rsplit("|", 1)[1].split(":")
    return timedelta(
        minutes=cfg.work_kinds[work_kind].run_minutes if state == "RUNNING" else cfg.work_kinds[work_kind].queue_minutes
    )


__all__ = ["KIND", "STATUS_SQL", "tasks", "seats", "waits"]
