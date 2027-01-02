"""Which routines a client's settings ask for. Read whole, or refused whole: a routine is never left out in silence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared import couples_slots
from shared import space as space_mod

from core.scheduler.delivery import RoutineSpaceError, delivery_for, space_config
from core.scheduler.names import routine_name

ALWAYS = "always"
PRE_RUN_DECIDES = "pre_run_decides"


class RoutineError(RuntimeError):
    """A routine in the settings cannot be started as written."""


@dataclass(frozen=True)
class Routine:
    profile: str
    skill: str
    schedule: str
    #: A script of the skill's own, run first at each start: it says whether there is anything to wake for.
    pre_run: str | None = None
    #: A couple sets this one's days and hours in conversation, so Hermes asks the couples gate each quarter hour.
    set_in_conversation: bool = False
    space: str | None = None
    deliver: str | None = None
    #: What is delivered also joins that chat's own conversation, so "send it again" is understood there.
    joins_chat: bool = False

    @property
    def name(self) -> str:
        return routine_name(self.profile, self.skill, self.space)


def profile_of(persona: dict[str, Any]) -> str:
    return str(persona.get("slug") or persona.get("name") or "").strip()


def routines(settings: dict[str, Any]) -> list[Routine]:
    """Every routine the settings ask for, in their order. Raises :class:`RoutineError` on the first that is wrong."""
    try:
        spaces = space_config(settings)
    except RoutineSpaceError as exc:
        raise RoutineError(str(exc)) from exc
    found: list[Routine] = []
    for persona in settings.get("personas") or []:
        slots = couples_slots.slot_specs(settings, persona, spaces)
        in_conversation = {skill for skill, _ in slots}
        written = [_written(persona, entry, in_conversation, spaces) for entry in persona.get("cron") or []]
        found += written + [_slot(persona, skill, space, spaces) for skill, space in slots]
    names = [routine.name for routine in found]
    for name in names:
        if names.count(name) > 1:
            raise RoutineError(f"two routines have the same managed name {name!r}; one would replace the other")
    return found


def _written(
    persona: dict[str, Any], entry: Any, in_conversation: set[str], spaces: space_mod.SpaceConfig | None
) -> Routine:
    """One ``cron`` entry as a routine."""
    profile = profile_of(persona)
    if not isinstance(entry, dict):
        raise RoutineError(f"{profile!r}: a cron entry is not a mapping: {entry!r}")
    skill, schedule, pre_run = (str(entry.get(key) or "").strip() for key in ("skill", "schedule", "pre_run"))
    where = f"{profile!r} skill {skill!r}"
    wake = str(entry.get("wake_policy") or ALWAYS).strip()
    if not profile:
        raise RoutineError(f"a cron entry belongs to no named profile: {entry!r}")
    if not skill or not schedule:
        raise RoutineError(f"{profile!r}: a cron entry is missing skill/schedule: {entry!r}")
    if skill in in_conversation:
        raise RoutineError(f"{where}: its schedule is set by the couple in conversation; remove the cron entry")
    if skill not in _may_start_on_a_schedule(persona):
        raise RoutineError(f"{where}: the skill is not enabled with initiation.scheduled: true (ADR 0056)")
    if wake not in (ALWAYS, PRE_RUN_DECIDES):
        raise RoutineError(f"{where}: wake_policy {wake!r} is not one of {ALWAYS}, {PRE_RUN_DECIDES}")
    if wake == PRE_RUN_DECIDES and not pre_run:
        raise RoutineError(f"{where}: wake_policy '{PRE_RUN_DECIDES}' requires a 'pre_run' script")
    space, deliver = _delivery(where, entry.get("space"), spaces)
    return Routine(profile, skill, schedule, pre_run if wake == PRE_RUN_DECIDES else None, False, space, deliver)


def _slot(persona: dict[str, Any], skill: str, space: str, spaces: space_mod.SpaceConfig | None) -> Routine:
    """The quarter-hour routine behind what a couple sets in conversation."""
    profile = profile_of(persona)
    if not profile:
        raise RoutineError("a couples routine belongs to no named profile")
    key, deliver = _delivery(f"{profile!r} skill {skill!r}", space, spaces)
    return Routine(
        profile,
        skill,
        couples_slots.SLOT_SCHEDULE,
        set_in_conversation=True,
        space=key,
        deliver=deliver,
        joins_chat=(key or "").startswith(space_mod.person_key("")) and (deliver or "").startswith("telegram:"),
    )


def _delivery(where: str, space: Any, spaces: space_mod.SpaceConfig | None) -> tuple[str | None, str | None]:
    """A seat that lists ``people`` must say whose routine it is; on any other, ``space`` means nothing."""
    if spaces is None:
        return None, None
    try:
        return delivery_for(space, spaces)
    except RoutineSpaceError as exc:
        raise RoutineError(f"{where}: {exc}. Where people are listed, every cron entry names its space") from exc


def _may_start_on_a_schedule(persona: dict[str, Any]) -> set[str]:
    """ADR 0056. The settings' own check asks this too; here it holds whatever reached the seat."""
    return {
        skill["name"]
        for skill in persona.get("skills") or []
        if isinstance(skill, dict)
        and skill.get("enabled")
        and isinstance(skill.get("name"), str)
        and isinstance(skill.get("initiation"), dict)
        and skill["initiation"].get("scheduled") is True
    }
