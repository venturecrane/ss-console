"""The rows the seat's hooks write: one for each tool call, model turn, delegated child and skill the agent made.

``AuditLogWriter`` is the writer a seat's gateway holds. It refuses an action type that is not in the vocabulary, and it
raises when a row does not land. The hooks (``core.recorder.hooks``) catch that: what must not happen unrecorded is
stopped before the call, by the trust plugin. Text the person or the model wrote is kept as a digest, never as words.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from shared import object_identity, search_egress
from shared.action_classes import ActionClass, BannedToolError, classify_tool
from shared.cron_attribution import resolve_routine
from shared.trust_decision import MATCH_NONE, TRUST_DECISIONS, TrustDecision

from core.recorder import call_facts
from core.recorder.client import AuditWriteError
from core.recorder.contract import CANONICAL_TOOL_CALL_KEY, DEPRECATED_TOOL_CALL_KEY
from core.recorder.entry import write as write_entry
from core.recorder.schemas import ACCEPTED_ACTION_TYPES, ActorRole, AuditEvent
from core.recorder.table import CHAIN_COLUMN_ALTERS, CREATE_INDEX_SQL, CREATE_TABLE_SQL

logger = logging.getLogger(__name__)


class AuditLogWriter:
    """Writes one event as one row through ``client.execute(sql, *values)``: the Broker's client, or a ledger's own."""

    def __init__(
        self,
        client: Any,
        *,
        clock: Callable[[], datetime] | None = None,
        ulid_now_ms: Callable[[], int] | None = None,
    ) -> None:
        self._client = client
        self._clock = clock
        self._ulid_now_ms = ulid_now_ms

    def ensure_schema(self) -> None:
        """Make the table and its indexes where they are absent, and give a ledger from before the chain its columns."""
        for sql in (CREATE_TABLE_SQL, *CREATE_INDEX_SQL):
            self._client.execute(sql)
        for sql in CHAIN_COLUMN_ALTERS:
            try:
                self._client.execute(sql)
            except Exception:  # noqa: BLE001 - "duplicate column name": the ledger has it
                pass

    def write(self, event: AuditEvent) -> str:
        """Write the row and return its id. ``ValueError`` on an unknown action type, ``AuditWriteError`` if it is lost."""
        if event.action_type not in ACCEPTED_ACTION_TYPES:
            raise ValueError(f"action_type {event.action_type!r} not in ACCEPTED_ACTION_TYPES")
        row_id, _ = write_entry(
            event,
            lambda sql, values: self._send(event, sql, values),
            now=self._clock() if self._clock else None,
            now_ms=self._ulid_now_ms() if self._ulid_now_ms else None,
        )
        return row_id

    def _send(self, event: AuditEvent, sql: str, values: list[Any]) -> None:
        try:
            self._client.execute(sql, *values)
        except Exception as exc:
            # The values may hold a person's words, so the log names the row and not what is in it.
            logger.error(
                "audit_log INSERT failed: action_type=%s actor=%s skill=%s err=%s",
                event.action_type,
                event.actor,
                event.skill_name,
                exc,
            )
            if isinstance(exc, AuditWriteError):
                raise  # making one counts a lost row, and the client has counted this one
            raise AuditWriteError(
                f"audit_log INSERT failed for action_type={event.action_type}",
                reason="direct_write_failed",
                action_type=event.action_type,
            ) from exc


def _trust_trail(trust: TrustDecision) -> dict[str, Any]:
    trail: dict[str, Any] = {
        "resolved_action_class": trust.action_class,
        "authored_ceiling": trust.authored_ceiling,
        "vertical_floor": trust.vertical_floor,
        "trust_decision": trust.audit_action,
        "trust_allowed": trust.allowed,
        "trust_reason": trust.reason,
        "trust_persona": trust.persona,
    }
    if trust.session_match:
        trail["session_resolution"] = trust.session_match
    return trail


def build_per_tool_metadata(
    *,
    customer: str,
    tool_name: str,
    action_class: ActionClass,
    outcome: str,
    skill_name: str | None = None,
    error_type: str | None = None,
    duration_ms: float | None = None,
    tool_call_id: str | None = None,
    arguments: dict | None = None,
    result: Any = None,
    unmapped: bool = False,
    banned_reason: str | None = None,
    trust: TrustDecision | None = None,
    trust_decision_match: str = MATCH_NONE,
) -> dict[str, Any]:
    """What a tool call's row says in its ``metadata``. Readers depend on these names.

    On every row:

    - per_tool_audit: True
    - customer: the seat's slug
    - skill: the routine's skill, or None
    - skill_version: None, a name older readers expect
    - tool: the tool's name
    - action_class: what the name alone says the tool does
    - ceiling_level: the limit the gate applied, or None
    - outcome: ok, error, shortfall or blocked
    - error_type: the error's type, only on an error
    - duration_ms: how long it took
    - tool_call_id: the call; the same words in every writer's rows
    - trace_id: the same value, under the name older rows have it by
    - trust_decision_match: how the gate's decision was found: tool_call_id, sequential or none

    Where it applies:

    - unmapped_tool: True for a tool the registry does not know
    - banned_tool: True for one that is never allowed
    - banned_reason: why
    - matter_id: the matter the arguments name
    - customer_segment: the segment they name

    What the call touched (``shared.object_identity``), where the tool names one:

    - document_id: the document read
    - document_ids: the documents a listing showed, cut at a limit
    - document_ids_truncated: True where it was cut
    - memo_id: the memo written
    - draft_id: the mail draft made or changed
    - written_body_sha256: a digest of the text that was written, never the text
    - written_body_field: which argument that text was
    - seam: where ``smd_deliver_draft`` was told to put it

    What the gate decided, where its decision for this call was found:

    - resolved_action_class: what the limit was applied to, once the recipient was known
    - authored_ceiling: the limit the client's settings give the class
    - vertical_floor: the limit the trade's own rules give it
    - trust_decision: allow, draft, refuse or await_approval
    - trust_allowed: whether the call could run
    - trust_reason: why, in the gate's words
    - trust_persona: whose settings they were
    - session_resolution: how the gate knew the session
    """
    metadata: dict[str, Any] = {
        "per_tool_audit": True,
        "customer": customer,
        "skill": skill_name,
        "skill_version": None,
        "tool": tool_name,
        "action_class": action_class.value,
        "ceiling_level": trust.effective_ceiling if trust is not None else None,
        "outcome": outcome,
        "error_type": error_type,
        "duration_ms": duration_ms,
        CANONICAL_TOOL_CALL_KEY: tool_call_id,
        DEPRECATED_TOOL_CALL_KEY: tool_call_id,
        "trust_decision_match": trust_decision_match,
    }
    if trust is not None:
        metadata.update(_trust_trail(trust))
    if unmapped:
        metadata["unmapped_tool"] = True
    if banned_reason is not None:
        metadata.update(banned_tool=True, banned_reason=banned_reason)
    metadata.update(call_facts.scope(arguments))
    metadata.update(object_identity.extract(tool_name, arguments, result) or {})
    return metadata


def _decision_for(tool_call_id: str, tool_name: str) -> tuple[TrustDecision | None, str]:
    """The gate's decision for this call, which one row alone may take. Without it the row still goes in."""
    try:
        return TRUST_DECISIONS.take(tool_call_id, tool_name)
    except Exception:  # noqa: BLE001 - what the gate said adds to the row; the row is what is owed
        logger.warning("audit: trust-decision lookup failed; row emitted without the trail")
        return None, MATCH_NONE


