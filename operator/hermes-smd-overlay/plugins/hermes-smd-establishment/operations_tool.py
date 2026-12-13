"""The operations request tool's description, schema and concern fields.

Split out of the establishment plugin's ``__init__`` (2026-12-13, the module-size
ratchet) when the tool gained the job an ask is about (``lane``,
``matter_number``, ``limit``; the broker's ``ops_concern``).
"""

from __future__ import annotations

from typing import Any

from shared import capabilities

_OPERATIONS_TOOL_DESCRIPTION = (
    "Pass an operations request to SMD: a change to WHEN something runs, WHICH "
    "channel it arrives on, what this Operator remembers, how much it may do on "
    "its own, or turning a routine on or off. Those are SMD changes, not yours. "
    "The request is emailed to SMD with the person's own message attached, and "
    "the tool returns the sentence to say back to them. A document a job makes, or a "
    "job's allowance, is NOT an operations request: submit the job (a spent allowance "
    "never stops one). When the ask is still about a job's document, name its lane and "
    "matter_number, and set limit when it is about an allowance, budget or count: the "
    "tool then refuses what SMD has nothing to decide (a seat that proceeds past its "
    "allowances, a document already delivered on that matter) and says what to do. "
    "Before saying any document is not started, missing or not done, read that lane's "
    "job status for the matter."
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
        "lane": {
            "type": "string",
            "enum": list(capabilities.JOB_LANES),
            "description": "When the ask is about a document a job makes: that job's lane.",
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
    """What the request is about when it is about a job's document; the broker validates."""
    out: dict[str, Any] = {}
    for key in ("lane", "matter_number"):
        value = str(args.get(key) or "").strip()
        if value:
            out[key] = value
    if args.get("limit") is True:
        out["limit"] = True
    return out
