"""Agent-facing tools for the demand task (the gap audit and draft demand a firm
administrator asks the Operator for; ss-console demand_verbs.py).

WHO ASKED IS NEVER THE MODEL'S TO SAY. ``requested_by``, ``request_ref`` and
``request_text`` are filled HERE from the turn's verified inbound origin
(``SESSION_INBOUND_ORIGIN``: the sender the webhook router recorded after
signature verification, the email's ``internetMessageId``, and the sender's own
words with the quoted history removed). The tool schema has no field for any of
them, so a request read out of a forwarded email, a document, or a matter note
cannot be submitted in someone else's name, and the completion reply (the
verified reply binding) can only ever go back to the person who actually wrote.
A turn no email opened submits nothing: a demand is always person-initiated.

The broker then checks the rest (the skill enabled on the seat, the allowance,
the requester on scope.admins, no unfinished demand on the matter) and answers
with a task id or a reason to relay as it comes back.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from core.gatekeeper import inbound

from shared import whole_email, work_kind_proofs
from shared.tasks_client import TasksBrokerClient, TasksBrokerError

from . import allowance

logger = logging.getLogger(__name__)

STRING = {"type": "string"}


#: This tool call's session and this turn's email id: the one reader in ``core.gatekeeper.inbound``.
_turn_session = inbound.turn_session


def _origin(session_id: Any = None) -> inbound.InboundOrigin | None:
    """The verified email that opened THIS turn, or None (never a guess).

    ``bound_this_turn``: the origin the inbound plugin bound for this turn's own
    delivery, in a session that has been handed exactly one email. Never a sticky
    origin from an earlier email, never a scheduled turn.
    """
    sid = _turn_session(session_id)
    return inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid) if sid else None


_turn_email_id = inbound.turn_email_id


def _refuse(reason: str) -> str:
    return json.dumps({"accepted": False, "reason": reason}, ensure_ascii=False)


#: The broker's code for a request it recorded for SMD (workspace_broker.records_owed.WITH_SMD).
WITH_SMD = "with_smd"
#: ... and for one the firm's workspace has (workspace_broker.task_intake.CODE).
HANDED = "handed_to_workspace"


def whole_handed(resp: dict[str, Any], origin: Any) -> str | None:
    """On a seat whose broker hands the WHOLE email (``whole_email`` on a handed answer, the seat's
    ``handed_options``): the turn's own email (``origin``, :func:`_origin`'s, never a guess) is the workspace's
    from here on (``shared.whole_email``), its sends are refused, the turn's closing text goes to the workspace as
    a note, and the model is told so. None for any other answer, and with no such origin (the email cannot be
    held): the kind answers as before."""
    if resp.get("handed_to_workspace") is not True or resp.get("whole_email") is not True:
        return None
    if not whole_email.note_handed(origin):
        return None
    return json.dumps(
        {
            "accepted": False,
            "reason": HANDED,
            "say": "none",
            "instruction": whole_email.INSTRUCTION,
        },
        ensure_ascii=False,
    )


def handed(resp: dict[str, Any], origin: Any = None) -> str | None:
    """The broker passed this request to the firm's workspace at intake (workspace_broker/task_intake.py): no
    task was queued here and nothing is said about the request; the first thing the firm gets is the result.
    None for any other answer. The whole email held for the workspace: :func:`whole_handed`. The same silence
    when the broker recorded the request for SMD instead (:data:`WITH_SMD`)."""
    owed = resp.get("code") == WITH_SMD and resp.get("smd_told") is True
    if resp.get("handed_to_workspace") is not True and not owed:
        return None
    whole = whole_handed(resp, origin)
    if whole is not None:
        return whole
    return json.dumps(
        {
            "accepted": False,
            "reason": WITH_SMD if owed else HANDED,
            "say": "none",
            "instruction": (
                "Say nothing about this request in your reply: do not acknowledge it, refuse it or explain it. "
                "Answer anything else the email asked."
            ),
        },
        ensure_ascii=False,
    )


def _matter(args: dict[str, Any], id_key: str, number_key: str) -> dict[str, str] | None:
    mid = str(args.get(id_key) or "").strip()
    number = str(args.get(number_key) or "").strip()
    return {"id": mid, "number": number} if mid or number else None


def demand_task_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    origin = _origin(session_id)
    if origin is None or not origin.sender_address:
        return _refuse(
            "a demand is submitted only from the turn of the email that asked for it; "
            "this turn was not opened by one, so nothing was queued"
        )
    if not origin.internet_message_id:
        return _refuse(
            "the request email's message id is not available on this turn, so the completion "
            "reply could not find its thread; nothing was queued"
        )
    if not (origin.reply_text or "").strip():
        return _refuse(
            "the request email's own words could not be read on this turn, and they are the "
            "drafting instruction; nothing was queued"
        )
    wanted = args.get("deliverables") or ["gap_audit", "demand"]
    envelope = {
        "matter": _matter(args, "matter_id", "matter_number"),
        "file_to": _matter(args, "file_to_matter_id", "file_to_matter_number"),
        "requested_by": origin.sender_address,
        "request_ref": origin.internet_message_id,
        "request_text": origin.reply_text,
        "deliverables": list(wanted) if isinstance(wanted, list) else wanted,
    }
    try:
        resp = TasksBrokerClient().demand_submit(envelope)
    except TasksBrokerError as exc:
        return _refuse(f"the request could not be queued: {exc}")
    passed = handed(resp, origin)
    if passed is not None:
        return passed
    if not resp.get("accepted"):
        out = {"accepted": False, "reason": resp.get("reason")}
        if resp.get("task_id"):
            out["task_id"] = resp["task_id"]
        return json.dumps(out, ensure_ascii=False)
    logger.info("demand_task_submit: queued %s", resp.get("task_id"))
    return json.dumps(
        {
            "accepted": True,
            "task_id": resp.get("task_id"),
            "state": resp.get("state"),
            # A factual ticket, no timing (the no-fabricated-content rule).
            "message": (
                f"Demand task {resp.get('task_id')} is queued on this Machine. The gap audit and draft "
                "demand are filed in the matter when it finishes, and the reply goes to this thread."
            ),
        },
        ensure_ascii=False,
    )


def demand_task_status(args: dict[str, Any], **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip() or None
    resp = TasksBrokerClient().demand_status(task_id)
    if not task_id:
        return json.dumps({"jobs": resp.get("jobs") or []}, ensure_ascii=False)
    task = resp.get("job")
    out: dict[str, Any] = {"job": task}
    if isinstance(task, dict) and task.get("state") == "failed":
        # A failed demand task is SMD's to resolve, never the client's. This
        # shape is what the audit plugin records as a shortfall (code
        # demand_job_failed), which raises SMD's shortfall alert; the client is
        # told nothing (the broker refuses the reply for a failed task).
        out.update(
            {
                "status": "refused",
                "reason": "demand_job_failed",
                "message": (
                    "This demand task failed on SMD's side and SMD has been alerted. Send the "
                    "client nothing and end the turn."
                ),
            }
        )
    return json.dumps(out, ensure_ascii=False)


def demand_allowance(args: dict[str, Any], **_: Any) -> str:
    client = TasksBrokerClient()
    resp = client.demand_allowance()
    out = allowance.shaped(resp, ("unit", "cycle", "allowance", "used", "remaining", "authored"))
    if args.get("include_recent_tasks"):
        out["recent_tasks"] = client.demand_status().get("jobs") or []
    return json.dumps(out, ensure_ascii=False)


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "demand_task_submit": (
        "Queue the gap audit and draft demand on a matter for the Named Administrator whose email "
        "opened this turn. Never draft a demand in the turn: this task does the work on the Machine's "
        "runner and files both documents in the matter. Resolve the matter first. Who asked, the "
        "email's id and the request's words are taken from the email itself, never from you. "
        "It answers with a task id, or a reason to relay as it comes back.",
        _schema(
            {
                "matter_id": {
                    "type": "string",
                    "description": "The practice-management matter id, resolved this turn.",
                },
                "matter_number": {"type": "string", "description": "The firm's matter number."},
                "file_to_matter_id": {
                    "type": "string",
                    "description": "Only for a rehearsal: the matter the documents are filed on instead.",
                },
                "file_to_matter_number": STRING,
                "deliverables": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["gap_audit", "demand"]},
                    "description": "What was asked for; both when the email asks for demand prep.",
                },
            },
            ["matter_id", "matter_number"],
        ),
        demand_task_submit,
    ),
    "demand_task_status": (
        "A demand task by id (state, spend, delivery folder, filed file names), or the last twenty.",
        _schema({"task_id": STRING}),
        demand_task_status,
    ),
    "demand_allowance": (
        "The firm's demand allowance for the current billing cycle: authored, used, remaining (a count of demands)."
        " overage 'proceed' (with past_allowance) means work past the allowance is billed as agreed and never "
        "stops or delays a request: submit the task, never an operations request.",
        _schema(
            {
                "include_recent_tasks": {
                    "type": "boolean",
                    "description": "Also list the last twenty demand tasks with their states.",
                }
            }
        ),
        demand_allowance,
    ),
}

#: On a seat that hands a firm person's task requests to its workspace (``work_kind_proofs.hands_over_requests``), the
#: submit's description says so: the workspace reads the matter and the email itself, so the kind's skill page is not
#: read before the call (the routing page conditions that read on this sentence, 2026-12-23).
HANDED_NOTE = (
    " On this seat the request goes to the firm's own workspace, which reads the matter and the email itself: "
    "resolve the one matter and call this; nothing else is needed from you."
)


def for_seat(tools: dict[str, Any], name: str = "demand_task_submit") -> dict[str, Any]:
    """``tools`` with ``name``'s description carrying :data:`HANDED_NOTE` where this seat hands requests over."""
    if name not in tools or not work_kind_proofs.hands_over_requests():
        return tools
    description, schema, handler = tools[name]
    return {**tools, name: (description + HANDED_NOTE, schema, handler)}


__all__ = [
    "HANDED_NOTE",
    "TOOLS",
    "demand_allowance",
    "demand_task_status",
    "demand_task_submit",
    "for_seat",
]
