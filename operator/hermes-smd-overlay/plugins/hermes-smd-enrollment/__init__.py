"""hermes-smd-enrollment: the invite-code tool, on a guide or demo seat that switches enrollment on
(``core.gatekeeper.invite_codes``)."""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import sender_enrollment
from core.gatekeeper.invite_codes import (
    DECLINE,
    DEMO_DECLINE,
    TOOL_ISSUE,
    TOOLS,
    issue_handler,
    seat_config,
)

from shared.tool_registration import register_wrapped_tool

__all__ = ["DECLINE", "DEMO_DECLINE", "TOOLS", "TOOL_ISSUE", "issue_handler", "register"]

logger = logging.getLogger(__name__)


def register(ctx: Any) -> None:
    """Plugin entry point."""
    config = seat_config()
    if config is None or not sender_enrollment.enabled_in(config.raw):
        logger.info("hermes-smd-enrollment: enrollment is not switched on; no tool")
        return
    description, schema = TOOLS[TOOL_ISSUE]
    register_wrapped_tool(
        ctx,
        name=TOOL_ISSUE,
        toolset="enrollment",
        schema=schema,
        handler=issue_handler,
        description=description,
        emoji="",
    )
