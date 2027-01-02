"""What the router knows of the seat it runs on: its settings, its Record, and the secret its deliveries are signed by."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.gatekeeper.replay import ReplayCache
from core.recorder.contract import agent_event_params
from core.recorder.table import INSERT_SQL

from shared.customer_config import CustomerConfig

#: What tells Hermes to drop a delivery: no turn starts, and nobody is answered.
SKIP = {"action": "skip"}


@dataclass(frozen=True)
class Seat:
    yaml_path: Path
    slug: str | None
    #: The Record's client, or None on a seat whose environment names none.
    record_client: Any | None
    signing_secret: str | None
    arrivals: ReplayCache

    def config(self) -> CustomerConfig:
        """The seat's settings as they stand now: an edit takes effect on the next message."""
        return CustomerConfig.from_volume(str(self.yaml_path))

    def record(self, action_type: str, metadata: dict[str, Any], **columns: Any) -> None:
        """One Record entry. Raises when it cannot be written; does nothing on a seat with no Record."""
        if self.record_client is not None:
            params = agent_event_params(action_type=action_type, metadata=metadata, **columns)
            self.record_client.execute(INSERT_SQL, *params)
