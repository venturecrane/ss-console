"""First-class Google Workspace tools backed by the local capability broker."""

from __future__ import annotations

import json
import logging
from typing import Any

from shared.broker_audit import write_execution
from shared.tool_registration import register_wrapped_tool
from shared.workspace_broker import GRANT_ARG, execute

logger = logging.getLogger(__name__)


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    # No `additionalProperties: false` (Hermes v1.0.1 promotion). From v1.0
    # Hermes refuses, AFTER pre_tool_call, any key a plugin's closed schema does
    # not declare (tools/arg_validation.py _closed_schema_refusal), and the
    # trust plugin's pre_tool_call adds GRANT_ARG to every workspace call, so a
    # closed schema refused every one. The handler refuses undeclared keys
    # itself instead (_handler), after taking the grant off.
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
    }


STRING = {"type": "string"}
INTEGER = {"type": "integer", "minimum": 1, "maximum": 100}
STRINGS = {"type": "array", "items": STRING}
ROWS = {"type": "array", "items": {"type": "array"}}
# A managed mailbox the Operator is authored to act on (an executive assistant's
# delegated access). Omit to act on Crane's own mailbox. The broker fail-closes
# on any value not in the authored `google_auth.managed_mailboxes`.
MAILBOX = {
    "type": "string",
    "description": (
        "Managed mailbox address to act on (the authored primary, e.g. the "
        "principal's box). Omit to use Crane's own mailbox."
    ),
}
# The "Send mail as" identity for the From header when drafting in a managed
# mailbox. Must be one of that mailbox's authored send_as identities; the broker
# refuses any other value.
SEND_AS = {
    "type": "string",
    "description": (
        "Authored 'Send mail as' identity for the From header (managed mailbox "
        "only). For a reply, use the address the message was delivered to."
    ),
}

PAGE_TOKEN = {
    "type": "string",
    "description": (
        "Pass an empty string for the first page; the answer is then an object with "
        "messages and next_page_token. Pass that token for the next page; an empty "
        "token means there are no more pages."
    ),
}

TOOLS: dict[str, tuple[str, dict[str, Any]]] = {
    "workspace_gmail_search": (
        "Search a Gmail mailbox (Crane's own, or an authored managed mailbox).",
        _schema(
            {"query": STRING, "max_results": INTEGER, "mailbox": MAILBOX, "page_token": PAGE_TOKEN},
            ["query"],
        ),
    ),
    "workspace_gmail_get": (
        "Read one Gmail message by ID.",
        _schema({"message_id": STRING, "mailbox": MAILBOX}, ["message_id"]),
    ),
    "workspace_gmail_create_draft": (
        "Create a Gmail draft without sending it (Crane's own or a managed mailbox).",
        _schema(
            {
                "to": STRING,
                "subject": STRING,
                "body": STRING,
                "thread_id": STRING,
                "mailbox": MAILBOX,
                "from": SEND_AS,
            },
            ["to", "subject", "body"],
        ),
    ),
    "workspace_gmail_modify": (
        "Add or remove Gmail labels.",
        _schema(
            {
                "message_id": STRING,
                "add_label_ids": STRINGS,
                "remove_label_ids": STRINGS,
                "mailbox": MAILBOX,
            },
            ["message_id"],
        ),
    ),
    "workspace_gmail_archive": (
        "Archive a Gmail message.",
        _schema({"message_id": STRING, "mailbox": MAILBOX}, ["message_id"]),
    ),
    "workspace_calendar_list": (
        "List Google Calendar events.",
        _schema(
            {
                "calendar_id": STRING,
                "time_min": STRING,
                "time_max": STRING,
                "query": STRING,
                "max_results": INTEGER,
            }
        ),
    ),
    "workspace_calendar_get": (
        "Read one Google Calendar event.",
        _schema({"event_id": STRING, "calendar_id": STRING}, ["event_id"]),
    ),
    "workspace_calendar_create_draft": (
        "Create a tentative event with no attendees or notifications.",
        _schema(
            {
                "title": STRING,
                "start": STRING,
                "end": STRING,
                "description": STRING,
                "location": STRING,
                "calendar_id": STRING,
            },
            ["title", "start", "end"],
        ),
    ),
    "workspace_calendar_update_draft": (
        "Update an event without sending notifications.",
        _schema(
            {
                "event_id": STRING,
                "calendar_id": STRING,
                "title": STRING,
                "start": STRING,
                "end": STRING,
                "description": STRING,
                "location": STRING,
            },
            ["event_id"],
        ),
    ),
    "workspace_drive_list": (
        "List Google Drive files.",
        _schema({"folder_id": STRING, "query": STRING, "max_results": INTEGER}),
    ),
    "workspace_drive_get": (
        "Read Google Drive file metadata.",
        _schema({"file_id": STRING}, ["file_id"]),
    ),
    "workspace_drive_export": (
        "Export a Google Drive file.",
        _schema({"file_id": STRING, "mime_type": STRING}, ["file_id"]),
    ),
    "workspace_docs_create": (
        "Create a Google Doc.",
        _schema({"title": STRING, "content": STRING}, ["title"]),
    ),
    "workspace_docs_get": (
        "Read a Google Doc.",
        _schema({"document_id": STRING}, ["document_id"]),
    ),
    "workspace_docs_append": (
        "Append text to a Google Doc.",
        _schema({"document_id": STRING, "text": STRING}, ["document_id", "text"]),
    ),
    "workspace_sheets_create": (
        "Create a Google Sheet.",
        _schema({"title": STRING}, ["title"]),
    ),
    "workspace_sheets_get_values": (
        "Read values from a Google Sheet range.",
        _schema({"spreadsheet_id": STRING, "range": STRING}, ["spreadsheet_id", "range"]),
    ),
    "workspace_sheets_update_values": (
        "Write values to a Google Sheet range.",
        _schema(
            {
                "spreadsheet_id": STRING,
                "range": STRING,
                "values": ROWS,
                "value_input_option": {
                    "type": "string",
                    "enum": ["RAW", "USER_ENTERED"],
                },
            },
            ["spreadsheet_id", "range", "values"],
        ),
    ),
}


