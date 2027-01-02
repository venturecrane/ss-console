"""Whether Hermes' clock is working, for the health report.

Once a seat's cron file became unreadable and nothing started for eight days while every other light stayed green
(2026-07-16). So each beat asks: can each profile's cron be read, is any entry in error, how late is the latest one,
and is a seat whose settings ask for routines holding none?

What Hermes writes in the file decides what counts as late. ``next_run_at`` moves on before a turn starts, so a long
turn never looks late. An entry in ``error`` is one whose next start could not be worked out. A time with no zone is
passed over, because reading it in the wrong zone would invent hours (ss-console#1691). A file that is not there is a
profile with no routines; a file that is there and cannot be read is a fault, so it is read rather than looked for.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from shared import seat_config, seat_layout

logger = logging.getLogger("hermes-smd-scheduler-check")

DEFAULT_HERMES_HOME = "/opt/data"
DEFAULT_CUSTOMER_YAML_PATH = seat_layout.CUSTOMER_YAML

#: After a start, Hermes catches up on what the volume remembers; until then nothing is called late.
BOOT_SUPPRESS_SECONDS = 900


@dataclass(frozen=True)
class SchedulerCheck:
    """``max_overdue_seconds`` is 0 when nothing is late, and ``None`` only when that could not be measured. SMD's
    alert closes on a 0 and waits on a ``None``."""

    ok: bool
    job_count: int
    max_overdue_seconds: int | None


def check(
    hermes_home: str | None = None,
    *,
    customer_yaml_path: str | None = None,
    uptime_seconds: int | None = None,
    now_utc: datetime | None = None,
) -> SchedulerCheck:
    """One look. It only reads."""
    profiles = Path(hermes_home or os.environ.get("HERMES_HOME") or DEFAULT_HERMES_HOME) / "profiles"
    now = now_utc or datetime.now(timezone.utc)
    try:
        homes = sorted(home for home in profiles.iterdir() if home.is_dir())
    except FileNotFoundError:
        return SchedulerCheck(ok=True, job_count=0, max_overdue_seconds=None)  # the first boot, before any profile
    except OSError as exc:
        logger.warning("scheduler-check: profiles dir unreadable: %s", exc)
        return SchedulerCheck(ok=False, job_count=0, max_overdue_seconds=None)

    held = [_entries(home) for home in homes]
    jobs = [job for entries in held for job in entries or []]
    looks = [_look(job, now) for job in jobs]
    asked = _authored_cron_count(
        customer_yaml_path or os.environ.get("SMD_CUSTOMER_YAML_PATH", DEFAULT_CUSTOMER_YAML_PATH)
    )
    missing = bool(asked) and not jobs
    if missing:
        logger.warning("scheduler-check: %d authored cron entries but 0 materialized jobs", asked)
    just_started = uptime_seconds is not None and uptime_seconds < BOOT_SUPPRESS_SECONDS
    return SchedulerCheck(
        ok=None not in held and None not in looks and not missing,
        job_count=len(jobs),
        max_overdue_seconds=None if just_started else int(max((late for late in looks if late is not None), default=0)),
    )


def _entries(home: Path) -> list[object] | None:
    """What a profile's cron holds, or ``None`` when it is there and cannot be read."""
    store = home / "cron" / "jobs.json"
    try:
        held = json.loads(store.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        logger.warning("scheduler-check: %s unreadable: %s", store, exc)
        return None
    jobs = held.get("jobs") if isinstance(held, dict) else held
    if not isinstance(jobs, list):
        logger.warning("scheduler-check: %s has no jobs list", store)
        return None
    return jobs


def _look(job: object, now: datetime) -> float | None:
    """How many seconds late an entry is, or ``None`` when it is in error. One that is off, paused or done is not late."""
    if not isinstance(job, dict):
        return None
    if job.get("enabled") is False or job.get("state") in ("paused", "completed"):
        return 0
    if job.get("state") == "error":
        logger.warning("scheduler-check: job in state=error: %r", job.get("name"))
        return None
    due = job.get("next_run_at")
    if not isinstance(due, str) or not due:
        return 0
    try:
        at = datetime.fromisoformat(due)
    except ValueError:
        at = None
    if at is None or at.tzinfo is None:
        logger.warning("scheduler-check: next_run_at %r of %r is no time with a zone", due, job.get("name"))
        return 0
    return max(0.0, (now - at).total_seconds())


def _authored_cron_count(customer_yaml_path: str) -> int | None:
    """How many routines the settings ask for, or ``None`` when they cannot be read: then only this is not asked."""
    try:
        with open(customer_yaml_path, encoding="utf-8") as settings:
            data = seat_config.parse(settings) or {}
    except Exception as exc:  # noqa: BLE001 - the other answers stand without this one
        logger.warning("scheduler-check: customer.yaml unreadable (%s) - authored check skipped", exc)
        return None
    personas = data.get("personas")
    crons = [p.get("cron") for p in personas if isinstance(p, dict)] if isinstance(personas, list) else []
    return sum(len(cron) for cron in crons if isinstance(cron, list))
