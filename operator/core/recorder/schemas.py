"""The words the Record is written in: the action types, who acted, the event a writer is handed, and the list of skills
the agent made for itself.

The Record's own table is ``core.recorder.table``.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

#: Every type a ledger can hold, whoever writes it. The console shows an unknown one as a warning, so a new type goes in
#: ``contracts/audit-action-type-producers.json`` and the console's list in the same change.
ACCEPTED_ACTION_TYPES: frozenset[str] = frozenset(
    {
        # Drafts.
        "DRAFT_CREATED",
        "DRAFT_APPROVED",
        "DRAFT_REJECTED",
        "DRAFT_EXPIRED",
        # Memory rules.
        "MEMORY_RULE_ADDED",
        "MEMORY_RULE_EDITED",
        "MEMORY_RULE_DELETED",
        # A skill's limit, and whether the Operator may use it at all.
        "TRUST_PROMOTED",
        "TRUST_DEMOTED",
        "SKILL_ENABLED",
        "SKILL_DISABLED",
        # Whether a routine is scheduled, which is not whether its skill is allowed: a seat can have every skill and no routine.
        # Written for a change only, since every boot makes every job again.
        "ROUTINE_ENABLED",
        "ROUTINE_DISABLED",
        # The Operator stopped and started.
        "AGENT_STOPPED",
        "AGENT_RESUMED",
        # Connectors.
        "CONNECTOR_BOUND",
        "CONNECTOR_UNBOUND",
        "CONNECTOR_AUTH_EXPIRED",
        "CONNECTOR_AUTH_RESTORED",
        "CONNECTOR_TOKEN_REFRESHED",
        "CONNECTOR_HEALTH_PROBE_FAILED",
        # The seat's settings, by digest and by which paths changed, never by content.
        "SCOPE_CHANGED",
        "CONFIG_WRITE",
        # Checks.
        "INVARIANT_VIOLATION",
        "INVARIANT_BOOT_CHECK_FAILED",
        "VOICE_GATE_PASSED",
        "VOICE_GATE_NEAR_PASS",
        "VOICE_GATE_FAILED",
        "FABRICATION_FILTER_TRIGGERED",
        "IDENTIFIER_UNVERIFIED",
        "SPEC_GATE_TRIGGERED",
        "VOICE_GATE_TRIGGERED",
        # People and compliance.
        "RBAC_EVENT",
        "COMPLIANCE_PACKET_EXPORTED",
        "ESCALATION_FIRED",
        "ESCALATION_ACKNOWLEDGED",
        # A seat's end.
        "DECOMMISSION_INITIATED",
        "DECOMMISSION_DRAIN_COMPLETE",
        "DECOMMISSION_FINAL",
        # The observers' proposals.
        "HONCHO_OBSERVATION",
        "HONCHO_PROMOTION",
        "HONCHO_DISMISSAL",
        "CURATOR_DRAFT",
        "CURATOR_PROMOTION",
        "CURATOR_DISMISSAL",
        # What the seat's hooks see.
        "LLM_TURN_COMPLETED",
        "TOOL_CALL_COMPLETED",
        "SUBAGENT_STOPPED",
        "SUBAGENT_INCOMPLETE",
        "AGENT_SKILL_CREATED",
        # The Broker's mediated calls: the decision, then the act.
        "BROKER_DECISION_ALLOWED",
        "BROKER_EXECUTED",
        # Mail and webhooks in: where each came from and whether it was verified, never what it said.
        "WEBHOOK_ROUTED",
        "INBOUND_RECEIVED",
        "WEBHOOK_SUPPRESSED",
        # Replies out. MATTER_UNRESOLVED is no longer written; old rows hold it.
        "REPLY_SENT",
        "REPLY_HELD",
        "REPLY_FAILED",
        "MATTER_UNRESOLVED",
        "CONFIRM_SEND_DISPATCHED",
        "CONFIRM_SEND_FAILED",
        # What a person at the firm asks to have changed: corrections, establishment, rules. RULE_REQUEST_NOTIFIED is no longer
        # written; old rows hold it.
        "CORRECTION_PROPOSED",
        "RULE_PROPOSED",
        "ESTABLISHMENT_SUBMITTED",
        "ESTABLISHMENT_RESULT",
        "RULE_REQUEST_NOTIFIED",
        "RULE_DECLINED",
        "RULE_LAPSED",
        # What only SMD can change: the ask, SMD's answer (and whether a reason was given), and a week with none.
        "OPS_REQUEST_RECORDED",
        "OPS_REQUEST_RESOLVED",
        "OPS_REQUEST_LAPSED",
        # Whether a finished task was proven to have been delivered, and a stopped one that gets no hand filing.
        "DELIVERY_PROOF_FAILED",
        "DELIVERY_PROVEN",
        "HAND_FILING_NONE",
    }
)


class ActorRole(str, enum.Enum):
    """What the one who acted was at the time."""

    PRINCIPAL = "principal"
    OPERATOR = "operator"
    COMPLIANCE = "compliance"
    AGENT = "agent"
    CAPTAIN = "captain"


@dataclass(frozen=True)
class AuditEvent:
    """One thing that happened, as a writer is handed it. A ``*_payload`` is digested and never stored."""

    action_type: str
    actor: str  # "agent", "captain" or a person's id
    actor_role: ActorRole | None = None
    skill_name: str | None = None
    matter_ref: str | None = None
    input_payload: bytes | None = None
    output_payload: bytes | None = None
    diff_payload: bytes | None = None
    trust_ceiling: str | None = None
    metadata: dict | None = None


#: The skills the agent made for itself, one row for each body (``core.recorder.skill_capture`` writes them).
AGENT_SKILLS_INVENTORY_DDL: str = """
CREATE TABLE IF NOT EXISTS agent_skills_inventory (
    customer_slug       TEXT NOT NULL,
    persona_slug        TEXT NOT NULL,
    skill_name          TEXT NOT NULL,
    skill_content_hash  TEXT NOT NULL,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    source_turn_id      TEXT NOT NULL,
    archived_at         TEXT,
    archived_reason     TEXT,
    removed_at          TEXT,
    removed_by          TEXT,
    r2_key              TEXT,
    r2_status           TEXT NOT NULL DEFAULT 'unknown'
        CHECK (r2_status IN ('unknown', 'pending', 'persisted', 'failed')),
    r2_write_error      TEXT,
    PRIMARY KEY (customer_slug, persona_slug, skill_name, skill_content_hash)
);
"""

AGENT_SKILLS_INVENTORY_ACTIVE_INDEX_DDL: str = """
CREATE INDEX IF NOT EXISTS agent_skills_inventory_active
    ON agent_skills_inventory (persona_slug, created_at)
    WHERE archived_at IS NULL AND removed_at IS NULL;
