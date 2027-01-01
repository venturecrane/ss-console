"""The client's ops workspace, asked to clear one obstacle or, past the limits, to step in."""

from __future__ import annotations

from typing import Any, Protocol


class Helper(Protocol):
    def request(self, idem_key: str, obstacle: dict[str, Any]) -> None:
        """Ask for the obstacle to be cleared; the task is handed back at the same step."""
        ...

    def step_in(self, idem_key: str, obstacle: dict[str, Any]) -> None:
        """Ask for the blocked step's RESULT; the runner then files, replies and finishes."""
        ...

    def lookup(self, idem_key: str) -> bool:
        """Whether this request was delivered. Raises NotSupported with no lookup."""
        ...