def _session_facts(tool_name: str, session_id: str, task_id: str, trust: TrustDecision | None) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    if session_id:
        facts["session_id"] = session_id
    if task_id:
        facts["task_id"] = task_id
    gated_under = trust.session_resolved if trust is not None else None
    if gated_under and session_id and gated_under != session_id:
        # The gate checked this call against another session's state. Nothing but this row can say so.
        facts["session_resolution_conflict"] = gated_under
        logger.warning("audit: tool %s was gated under session %s but ran in %s", tool_name, gated_under, session_id)
    return facts


def _routine_facts(routine: Any) -> dict[str, Any]:
    """The routine's lasting name, and the id it ran under, which the next boot changes."""
    return {} if routine is None else {"routine": routine.job_name, "cron_job_id": routine.job_id}


def emit_tool_event(
    writer: AuditLogWriter,
    *,
    customer: str,
    tool_name: str,
    args: dict | None,
    result: Any,
    task_id: str,
    session_id: str,
    tool_call_id: str,
    duration_ms: int | None,
    hermes_home_for_attribution: str | None = None,
    hook_status: str | None = None,
    hook_error_type: str | None = None,
) -> str:
    """One ``TOOL_CALL_COMPLETED`` row, or ``INVARIANT_VIOLATION`` for a tool that is never allowed."""
    trust, trust_match = _decision_for(tool_call_id or "", tool_name)
    routine = resolve_routine(session_id, hermes_home=hermes_home_for_attribution)
    skill_name = (routine.skill or None) if routine is not None else None

    action_type, banned_reason = "TOOL_CALL_COMPLETED", None
    try:
        known = classify_tool(tool_name)
        action_class, unmapped = known.action_class, known.unmapped
        outcome, detail = call_facts.outcome_of(result)
    except BannedToolError as exc:
        action_type, banned_reason = "INVARIANT_VIOLATION", exc.reason
        action_class, unmapped = ActionClass.EXTERNAL_SEND, False
        outcome, detail = "blocked", None

    metadata = build_per_tool_metadata(
        customer=customer,
        tool_name=tool_name,
        action_class=action_class,
        outcome=outcome,
        skill_name=skill_name,
        error_type=detail if outcome == "error" else None,
        duration_ms=float(duration_ms) if duration_ms is not None else None,
        tool_call_id=tool_call_id or None,
        arguments=args,
        result=result,
        unmapped=unmapped,
        banned_reason=banned_reason,
        trust=trust,
        trust_decision_match=trust_match,
    )
    metadata.update(_session_facts(tool_name, session_id, task_id, trust))
    metadata.update(_routine_facts(routine))
    metadata.update(call_facts.hook_stamps(hook_status, hook_error_type, result, trust))
    decision = trust.audit_action if trust is not None else None
    metadata.update(call_facts.bundle_stamps(tool_name, args, result, outcome=outcome, trust_decision=decision))
    metadata.update(search_egress.audit_fields(tool_name, tool_call_id or ""))
    named = {
        "shortfall_code": detail if outcome == "shortfall" else None,
        "object_digest": call_facts.object_digest(args),
        "skill_procedure": call_facts.skill_procedure(tool_name, args),
    }
    metadata.update({key: value for key, value in named.items() if value is not None})
    metadata["outcome_semantics_version"] = call_facts.OUTCOME_VERSION

    return writer.write(
        AuditEvent(
            action_type=action_type,
            actor="agent",
            actor_role=ActorRole.AGENT,
            skill_name=skill_name,
            matter_ref=metadata.get("matter_id") or None,  # the chain tells "" from NULL: a blank id is no matter
            trust_ceiling=trust.effective_ceiling if trust is not None else None,
            metadata=metadata,
        )
    )


