"""Delivers the Operator's four responses to the person who asked."""

from __future__ import annotations

from typing import Any, Protocol


class Responder(Protocol):
    def send(self, idem_key: str, to: str, message: dict[str, Any]) -> None:
        """Deliver one response. May raise ReceiverError."""
        ...

    def lookup(self, idem_key: str) -> bool:
        """Whether a response under this key was delivered. Raises NotSupported with no lookup."""
        ...
