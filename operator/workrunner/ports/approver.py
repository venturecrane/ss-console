"""The person who approves a held act. The request is an outbox effect, so a kill cannot lose it."""

from __future__ import annotations

from typing import Any, Protocol


class Approver(Protocol):
    def request(self, idem_key: str, about: dict[str, Any]) -> None: ...

    def lookup(self, idem_key: str) -> bool:
        """Whether this request was delivered. Raises NotSupported with no lookup."""
        ...
