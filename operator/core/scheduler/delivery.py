"""Where a routine's answer goes on a seat that several people share (ADR 0091).

Each routine there names a space: ``person:<id>`` or ``shared``. It goes to that space's Telegram chat when the people
in it prefer Telegram and the chat is known; Hermes delivers that itself. Otherwise Hermes is told ``local`` and the
answer goes by email (``shared.space_delivery``) to the addresses in the settings. The space is then read back from the
routine's own name, which nothing a model writes can change.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from shared import space as _space

from core.scheduler import names, running

logger = logging.getLogger(__name__)

LOCAL = "local"


class RoutineSpaceError(ValueError):
    """A routine's space names nobody in the settings."""


@dataclass(frozen=True)
class EmailRun:
    """A turn whose answer goes by email."""

    space_key: str
    skill: str
    recipients: tuple[str, ...]


def space_config(settings: dict[str, Any]) -> _space.SpaceConfig | None:
    """The people and spaces in the settings, or ``None`` when they list no ``people``."""
    try:
        return _space.parse_space_config(settings)
    except _space.SpaceConfigError as exc:
        raise RoutineSpaceError(f"people/spaces are malformed: {exc}") from exc


def delivery_for(space: Any, cfg: _space.SpaceConfig) -> tuple[str, str]:
    """``(the space, where Hermes delivers)``."""
    resolved = cfg.space_for_key(str(space or "").strip(), source="cron")
    if resolved is None:
        raise RoutineSpaceError(f"space {space!r} is not 'shared' or 'person:<id>' naming an id in people")
    chat = cfg.delivery_chat_for_space(resolved)
    if chat:
        return resolved.key, f"telegram:{chat}"
    logger.info("scheduler: the %s routine delivers by email", resolved.key)
    return resolved.key, LOCAL


def email_recipients(space_key: str, cfg: _space.SpaceConfig) -> tuple[str, ...]:
    """Who an emailed answer reaches: the one person, or everyone for ``shared``. Nobody when the space is unknown."""
    resolved = cfg.space_for_key(space_key, source="cron")
    if resolved is None:
        return ()
    if resolved.kind == "shared":
        return tuple(person.email for person in cfg.people if person.email)
    person = cfg.person(resolved.person_id or "")
    return (person.email,) if person is not None and person.email else ()


def routine_space_key(session_id: Any, *, hermes_home: str | None = None) -> str | None:
    """The space of the routine this turn is, or ``None``. Never raises."""
    found = _ours(session_id, hermes_home)
    return found[1].space if found else None


def email_run(session_id: Any, cfg: _space.SpaceConfig, *, hermes_home: str | None = None) -> EmailRun | None:
    """The email this turn owes, or ``None``: it is not one of our routines, it has no space, Hermes delivers it
    itself (never both), or the space has no address. Never raises."""
    found = _ours(session_id, hermes_home)
    if found is None or found[1].space is None or (found[0].deliver or LOCAL) != LOCAL:
        return None
    try:
        recipients = email_recipients(found[1].space, cfg)
    except Exception:  # noqa: BLE001 - a delivery that cannot be decided is none
        logger.warning("scheduler: who a routine's answer goes to could not be read", exc_info=True)
        return None
    if not recipients:
        logger.warning("scheduler: the %s routine has no email address to go to", found[1].space)
        return None
    return EmailRun(space_key=found[1].space, skill=found[1].skill, recipients=recipients)


def _ours(session_id: Any, hermes_home: str | None) -> tuple[running.RoutineIdentity, names.RoutineName] | None:
    routine = running.resolve_routine(str(session_id or ""), hermes_home=hermes_home)
    name = names.read(routine.job_name) if routine else None
    return (routine, name) if routine and name else None
