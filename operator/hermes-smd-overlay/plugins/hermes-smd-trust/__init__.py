"""hermes-smd-trust: registers the trust wall (``core/enforcer/wall.py``) with Hermes.

The wall and every module it is made of live in ``core/enforcer``. This folder is what Hermes
loads: the three hooks, the email tool, and the gate and the sender other plugins reach through
``shared.tool_gate`` and ``shared.send_dispatch``.
"""

import logging

from core.enforcer import wall
from core.enforcer.wall import (
    _BROKER_SOCKET_ENV,
    _SEND_TOOL_DESCRIPTION,
    _SEND_TOOL_NAME,
    _SEND_TOOL_SCHEMA,
    _dispatch_internal_message,
    _smd_send_message,
    on_post_tool_call,
    on_pre_llm_call,
    on_pre_tool_call,
)

from shared import refusal_text, tool_gate
from shared.send_dispatch import set_sender
from shared.tool_registration import register_wrapped_tool

logger = logging.getLogger(__name__)


def register(ctx) -> None:
    """Plugin entry point. Wires pre_tool_call (ceiling + outbound gate),
    post_tool_call (provenance recording for the A1 identifier gate), and
    pre_llm_call (session-id note + confirm-approval capture + out-of-band
    dispatch of the approved send)."""
    wall.start_again()
    ctx.register_hook("pre_tool_call", refusal_text.answering_the_model(on_pre_tool_call))
    ctx.register_hook("post_tool_call", on_post_tool_call)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    # ss-console#2546. The rule-request loop sends from three places that are
    # not this plugin and cannot import it. Publishing the sender here keeps
    # the gate and the transport in one file and stops anyone reimplementing
    # them against the raw broker clients, which ARE importable from shared.
    set_sender(_dispatch_internal_message)
    # The reply channel delivers a turn's final text as the reply the model did
    # not draft (hermes-smd-reply text_delivery). It must clear THIS gate as the
    # draft would have, so the gate itself is published, not a copy of it.
    tool_gate.set_gate(on_pre_tool_call)
    register_wrapped_tool(
        ctx,
        name=_SEND_TOOL_NAME,
        toolset="email",
        schema=_SEND_TOOL_SCHEMA,
        handler=_smd_send_message,
        requires_env=[_BROKER_SOCKET_ENV],
        description=_SEND_TOOL_DESCRIPTION,
        emoji="",
    )
    logger.info(
        "hermes-smd-trust registered: pre_tool_call + post_tool_call + pre_llm_call + %s",
        _SEND_TOOL_NAME,
    )
