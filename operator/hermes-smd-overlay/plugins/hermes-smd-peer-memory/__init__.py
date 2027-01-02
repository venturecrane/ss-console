"""hermes-smd-peer-memory: one person's notes, added to each turn with them, and the tool that keeps one
(``core.knowledge_base.notes``).

A seat switches it off with ``memory.peer_memory_enabled: false`` (a guide seat, ADR 0105): then nothing at all is
registered and no table is made. Settings that cannot be read leave it on."""

from __future__ import annotations

import logging
from typing import Any

from core.knowledge_base import notes, notes_space

from shared import person_notes
from shared.customer_config import peer_memory_enabled
from shared.tool_registration import register_wrapped_tool

logger = logging.getLogger(__name__)


def register(ctx: Any) -> None:
    """Plugin entry point."""
    if not peer_memory_enabled():
        logger.info("hermes-smd-peer-memory: switched off on this seat; nothing registered")
        return
    ctx.register_hook("pre_llm_call", notes.on_pre_llm_call)
    ctx.register_hook("on_session_end", notes.on_session_end)
    register_wrapped_tool(
        ctx,
        name=notes.TOOL_NAME,
        toolset="relationship",
        schema=notes.TOOL_SCHEMA,
        handler=notes.record_peer_preference_tool,
        requires_env=[notes.SLUG_ENV],
        description=notes.TOOL_DESCRIPTION,
        emoji="",
    )
    person_notes.KEEP = notes.record_peer_preference_tool
    if notes.decide_space_mode():
        register_wrapped_tool(
            ctx,
            name=notes_space.REMEMBER_TOOL,
            toolset="relationship",
            schema=notes_space.REMEMBER_SCHEMA,
            handler=notes.remember_tool,
            requires_env=[notes.SLUG_ENV],
            description=notes_space.REMEMBER_DESCRIPTION,
            emoji="",
        )
    notes.open_store()
