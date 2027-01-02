"""What a verified delivery is about, and what the seat's triggers say of its kind: read once, for the two checks that
may hold one back (``gate_trigger_exclusions.py``, ``gate_trigger_throttle.py``).

Smokeball puts the event's name and who made the change at the top level and the changed matter under ``payload``. The
top level's own ``id`` is the delivery's, not the matter's."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from shared import customer_config

logger = logging.getLogger(__name__)

#: ``(source, event_type)``, both lower-case.
TriggerKey = tuple[str, str]

_EVENT_TYPE_KEYS = ("event_type", "type", "event")
_MATTER_KEYS = ("id", "matterId")
_ACTOR_KEYS = ("userId",)


def normal(value: Any) -> str:
    """One id or name as both sides of a comparison are written; ``""`` for anything that is not text."""
    return value.strip().lower() if isinstance(value, str) else ""


def _values(levels: list[dict[str, Any]], keys: tuple[str, ...]) -> list[str]:
    return [found for level in levels for key in keys if (found := normal(level.get(key)))]


@dataclass(frozen=True)
class TriggerEvent:
    event_type: str
    #: The matter that changed, or ``""``.
    matter: str
    #: Every id it carries, the top level's first: the first one that is excluded is the one the Record names.
    matters: list[str]
    actors: list[str]


def read(body: bytes) -> TriggerEvent | None:
    """The delivery's event, or None when it is not an object or names none. Raises on a body that is not JSON."""
    payload = json.loads(body)
    if not isinstance(payload, dict):
        return None
    named = _values([payload], _EVENT_TYPE_KEYS)
    if not named:
        return None
    changed = payload.get("payload")
    levels = [payload, changed] if isinstance(changed, dict) else [payload]
    matter = next(iter(_values(levels[::-1], _MATTER_KEYS)), "")
    return TriggerEvent(named[0], matter, _values(levels, _MATTER_KEYS), _values(levels, _ACTOR_KEYS))


def authored(config: Any) -> Iterator[tuple[TriggerKey, dict[str, Any]]]:
    """Each well-formed ``webhook_triggers`` entry, by the event it is for."""
    triggers = config.get("webhook_triggers") if isinstance(config, dict) else None
    for entry in triggers if isinstance(triggers, list) else []:
        if isinstance(entry, dict) and all(isinstance(entry.get(name), str) for name in ("source", "event_type")):
            yield (normal(entry["source"]), normal(entry["event_type"])), entry


def live_config() -> dict[str, Any]:
    """The seat's settings as they stand now, or none when they will not read: what the firm wrote to hold a delivery
    back is then unknown, and the delivery goes through."""
    try:
        return customer_config.CustomerConfig.from_volume().raw
    except Exception:  # noqa: BLE001 - said, because it silently turns every exclusion and cooldown off
        logger.warning("gate: live settings unreadable; no exclusion or cooldown applies", exc_info=True)
        return {}
