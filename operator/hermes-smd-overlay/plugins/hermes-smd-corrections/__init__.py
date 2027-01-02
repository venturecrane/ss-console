"""hermes-smd-corrections: the tool that keeps a stated correction for review, and the check that refuses it
(``core.knowledge_base.corrections``)."""

from __future__ import annotations

from typing import Any

from core.knowledge_base import corrections

from shared.tool_registration import register_wrapped_tool


def on_pre_tool_call(**hook: Any) -> dict[str, Any] | None:
    """Whether this person, on this turn, may have a correction kept. Here by name: the check that refuses an act is
    named after the plugin that registered it."""
    return corrections.on_pre_tool_call(**hook)


def on_pre_llm_call(**_hook: Any) -> None:
    """Adds nothing to a turn. The seat's answer key pins that this plugin registers the hook."""


def register(ctx: Any) -> None:
    """Plugin entry point."""
    register_wrapped_tool(
        ctx,
        name=corrections.TOOL_NAME,
        toolset="corrections",
        schema=corrections.SCHEMA,
        handler=corrections.capture,
        requires_env=[corrections.SOCKET_ENV],
        description=corrections.DESCRIPTION,
        emoji="",
    )
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
