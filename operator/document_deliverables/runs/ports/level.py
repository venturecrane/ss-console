"""The level a routine runs at: ``surfaces``, ``prepares`` or ``handles``.

Read at the moment each effect is staged and recorded on the effect, never
copied onto the task, so a routine lowered while a task waits is honoured.
"""

from __future__ import annotations

from typing import Protocol

LEVELS = ("surfaces", "prepares", "handles")


class LevelPort(Protocol):
    def level(self, routine_id: str) -> str: ...
