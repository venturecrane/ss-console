"""Which routine a turn belongs to.

Hermes names the session of a routine's turn, and the name is read two ways:

- ``cron_<entry id>_<YYYYMMDD>_<HHMMSS>``, on an older Hermes and on a start with no owner.
- ``local-<hash>``, which says nothing (Hermes v0.22.5 on, ss-console #3581). Hermes then holds, for the length of the
  turn, which entry is running (``cron.execution_identity``) and which session owns it (``gateway.session_cron``). Both
  must be there, agree with each other, and name THIS session. No other turn holds them and no model can set them, so a
  turn that is not a routine's can never claim a routine's ready-made email.

The entry's id changes at every boot, so it is turned into the routine's name while the turn runs, and that name is
what gets recorded. Everything here answers ``None`` rather than guess, and nothing raises.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from core.scheduler import names

logger = logging.getLogger(__name__)

_CRON_SESSION = re.compile(r"^cron_(?P<entry>.+)_(?P<stamp>\d{8}_\d{6})$")


@dataclass(frozen=True)
class RoutineIdentity:
    job_id: str
    job_name: str  # its name in Hermes' cron, or its id when it has none
    persona: str | None  # None when the entry is not one of ours
    skill: str | None
    deliver: str | None = None


#: A cron file -> when it was last changed, and the entries in it by id. Read at every tool call, so kept.
_CACHE: dict[str, tuple[int, dict[str, RoutineIdentity]]] = {}


def parse_cron_session(session_id: str) -> str | None:
    """The id of the cron entry this turn is a start of."""
    found = _started(session_id)
    return found[0] if found else None


def parse_cron_session_started_at(session_id: str) -> datetime | None:
    """When that turn started, in Hermes' own clock and with no zone: nothing here knows which zone Hermes wrote in
    (``shared.pre_run_handoff`` tries both)."""
    found = _started(session_id)
    return found[1] if found else None


def resolve_routine(session_id: str, *, hermes_home: str | None = None) -> RoutineIdentity | None:
    """The routine this turn is."""
    entry = parse_cron_session(session_id)
    if entry is None:
        return None
    home = Path(hermes_home or os.environ.get("HERMES_HOME") or "/opt/data")
    try:
        for store in [home / "cron/jobs.json", *sorted(home.glob("profiles/*/cron/jobs.json"))]:
            routine = _entries(store).get(entry)
            if routine is not None:
                return routine
    except Exception as exc:  # noqa: BLE001 - the Record goes without a name rather than without the entry
        logger.warning("scheduler: the routine of session %r could not be read: %s", session_id, exc)
    return None


def _started(session_id: object) -> tuple[str, datetime | None] | None:
    if not isinstance(session_id, str) or not session_id:
        return None
    named = _CRON_SESSION.match(session_id)
    if named is None:
        return _held_by_hermes(session_id)
    try:
        return named["entry"], datetime.strptime(named["stamp"], "%Y%m%d_%H%M%S")
    except ValueError:
        return named["entry"], None


def _held_by_hermes(session_id: str) -> tuple[str, datetime | None] | None:
    try:
        from cron.execution_identity import current_cron_execution
        from gateway.session_cron import current_execution
    except Exception:  # noqa: BLE001 - outside Hermes there is no turn of a routine
        return None
    try:
        identity, owner = current_cron_execution(), current_execution()
        if identity is None or not isinstance(owner, tuple) or len(owner) < 4:
            return None
        entry = getattr(identity, "job_id", None)
        execution = str(getattr(identity, "execution_id", None))
        if not isinstance(entry, str) or not entry or (*owner[1:3], str(owner[3])) != (session_id, entry, execution):
            return None
        return entry, _clock(getattr(identity, "started_at", None))
    except Exception as exc:  # noqa: BLE001 - any doubt is no routine
        logger.debug("scheduler: what Hermes holds for session %r could not be read: %s", session_id, exc)
        return None


def _clock(stamp: object) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp).replace(tzinfo=None) if isinstance(stamp, str) else None
    except ValueError:
        return None


def _entries(store: Path) -> dict[str, RoutineIdentity]:
    """One cron file by entry id. What was read last stands in for a file caught half-written."""
    key = str(store)
    try:
        changed = store.stat().st_mtime_ns
    except OSError:
        _CACHE.pop(key, None)
        return {}
    kept = _CACHE.get(key)
    if kept is not None and kept[0] == changed:
        return kept[1]
    try:
        held = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return kept[1] if kept is not None else {}
    jobs = held.get("jobs") if isinstance(held, dict) else held
    found = [_identity(job) for job in jobs if isinstance(job, dict)] if isinstance(jobs, list) else []
    entries = {routine.job_id: routine for routine in found if routine is not None}
    _CACHE[key] = (changed, entries)
    return entries


def _identity(job: dict[str, Any]) -> RoutineIdentity | None:
    entry, name, deliver = (_text(job.get(key)) for key in ("id", "name", "deliver"))
    if entry is None:
        return None
    ours = names.read(name)
    if ours is not None:
        return RoutineIdentity(entry, name or entry, ours.profile, ours.skill, deliver)
    skills = job.get("skills")
    first = _text(skills[0]) if isinstance(skills, list) and skills else None
    return RoutineIdentity(entry, name or entry, None, first or _text(job.get("skill")), deliver)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


__all__ = ["RoutineIdentity", "parse_cron_session", "parse_cron_session_started_at", "resolve_routine"]
