"""Routines turned on or off at a boot, kept on the volume until the Recorder can enter them.

The boot is not the gateway, and only the gateway may write to the Record. So the boot adds a line to
``.smd/routine_changes.jsonl`` and the gateway takes the lines when it starts (``core.recorder.routine_changes``).
They are taken before they are read, so a change is entered once or not at all, never twice.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SCHEMA = "smd.routine_change/1"
#: A seat has tens of routines. More lines than this is a fault in what wrote them.
MOST = 500


@dataclass(frozen=True)
class RoutineChange:
    profile: str
    skill: str
    enabled: bool
    schedule: str | None  # None when it was turned off


def path(home: str | None = None) -> Path:
    return Path(home or os.environ.get("HERMES_HOME") or "/opt/data") / ".smd" / "routine_changes.jsonl"


def keep(change: RoutineChange, home: str | None = None) -> bool:
    """Add one change. False, and logged, when it could not be kept. ``spooled_at`` is when it happened: the Record's
    own time is when the entry arrives."""
    line = {
        "schema": SCHEMA,
        "persona_slug": change.profile,
        "skill": change.skill,
        "enabled": change.enabled,
        "schedule": change.schedule,
        "spooled_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    target = path(home)
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(target, "a", encoding="utf-8") as lines:
            lines.write(json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n")
        return True
    except OSError as exc:
        logger.warning("scheduler: a routine change could not be kept (%s): %s", target, exc)
        return False


def take(home: str | None = None) -> list[dict[str, Any]]:
    """Every change kept, oldest first, and none left behind. Never raises."""
    target = path(home)
    taken = target.with_name(target.name + ".draining")
    try:
        target.replace(taken)
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("scheduler: the routine changes could not be taken (%s): %s", target, exc)
        return []
    try:
        lines = [line for line in taken.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError) as exc:
        logger.warning("scheduler: the routine changes could not be read: %s", exc)
        lines = []
    try:
        taken.unlink()
    except OSError:
        logger.warning("scheduler: %s could not be removed", taken)
    read = [change for change in map(_read, lines) if change is not None]
    if len(read) > MOST:
        logger.warning("scheduler: %d routine changes were kept; only the first %d are entered", len(read), MOST)
    return read[:MOST]


def _read(line: str) -> dict[str, Any] | None:
    try:
        change = json.loads(line)
    except ValueError:
        change = None
    if (
        isinstance(change, dict)
        and change.get("schema") == SCHEMA
        and isinstance(change.get("skill"), str)
        and change["skill"]
        and isinstance(change.get("enabled"), bool)
    ):
        return change
    logger.warning("scheduler: a line of the routine changes is not one, and was dropped")
    return None
