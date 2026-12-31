"""A level stand-in: every routine runs at one fixed level."""

from __future__ import annotations

from document_deliverables.runs.ports.level import LEVELS


class FixedLevel:
    def __init__(self, level: str) -> None:
        if level not in LEVELS:
            raise ValueError(level)
        self._level = level

    def level(self, routine_id: str) -> str:
        return self._level
