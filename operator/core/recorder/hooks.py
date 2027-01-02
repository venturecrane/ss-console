"""What the seat's hooks record: the body of each hook the plugin ``hermes-smd-audit`` registers.

The plugin keeps what belongs to one load of it (the writer, the client's slug, the spend brake) and hands it in on each
call; nothing here keeps state. Nothing here raises either: a fault is logged and the Operator's turn goes on, because
the calls that must not happen unrecorded are stopped before they are made, by the trust plugin.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any

from shared.d1_client import D1Client

from core.recorder.call_facts import created_skill
from core.recorder.client import audit_client_from_env
from core.recorder.emit import (
    AuditLogWriter,
    emit_agent_skill_created_event,
    emit_llm_event,
    emit_subagent_stop_event,
    emit_tool_event,
)
from core.recorder.lost_rows import own_home
from core.recorder.skill_capture import R2Config, capture_skill_body

logger = logging.getLogger(__name__)


def record_tool_call(
    writer: AuditLogWriter,
    customer: str,
    kwargs: dict,
    *,
    skill_client: D1Client | None,
    r2_config: R2Config | None,
) -> None:
    """One TOOL_CALL_COMPLETED row, and one AGENT_SKILL_CREATED more where the call made a skill."""
    tool_name = kwargs.get("tool_name", "") or ""
    args = kwargs.get("args") if isinstance(kwargs.get("args"), dict) else None
    session_id = kwargs.get("session_id", "") or ""
    tool_call_id = kwargs.get("tool_call_id", "") or ""

    try:
        emit_tool_event(
            writer,
            customer=customer,
            tool_name=tool_name,
            args=args,
            result=kwargs.get("result"),
            task_id=kwargs.get("task_id", "") or "",
            session_id=session_id,
            tool_call_id=tool_call_id,
            duration_ms=kwargs.get("duration_ms"),
            hook_status=kwargs.get("status"),
            hook_error_type=kwargs.get("error_type"),
        )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning(
            "hermes-smd-audit: post_tool_call emission failed (tool=%s session=%s err=%s)",
            tool_name,
            session_id,
            exc,
        )

    # The Skill Curator is watched here and not stopped: its making of a skill gets a row of its own.
    try:
        created_slug = created_skill(
            tool_name=tool_name,
            args=args,
            result=kwargs.get("result"),
            status=kwargs.get("status"),
            error_type=kwargs.get("error_type"),
        )
        if created_slug is not None:
            emit_agent_skill_created_event(
                writer,
                customer=customer,
                session_id=session_id,
                skill_name_created=created_slug,
                skill_manage_args=args,
                tool_call_id=tool_call_id,
            )
            _capture_skill_body(
                skill_client,
                r2_config,
                customer_slug=customer,
                session_id=session_id,
                created_slug=created_slug,
                args=args,
            )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning(
            "hermes-smd-audit: AGENT_SKILL_CREATED emission failed (session=%s err=%s)",
            session_id,
            exc,
        )


def _capture_skill_body(
    skill_client: D1Client | None,
    r2_config: R2Config | None,
    *,
    customer_slug: str,
    session_id: str,
    created_slug: str,
    args: dict | None,
) -> None:
    """Keep the made skill's body, where the seat has somewhere to keep it (said once at registration where it has not)."""
    if skill_client is None:
        return
    persona_slug = os.getenv("HERMES_ACTIVE_PROFILE") or os.getenv("SMD_ACTIVE_PERSONA") or ""
    if not persona_slug:
        if isinstance(args, dict):
            candidate = args.get("persona_slug") or args.get("persona")
            if isinstance(candidate, str) and candidate.strip():
                persona_slug = candidate.strip()
    if not persona_slug:
        logger.debug(
            "skill_capture: persona_slug unresolved (skill=%s); skipping body capture",
            created_slug,
        )
        return

    try:
        result = capture_skill_body(
            skill_client,
            r2_config,
            customer_slug=customer_slug,
            persona_slug=persona_slug,
            skill_name=created_slug,
            source_turn_id=session_id,
            hermes_home=str(own_home()),
        )
        logger.info(
            "skill_capture: persona=%s skill=%s status=%s reason=%s",
            persona_slug,
            created_slug,
            result.r2_status,
            result.reason,
        )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning(
            "skill_capture: unhandled exception (persona=%s skill=%s err=%s)",
            persona_slug,
            created_slug,
            exc,
        )


def record_subagent_stop(writer: AuditLogWriter, customer: str, kwargs: dict) -> None:
    """One SUBAGENT_STOPPED row for one delegated child."""
    try:
        emit_subagent_stop_event(
            writer,
            customer=customer,
            session_id=kwargs.get("session_id", "") or "",
            parent_session_id=kwargs.get("parent_session_id"),
            child_role=kwargs.get("child_role", "") or "",
            child_status=kwargs.get("child_status", "") or "",
            duration_ms=kwargs.get("duration_ms"),
            task_id=kwargs.get("task_id", "") or "",
            skill_name=kwargs.get("skill_name"),
        )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning(
            "hermes-smd-audit: subagent_stop emission failed (child_role=%s session=%s err=%s)",
            kwargs.get("child_role"),
            kwargs.get("session_id"),
            exc,
        )


def record_llm_turn(writer: AuditLogWriter, customer: str, kwargs: dict, breaker_of: Callable[[], Any]) -> None:
    """One LLM_TURN_COMPLETED row, then the turn's cost into the spend brake."""
    try:
        emit_llm_event(
            writer,
            customer=customer,
            session_id=kwargs.get("session_id", "") or "",
            user_message=kwargs.get("user_message", "") or "",
            assistant_response=kwargs.get("assistant_response", "") or "",
            model=kwargs.get("model", "") or "",
            platform=kwargs.get("platform", "") or "",
        )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning(
            "hermes-smd-audit: post_llm_call emission failed (session=%s err=%s)",
            kwargs.get("session_id"),
            exc,
        )

    try:
        from shared.interactive_cost_meter import meter_interactive_turn

        meter_interactive_turn(
            model=kwargs.get("model", "") or "",
            conversation_history=kwargs.get("conversation_history"),
            assistant_response=kwargs.get("assistant_response", "") or "",
            session_id=kwargs.get("session_id", "") or "",
            breaker=breaker_of(),
            audit_client=audit_client_from_env(customer_slug=customer) if customer else None,
        )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning(
            "hermes-smd-audit: interactive cost meter failed (session=%s err=%s)",
            kwargs.get("session_id"),
            exc,
        )
