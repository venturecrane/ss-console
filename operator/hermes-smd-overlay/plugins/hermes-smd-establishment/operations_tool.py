"""The operations request tool's description, schema and concern fields.

Split out of the establishment plugin's ``__init__`` (2026-12-13, the module-size
ratchet) when the tool gained the task an ask is about (``lane``,
``matter_number``, ``limit``; the broker's ``ops_concern``).
"""

from __future__ import annotations

import logging
from typing import Any

from shared import capabilities
from shared import operations_request as ops_request

#: The plugin package's own logger, so the line lands where its other lines do.
logger = logging.getLogger(__name__.rpartition(".")[0] or __name__)

_OPERATIONS_TOOL_DESCRIPTION = (
    "Pass an operations request to SMD: a change to WHEN something runs, WHICH "
    "channel it arrives on, what this Operator remembers, how much it may do on "
    "its own, or turning a routine on or off. Those are SMD changes, not yours. "
    "The request is emailed to SMD with the person's own message attached, and "
    "the tool returns the sentence to say back to them. A document a task makes, or a "
    "task's allowance, is NOT an operations request: submit the task (a spent allowance "
    "never stops one). When the ask is still about a task's document, name its kind of work and "
    "matter_number, and set limit when it is about an allowance, budget or count: the "
    "tool then refuses what SMD has nothing to decide (a seat that proceeds past its "
    "allowances, a document already delivered on that matter) and says what to do. "
    "Before saying any document is not started, missing or not done, read that kind's "
    "task status for the matter."
)

_OPERATIONS_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": (
                "One sentence saying what the person asked for, in their terms. "
                "SMD reads their original message too; this is the subject line."
            ),
        },
        "work_kind": {
            "type": "string",
            "enum": list(capabilities.WORK_KINDS),
            "description": "When the ask is about a document a task makes: that task's kind of work.",
        },
        "matter_number": {
            "type": "string",
            "description": "When the ask is about one matter's document: the firm's matter number.",
        },
        "limit": {
            "type": "boolean",
            "description": "True when the ask is about a page allowance, a budget or a count.",
        },
    },
    "required": ["summary"],
}


def concern_fields(args: dict[str, Any]) -> dict[str, Any]:
    """What the request is about when it is about a task's document; the broker validates."""
    out: dict[str, Any] = {}
    for key in ("work_kind", "matter_number"):
        value = str(args.get(key) or "").strip()
        if value:
            out[key] = value
    if args.get("limit") is True:
        out["limit"] = True
    return out


def not_recorded(recorded: Any) -> str:
    """The sentence for an ask the broker did not record: one SMD has nothing to
    decide (``ops_concern``: a limit ask on a seat that proceeds, or a document
    already delivered; the broker's message says what to do instead and nothing is
    sent), or one that could not be recorded (never emailed)."""
    if isinstance(recorded, dict) and recorded.get("refused"):
        return str(recorded.get("message") or "Nothing was passed to SMD.")
    reason = str((recorded or {}).get("error") or "the request could not be recorded")
    logger.info("hermes-smd-establishment: ops_propose refused (%s)", reason)
    return ops_request.REFUSED_REPLY.format(reason=reason)
