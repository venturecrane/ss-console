"""Put the client's routines on Hermes' clock: exactly the ones their settings ask for, once each (ADR 0047).

Run at every boot, before Hermes' cron starts. Everything that can fail is done first (the settings are read, each
script is put where Hermes will run it, each profile's cron is opened), so a fault leaves the clock as it was and stops
the boot. Then our own entries are taken off and the wanted ones put on. Entries that are not ours stay.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol

from core.scheduler.changes import RoutineChange
from core.scheduler.names import is_ours, read
from core.scheduler.routines import Routine, RoutineError, profile_of, routines

logger = logging.getLogger(__name__)

#: ``(profile, skill, the script's name, or the space) -> where Hermes finds the script``.
Stage = Callable[[str, str, str], str]


class CronStore(Protocol):
    """What is used of Hermes' ``cron.jobs``, for one profile's home."""

    def list_jobs(self, include_disabled: bool = False) -> list[dict[str, Any]]: ...

    def create_job(self, **kwargs: Any) -> dict[str, Any]: ...

    def remove_job(self, job_id: str) -> bool: ...


def start(
    settings: dict[str, Any],
    store_for: Callable[[str], CronStore],
    stage_script: Stage | None = None,
    *,
    stage_gate: Stage | None = None,
    switched_off: bool = False,
    on_change: Callable[[RoutineChange], None] | None = None,
) -> list[str]:
    """Make each profile's cron hold the settings' routines and no other of ours. Returns their names.

    Every profile is visited, so one that dropped its last routine loses it. ``switched_off`` (``off_switch``) means
    none at all, and then the routines in the settings are not read: what is wrong in them must not keep them running.
    ``on_change`` is told of a routine that was off and is on, or was on and is off, once that is true."""
    wanted = [] if switched_off else routines(settings)
    scripts = {r.name: _stage(r, stage_script, stage_gate) for r in wanted if r.pre_run or r.set_in_conversation}
    profiles = sorted({profile_of(persona) for persona in settings.get("personas") or []} - {""})
    clocks = {profile: _open(profile, store_for) for profile in profiles}

    for profile, (store, ours) in clocks.items():
        here = [routine for routine in wanted if routine.profile == profile]
        for entry_id in ours:
            store.remove_job(entry_id)
        for routine in here:
            store.create_job(**_entry(routine, scripts.get(routine.name)))
        if on_change is not None:
            for change in _changes(profile, set(ours.values()), here):
                _tell(on_change, change)
    return [routine.name for profile in profiles for routine in wanted if routine.profile == profile]


def _stage(routine: Routine, stage_script: Stage | None, stage_gate: Stage | None) -> str:
    """Without its script a routine would wake the Operator at every start, so it is refused."""
    stage, what = (stage_script, routine.pre_run) if routine.pre_run else (stage_gate, routine.space)
    if stage is None:
        raise RoutineError(f"{routine.name!r}: it needs a script stager and none was given")
    try:
        return stage(routine.profile, routine.skill, what or "")
    except Exception as exc:
        raise RoutineError(f"{routine.name!r}: could not stage pre_run script {what!r}: {exc}") from exc


def _open(profile: str, store_for: Callable[[str], CronStore]) -> tuple[CronStore, dict[str, str]]:
    """A profile's cron, and the id and name of each entry of ours in it."""
    try:
        store = store_for(profile)
        ours = [job for job in store.list_jobs(include_disabled=True) if is_ours(job.get("name"))]
        return store, {job["id"]: job["name"] for job in ours}
    except Exception as exc:
        raise RoutineError(f"{profile!r}: could not acquire/list cron store: {exc}") from exc


def _entry(routine: Routine, script: str | None) -> dict[str, Any]:
    """The entry as Hermes takes it. ``no_agent`` is false: the script only says whether to wake the Operator."""
    entry: dict[str, Any] = {
        "prompt": "",
        "schedule": routine.schedule,
        "name": routine.name,
        "skills": [routine.skill],
        "no_agent": False,
    }
    if routine.deliver is not None:
        entry["deliver"] = routine.deliver
    if routine.joins_chat:
        entry["attach_to_session"] = True
    if script is not None:
        entry["script"] = script
    return entry


def _changes(profile: str, before: set[str], now: list[Routine]) -> list[RoutineChange]:
    """Only what was turned on or off. Every entry is made again at every boot, and that is no change."""
    on = {routine.name: routine for routine in now}
    started = [RoutineChange(profile, on[name].skill, True, on[name].schedule) for name in sorted(on.keys() - before)]
    gone = [read(name) for name in sorted(before - on.keys())]
    return started + [RoutineChange(profile, name.skill, False, None) for name in gone if name is not None]


def _tell(on_change: Callable[[RoutineChange], None], change: RoutineChange) -> None:
    try:
        on_change(change)
    except Exception:  # noqa: BLE001 - a change that cannot be noted still stands
        logger.warning("scheduler: a routine was turned on or off and it could not be noted: %s", change)