"""

AGENT_SKILLS_INVENTORY_BY_PERSONA_INDEX_DDL: str = """
CREATE INDEX IF NOT EXISTS agent_skills_inventory_by_persona
    ON agent_skills_inventory (persona_slug, created_at);
"""

AGENT_SKILLS_INVENTORY_BY_HASH_INDEX_DDL: str = """
CREATE INDEX IF NOT EXISTS agent_skills_inventory_by_hash
    ON agent_skills_inventory (skill_content_hash);
"""

AGENT_SKILLS_INVENTORY_R2_PENDING_INDEX_DDL: str = """
CREATE INDEX IF NOT EXISTS agent_skills_inventory_r2_pending
    ON agent_skills_inventory (r2_status, created_at)
    WHERE r2_status IN ('pending', 'failed');
"""

AUDIT_PLUGIN_DDLS: tuple[str, ...] = (
    AGENT_SKILLS_INVENTORY_DDL,
    AGENT_SKILLS_INVENTORY_ACTIVE_INDEX_DDL,
    AGENT_SKILLS_INVENTORY_BY_PERSONA_INDEX_DDL,
    AGENT_SKILLS_INVENTORY_BY_HASH_INDEX_DDL,
    AGENT_SKILLS_INVENTORY_R2_PENDING_INDEX_DDL,
)
