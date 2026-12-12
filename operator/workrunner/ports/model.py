"""The model port. The only way to it is ``Ctx.model``, which reserves spend first.

The port prices a reservation from the request itself, so no plug-in ever names
an estimate (plan, Cost).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ModelReply:
    """What a call returned. ``cost_micros`` is what the call actually cost."""

    content: Any
    cost_micros: int
    usage: dict[str, Any] = field(default_factory=dict)

    def to_wire(self) -> dict[str, Any]:
        return {"content": self.content, "cost_micros": self.cost_micros, "usage": dict(self.usage)}

    @staticmethod
    def from_wire(data: dict[str, Any]) -> ModelReply:
        return ModelReply(content=data["content"], cost_micros=int(data["cost_micros"]), usage=dict(data["usage"]))


class Model(Protocol):
    def price(self, request: dict[str, Any]) -> int:
        """The most this request can cost, in micro-dollars; reserved before the call."""
        ...

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply: ...

    # Optional: ``call_many(pairs)``, ``(idem_key, request)`` each, answered in order (Ctx.model_batch). A port
    # without it is called once per pair.
