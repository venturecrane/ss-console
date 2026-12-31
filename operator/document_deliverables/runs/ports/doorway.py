"""The doorway to the client's systems: one adapter per system, so a second system is an adapter.

Anything filed or sent goes through ``perform`` exactly once, keyed by the
effect's idem key, and is read back before the task reports it.
"""

from __future__ import annotations

from typing import Any, Protocol


class Doorway(Protocol):
    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Apply the act; returns the receiver's receipt. May raise ReceiverError."""
        ...

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        """The receipt of an act already applied under this key, or None.

        Raises NotSupported where the receiver keeps no such record (email):
        then a send whose outcome is uncertain is never sent again.
        """
        ...

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """The payload as the receiver now holds it, to compare with what was sent."""
        ...

    def read(self, target: str, query: dict[str, Any]) -> Any:
        """What the client's system holds now (a survey step reads through this)."""
        ...
