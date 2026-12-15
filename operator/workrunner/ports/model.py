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


#: A batch round's answer for a call the batch did not answer inside its window (``call_many`` only). The runner
#: settles nothing for it and releases its reservation, so the step's own later ``Ctx.model`` with the same key
#: and request is an ordinary direct call, made where the step reaches it (between its own pause checks), never
#: inside the round. A port, or a stand-in in a $0 rehearsal, answers it to show that path.
WINDOW_ELAPSED = "window_elapsed"


def window_elapsed() -> ModelReply:
    """The reply ``call_many`` gives a call whose batch window ran out before it was answered."""
    return ModelReply(content={"error": WINDOW_ELAPSED, WINDOW_ELAPSED: True}, cost_micros=0, usage={})


def is_window_elapsed(reply: ModelReply) -> bool:
    return isinstance(reply.content, dict) and reply.content.get(WINDOW_ELAPSED) is True


class Model(Protocol):
    def price(self, request: dict[str, Any]) -> int:
        """The most this request can cost, in micro-dollars; reserved before the call."""
        ...

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply: ...

    # Optional: ``call_many(pairs)``, ``(idem_key, request)`` each, answered in order (Ctx.model_batch). A port
    # without it is called once per pair. A pair it could not answer inside its window is ``window_elapsed()``.
