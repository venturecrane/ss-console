"""The name a routine has in Hermes' cron: ``op-managed:<profile>:<skill>``, with ``@<space>`` where people share the seat.

It is stored on the seat and is the one thing about a routine that lasts: Hermes gives each entry a new id at every
boot. An entry without the prefix is not ours and is never touched.
"""

from __future__ import annotations

import re
from typing import NamedTuple

PREFIX = "op-managed:"
_NAME = re.compile(rf"^{PREFIX}(?P<profile>[^:]+):(?P<skill>[^@]+)(?:@(?P<space>.+))?$")


class RoutineName(NamedTuple):
    profile: str
    skill: str
    space: str | None


def routine_name(profile: str, skill: str, space: str | None = None) -> str:
    return f"{PREFIX}{profile}:{skill}" + (f"@{space}" if space else "")


def is_ours(name: object) -> bool:
    return str(name or "").startswith(PREFIX)


def read(name: object) -> RoutineName | None:
    """The parts of one of our names, or ``None`` for any other."""
    found = _NAME.match(str(name or ""))
    return RoutineName(found["profile"], found["skill"], found["space"]) if found else None
