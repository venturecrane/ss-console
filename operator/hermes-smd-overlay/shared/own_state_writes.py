"""Which writes act for the firm, and which only keep the Operator's own state (2026-12-22).

A tool the registry classes as a write (``shared.action_classes``: ``INTERNAL_WRITE``, ``COMMITMENT``,
``DESTRUCTIVE``) either acts for the firm or only keeps the Operator's own place. The registry's classes do not
tell the two apart, so this module decides it, by what the tool writes:

* **Acts for the firm**: anything that lands in the firm's systems or work, or that someone at the firm or SMD is
  given: a file, note, task, matter field or calendar entry on its systems; a mail, message or invitation drafted
  or sent; a job queued or cancelled; a rule, setting, reminder or request the firm asked for.
* **The Operator's own state**: what only the Operator itself reads back, and nobody asked for: its scratch files,
  to-do list, memory and preferences, its own records and counters, its ledgers of corrections, escalations and
  verdicts, its help-guide marks, a job's idempotency journal.

Hermes's own tools are decided by Hermes: its registry's ``core_tool_names`` (``tools/toolsets.py``
``_HERMES_CORE_TOOLS`` in the pinned Hermes, read live by :func:`agents_own_tools`) are the agent's own. A
connector's tool (``mcp_*``) is an act by rule, since a connector writes on a system outside the Operator, unless
it is in :data:`OWN_STATE_WRITES` because it writes only the Operator's own store. Every other write tool is in
exactly one of the two sets below, and ``tests/test_whole_email_hold.py`` fails when a write-class tool in the
registry is in neither (or in both), so a new tool is decided when it is classed, never forgotten. One in neither
counts as an act (how the count worked before) until it is.

Read by ``shared.whole_email``: a turn's count of outside-text reads starts again only after an act for the firm
(:func:`acts_for_the_firm`), so a turn that touches only its own state between reads still reaches the bound.
"""

from __future__ import annotations

from shared.action_classes import ActionClass, classify_tool

_WRITE_CLASSES = frozenset(
    {ActionClass.INTERNAL_WRITE, ActionClass.COMMITMENT, ActionClass.DESTRUCTIVE}
)

#: Write-class tools that keep only the Operator's own state (the module's rule), each by what it writes.
OWN_STATE_WRITES = frozenset(
    {
        "todo",  # Hermes's to-do list, under its name before ``todo_list``
        "remember",  # a fact in the turn's own space memory
        "record_peer_preference",  # a person's preference in the seat's own memory
        "record_store_write",  # a record in the seat's own managed store
        "tone_check",  # the count of misses a tone check found, in the person's progress record
        "training_record",  # a representative's progress record (ids and counts)
        "correction_capture",  # one row in the broker's append-only corrections ledger
        "reply_verdicts",  # casework rows; any task write it queues is gated again as that tool
        "escalation_append",  # the escalation ledger
        "escalation_reply_ack",  # an ``acked`` row in the escalation ledger
        "operator_help_note",  # a hashed offered/helped mark in the seat's help state
        "operator_help_guide_update",  # the order of SMD's tip ids in the seat's help state
        "operator_help_guide_undo",  # the same, put back
        "job_record_sideeffect",  # a background job's idempotency journal
        "mcp_reference_record",  # the reference connector's own in-process store (a platform probe)
    }
)

#: Write-class tools that act for the firm (the module's rule), outside Hermes's own tools and the connectors.
ACTS_FOR_THE_FIRM = frozenset(
    {
        # Mail, messages and invitations drafted or sent for someone.
        "agentmail:create_draft",
        "agentmail:update_draft",
        "email_create_draft",
        "email_delete_draft",
        "email_update_draft",
        "sms_create_draft",
        "partner_message_send",
        "invite_code_issue",
        "reply_bind",  # names the email a reply answers: the reply plugin treats it as the start of that reply
        "workspace_gmail_create_draft",
        "workspace_gmail_archive",
        "workspace_gmail_modify",
        "workspace_gmail_trash_thread",
        # Calendars.
        "calendar_create_event_draft",
        "calendar_invite_cancel",
        "calendar_invite_create",
        "calendar_invite_update",
        "calendar_propose_time",
        "calendar_respond_invitation_draft",
        "workspace_calendar_create_draft",
        "workspace_calendar_update_draft",
        # The firm's practice-management system, documents and sheets.
        "practice_management_create_note",
        "practice_management_create_task_draft",
        "practice_management_open_matter_draft",
        "practice_management_update_matter_field",
        "workspace_docs_append",
        "workspace_docs_create",
        "workspace_sheets_create",
        "workspace_sheets_update_values",
        # Jobs queued or cancelled on the firm's work.
        "demand_job_submit",
        "drafting_job_add_to_request",
        "drafting_job_submit",
        "library_setup_choose",
        "library_setup_submit",
        "litigation_job_submit",
        "medchron_job_submit",
        "records_job_submit",
        "staff_reassign",
        "staff_reassign_move",
        "job_cancel",
        # Rules, settings, reminders and requests the firm asked for.
        "establish_propose",
        "establish_stage_document",
        "establish_submit",
        "establish_undo",
        "operations_request",
        "couples_settings_change",
        "reminder_set",
    }
)


def agents_own_tools() -> frozenset[str]:
    """Hermes's own built-in tools, from its live registry; empty when it cannot be read."""
    try:
        from tools.registry import registry
    except ImportError:
        return frozenset()
    found = getattr(registry, "core_tool_names", None)
    return frozenset(str(n).lower() for n in found) if found else frozenset()


def write_class(tool_name: str) -> bool:
    """A tool the registry classes as a write; False for a banned or unclassifiable name."""
    try:
        return classify_tool(tool_name).action_class in _WRITE_CLASSES
    except Exception:  # noqa: BLE001 - a banned or unclassifiable name is not a write this module decides
        return False


def acts_for_the_firm(tool_name: str) -> bool:
    """A write that acts for the firm (the module's rule): a write-class tool that is neither one of the
    Operator's own-state writes nor one of Hermes's own tools."""
    name = str(tool_name or "").strip().lower()
    return (
        write_class(tool_name) and name not in OWN_STATE_WRITES and name not in agents_own_tools()
    )


__all__ = [
    "ACTS_FOR_THE_FIRM",
    "OWN_STATE_WRITES",
    "acts_for_the_firm",
    "agents_own_tools",
    "write_class",
]
