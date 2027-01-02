"""The fence around what a stranger wrote, and the mark left on the turn that read it.

Outside text reaches the agent two ways: the message that opened the turn, and what a reading tool brings back. Both are
wrapped in a fence whose marker nobody outside can guess (``inbound.wrap_inbound``), and the turn is marked. The mark is
the wall, because the Enforcer refuses a marked turn's acts; the fence tells the agent what it is looking at. So the
mark goes on first, and a fence that fails leaves it standing.

Hermes calls both functions as hooks. Neither ever raises."""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import inbound

from shared import fenced_reads

logger = logging.getLogger(__name__)

#: These run whatever they are given, so what they read cannot be known: the turn is marked and the output left as it
#: is. ``delegate_task`` is held back by the Enforcer instead; marking a parent for every helper it starts would stop
#: work that is allowed.
CODE_TOOLS = frozenset({"execute_code", "terminal", "process", "computer_use"})

_MAIL_TOOLS = ("workspace_gmail", "email_", "mcp_agentmail_")


def on_pre_llm_call(**hook: Any) -> dict | None:
    """Fence what opened this turn. ``{"context": ...}`` goes into the user message; None adds nothing."""
    try:
        session_id = hook.get("session_id")
        return _opening(session_id if isinstance(session_id, str) else "", hook)
    except Exception as exc:  # noqa: BLE001 - a hook never raises; the Enforcer still holds
        logger.warning("fence: the turn's opening could not be fenced (%s)", exc)
        return None


def _opening(session_id: str, hook: dict[str, Any]) -> dict | None:
    text = hook.get("user_message")
    try:
        inbound.bind_turn(session_id, text)
    except Exception as exc:  # noqa: BLE001 - a turn with no sender is fenced below
        logger.warning("fence: the turn's sender could not be bound (%s)", exc)
    # This turn's own delivery, and no other's.
    items = inbound.PENDING.drain(inbound.delivery_of_turn() or session_id)
    if not items and inbound.unvouched(session_id, hook.get("sender_id")):
        logger.warning("fence: a webhook turn came with no mark; fenced as a stranger's")
        items = [_as_a_strangers(session_id, text if isinstance(text, str) else "")]
    blocks = [block for item in items if (block := _fenced(session_id, item))]
    return {"context": "\n\n".join(blocks)} if blocks else None


def _as_a_strangers(session_id: str, text: str) -> inbound.InboundItem:
    envelope = inbound.make_envelope(
        content=text,
        source="webhook",
        surface="webhook",
        verification=inbound.VERIFICATION_UNVERIFIED,
        trust_class=inbound.TRUST_CLASS_UNKNOWN_EXTERNAL,
    )
    return inbound.InboundItem(session_id, content=text, envelope=envelope)


def _fenced(session_id: str, item: inbound.InboundItem) -> str | None:
    try:
        inbound.SESSION_TAINT.mark(session_id, item.envelope.trust_class)
        return inbound.wrap_inbound(item.content, item.envelope)
    except Exception as exc:  # noqa: BLE001 - one bad item does not lose the rest
        logger.warning("fence: one item could not be fenced (%s)", exc)
        return None


def _surface(tool_name: str) -> str:
    if tool_name in ("web_search", "web_extract"):
        return "fetch"
    return "inbox_triage" if tool_name.startswith(_MAIL_TOOLS) else "connector"


def on_transform_tool_result(**hook: Any) -> str | None:
    """Fence what a reading tool brought back: the text that replaces its result, or None to leave it alone."""
    try:
        tool_name, session_id = hook.get("tool_name") or "", hook.get("session_id") or ""
        result = hook.get("result")
        read = result if tool_name in fenced_reads.FENCED_READ_TOOLS and isinstance(result, str) else ""
        if read or tool_name in CODE_TOOLS:
            inbound.SESSION_TAINT.mark(session_id, inbound.TRUST_CLASS_UNKNOWN_EXTERNAL)
        if not read:
            return None
        envelope = inbound.make_envelope(
            content=read,
            source=tool_name,
            surface=_surface(tool_name),
            trust_class=inbound.TRUST_CLASS_UNKNOWN_EXTERNAL,
        )
        return inbound.wrap_inbound(read, envelope)
    except Exception as exc:  # noqa: BLE001 - a hook never raises; the mark already holds
        logger.warning("fence: a tool's result could not be fenced (%s)", exc)
        return None