def emit_llm_event(
    writer: AuditLogWriter,
    *,
    customer: str,
    session_id: str,
    user_message: str,
    assistant_response: str,
    model: str,
    platform: str,
    hermes_home_for_attribution: str | None = None,
) -> str:
    """One ``LLM_TURN_COMPLETED`` row: a digest of what was asked and of what was answered."""
    routine = resolve_routine(session_id, hermes_home=hermes_home_for_attribution)
    return writer.write(
        AuditEvent(
            action_type="LLM_TURN_COMPLETED",
            actor="agent",
            actor_role=ActorRole.AGENT,
            skill_name=routine.skill if routine is not None else None,
            input_payload=user_message.encode("utf-8") if isinstance(user_message, str) else None,
            output_payload=assistant_response.encode("utf-8") if isinstance(assistant_response, str) else None,
            metadata={
                "per_llm_audit": True,
                "customer": customer,
                "session_id": session_id,
                "model": model,
                "platform": platform,
                **_routine_facts(routine),
            },
        )
    )


def emit_subagent_stop_event(
    writer: AuditLogWriter,
    *,
    customer: str,
    session_id: str,
    parent_session_id: str | None,
    child_role: str,
    child_status: str,
    duration_ms: int | None,
    task_id: str = "",
    skill_name: str | None = None,
) -> str:
    """One ``SUBAGENT_STOPPED`` row: a delegated child finished, however it ended."""
    metadata: dict[str, Any] = {
        "per_subagent_audit": True,
        "customer": customer,
        "child_role": child_role,
        "child_status": child_status,
        "session_id": session_id,
    }
    if parent_session_id:
        metadata["parent_session_id"] = parent_session_id
    if task_id:
        metadata["task_id"] = task_id
    if duration_ms is not None:
        metadata["duration_ms"] = float(duration_ms)
    return writer.write(
        AuditEvent(
            action_type="SUBAGENT_STOPPED",
            actor="agent",
            actor_role=ActorRole.AGENT,
            skill_name=skill_name,
            metadata=metadata,
        )
    )


def emit_agent_skill_created_event(
    writer: AuditLogWriter,
    *,
    customer: str,
    session_id: str,
    skill_name_created: str,
    skill_manage_args: dict | None,
    tool_call_id: str = "",
) -> str:
    """One ``AGENT_SKILL_CREATED`` row: the agent wrote itself a skill, and the arguments it wrote it with."""
    metadata: dict[str, Any] = {
        "per_agent_skill_creation": True,
        "customer": customer,
        "session_id": session_id,
        "skill_name_created": skill_name_created,
    }
    if tool_call_id:
        metadata[CANONICAL_TOOL_CALL_KEY] = tool_call_id
    if skill_manage_args is not None:
        metadata["skill_manage_args"] = skill_manage_args
    return writer.write(
        AuditEvent(
            action_type="AGENT_SKILL_CREATED",
            actor="agent",
            actor_role=ActorRole.AGENT,
            skill_name=skill_name_created,
            metadata=metadata,
        )
    )
