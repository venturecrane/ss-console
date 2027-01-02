"""hermes-smd-inbound: where Hermes has the Gatekeeper fence what came from outside (``core.gatekeeper.turn_fence``)."""

from core.gatekeeper.turn_fence import (
    CODE_TOOLS as _CODE_INGESTION_TOOLS,
)
from core.gatekeeper.turn_fence import (
    on_pre_llm_call,
    on_transform_tool_result,
)

from shared.fenced_reads import FENCED_READ_TOOLS as _FENCED_READ_TOOLS

__all__ = [
    "_CODE_INGESTION_TOOLS",
    "_FENCED_READ_TOOLS",
    "on_pre_llm_call",
    "on_transform_tool_result",
    "register",
]


def register(ctx) -> None:
    """Plugin entry point."""
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    ctx.register_hook("transform_tool_result", on_transform_tool_result)