def _handler(operation: str):
    declared = frozenset({**TOOLS, **TRASH_TOOLS}[operation][1]["properties"])

    def handle(args: dict[str, Any], **_: Any) -> str:
        grant = args.get(GRANT_ARG)
        if not isinstance(grant, str) or not grant:
            raise PermissionError("Workspace broker grant missing")
        payload = {key: value for key, value in args.items() if key != GRANT_ARG}
        unknown = sorted(set(payload) - declared)
        if unknown:
            raise ValueError(
                f"{', '.join(unknown)}: not a parameter of {operation}. The tool was NOT "
                f"invoked. Valid parameters: {', '.join(sorted(declared))}."
            )
        response = execute(operation, payload, grant)
        receipt = response.get("receipt")
        if not isinstance(receipt, dict):
            raise RuntimeError("Workspace broker response missing receipt")
        write_execution(operation=operation, receipt=receipt)
        return json.dumps(response.get("result"), ensure_ascii=False)

    return handle


#: Trash a whole thread (the broker's ``threads.trash``; Gmail keeps it 30 days).
#: DESTRUCTIVE in ``shared/action_classes.py``. Registered ONLY on a seat that
#: keeps a mailbox, i.e. lists the ``mailbox-keeper`` skill enabled, so no other
#: seat's tool menu changes (tests/test_authored_seat_registration_unchanged.py).
#: It is not in the activation hook's required set for the same reason.
TRASH_TOOL = "workspace_gmail_trash_thread"
TRASH_TOOLS: dict[str, tuple[str, dict[str, Any]]] = {
    TRASH_TOOL: (
        "Move one whole Gmail thread to Trash (recoverable for 30 days).",
        _schema({"thread_id": STRING, "mailbox": MAILBOX}, ["thread_id"]),
    ),
}
KEEPER_SKILL = "mailbox-keeper"


def _keeps_a_mailbox() -> bool:
    """True only when the seat's config lists ``mailbox-keeper`` and does not
    disable it. A config this process cannot read registers nothing extra:
    the closed side of "could not tell"."""
    from shared.customer_config import CustomerConfig

    try:
        personas = CustomerConfig.from_volume().raw.get("personas")
    except Exception:  # noqa: BLE001 - unreadable registers no extra tool
        return False
    for persona in personas if isinstance(personas, list) else []:
        skills = persona.get("skills") if isinstance(persona, dict) else None
        for skill in skills if isinstance(skills, list) else []:
            if (
                isinstance(skill, dict)
                and skill.get("name") == KEEPER_SKILL
                and skill.get("enabled") is not False
            ):
                return True
    return False


def register(ctx: Any) -> None:
    """Register every reviewed Workspace operation as its own Hermes tool."""
    tools = dict(TOOLS)
    if _keeps_a_mailbox():
        tools.update(TRASH_TOOLS)
    for name, (description, schema) in tools.items():
        register_wrapped_tool(
            ctx,
            name=name,
            toolset="workspace",
            schema=schema,
            handler=_handler(name),
            requires_env=["SMD_WORKSPACE_BROKER_SOCKET"],
            description=description,
            emoji="",
        )
    logger.info("hermes-smd-workspace registered %d mediated tools", len(tools))
