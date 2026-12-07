"""Answers from the client, read in as signals (an answer, a cost yes or no)."""

from __future__ import annotations

from typing import Any, Protocol


class ClientAnswers(Protocol):
    def poll(self) -> list[dict[str, Any]]:
        """Answers received since the last poll, each ``{"job_id", "idem_key", "payload"}``."""
        ...
