"""Agent-facing tools for the litigation status task (the firm's litigation
status list, re-read from the matters and filed as a workbook; ss-console
litigation_verbs.py).

The drafting task's shape (drafting.py). WHO ASKED IS NEVER THE MODEL'S TO SAY:
``requester``, ``message_ref`` and ``request_text`` are filled HERE from the
turn's verified inbound origin; the tool schema has no field for any of them.
A turn no email opened submits nothing. The scheduled run is not submitted
here at all: the seat's pre_run peer submits it to the broker directly, with
the requester the firm authored.

The model reads which report the email asks for, and whether it asks for the
court-paper columns alone, and passes each with the person's exact words; the
broker checks the words are in the email. It also chooses the scope: ``mine`` (the asker's own files; who that is
comes from the email, never the model), the attorneys or paralegals whose
files the list covers, by name (the broker resolves each against the firm's
authored lists and refuses a name it cannot; one side named covers every
matter they hold any staff role on), or the whole firm. Both sides named: only
the matters where both hold. The broker checks the rest (the skill enabled,
the requester on scope.admins, the filing target, no unfinished litigation task
for that scope, the monthly cap) and answers with a task id or a reason to relay
as it comes back.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from shared.tasks_client import TasksBrokerClient, TasksBrokerError

from .demand import STRING, _origin, _refuse, _schema, handed

logger = logging.getLogger(__name__)

MAX_ATTORNEYS = 20
MAX_PARALEGALS = 20
MAX_NAME_CHARS = 100
#: The scope keys a turn may name, each with its cap.
_NAMED = (("attorneys", MAX_ATTORNEYS), ("paralegals", MAX_PARALEGALS))
#: What the email asks for, as the model read it, with the person's words (the broker's ``litigation_asked``).
_ASKED = ("report", "report_words", "workbooks", "columns", "columns_words")
#: What the status read projects: states and counts. Never spend, never a
#: matter fact: the completion reply carries counts only.
_STATUS_KEYS = (
    "task_id",
    "state",
    "stage",
    "matters_total",
    "matters_reread",
    "flags_new",
    # The reply the bind will enforce, rendered by the broker (fixed_wording).
    "reply_text",
    "reply_texts",
)


def _names(key: str, names: Any, cap: int) -> list[str] | str:
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return f"{key} must be a list of names; nothing was queued"
    cleaned = [" ".join(n.split()) for n in names]
    if any(not n or len(n) > MAX_NAME_CHARS for n in cleaned) or len(cleaned) > cap:
        return (
            f"{key} must be 1 to {cap} non-empty names of at most "
            f"{MAX_NAME_CHARS} characters; nothing was queued"
        )
    return list(dict.fromkeys(cleaned))


def _scope(args: dict[str, Any]) -> dict[str, Any] | str:
    """The broker scope for the tool's arguments, or a refusal sentence.

    ``mine`` ("my cases", "every file I'm tagged on") is the requester's own
    files: the broker passes the verified sender, never a name the model
    chose, and the runner finds them in the firm's staff list by email. One
    side named, or ``mine``, is every matter those people hold any staff role
    on. Attorneys and paralegals named together: the broker keeps only the
    matters where both hold (one of the paralegals assisting, one of the
    attorneys responsible)."""
    given = {key: args.get(key) for key, _cap in _NAMED if args.get(key) not in (None, [])}
    mine = args.get("mine") is True
    if args.get("all") and (given or mine):
        return (
            "ask for your own cases, name attorneys or paralegals, or ask for all of the firm's "
            "cases, not more than one; nothing was queued"
        )
    if not given and not mine:
        return {"all": True}
    out: dict[str, Any] = {"mine": True} if mine else {}
    for key, cap in _NAMED:
        if key in given:
            names = _names(key, given[key], cap)
            if isinstance(names, str):
                return names
            out[key] = names
    return out


def litigation_task_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    origin = _origin(session_id)
    if origin is None or not origin.sender_address:
        return _refuse(
            "a litigation status list is submitted only from the turn of the email that asked "
            "for it; this turn was not opened by one, so nothing was queued"
        )
    if not origin.internet_message_id:
        return _refuse(
            "the request email's message id is not available on this turn, so the completion "
            "reply could not find its thread; nothing was queued"
        )
    if not (origin.reply_text or "").strip():
        return _refuse(
            "the request email's own words could not be read on this turn; nothing was queued"
        )
    scope = _scope(args if isinstance(args, dict) else {})
    if isinstance(scope, str):
        return _refuse(scope)
    envelope = {
        "trigger": "request",
        "requester": origin.sender_address,
        "message_ref": origin.internet_message_id,
        "request_text": origin.reply_text,
        "scope": scope,
        "asked": {k: args[k] for k in _ASKED if args.get(k)},
    }
    try:
        resp = TasksBrokerClient().litigation_submit(envelope)
    except TasksBrokerError as exc:
        return _refuse(f"the request could not be queued: {exc}")
    passed = handed(resp, origin)
    if passed is not None:
        return passed
    accepted = resp.get("accepted") if "accepted" in resp else bool(resp.get("task_id"))
    if not accepted:
        out = {"accepted": False, "reason": resp.get("reason")}
        if resp.get("task_id"):
            out["task_id"] = resp["task_id"]
        return json.dumps(out, ensure_ascii=False)
    logger.info("litigation_task_submit: queued %s", resp.get("task_id"))
    return json.dumps(
        {
            "accepted": True,
            "task_id": resp.get("task_id"),
            "state": resp.get("state"),
            # A factual ticket, no timing (the no-fabricated-content rule).
            "message": (
                f"Litigation status task {resp.get('task_id')} is queued on this Machine. The "
                "workbook is filed when it finishes, and the reply goes to this thread."
            ),
        },
        ensure_ascii=False,
    )


def _project(task: Any) -> dict[str, Any] | None:
    if not isinstance(task, dict):
        return None
    out = {k: task.get(k) for k in _STATUS_KEYS if k in task}
    f = task.get("file")
    out["file"] = {"name": f.get("name"), "size": f.get("size")} if isinstance(f, dict) else None
    return out


def litigation_task_status(args: dict[str, Any], **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return json.dumps({"job": None, "reason": "task_id is required"}, ensure_ascii=False)
    resp = TasksBrokerClient().litigation_status(task_id)
    task = _project(resp.get("job") if "job" in resp else resp)
    if task is not None:
        task.setdefault("task_id", task_id)
    out: dict[str, Any] = {"job": task}
    if task is not None and task.get("state") == "failed":
        # A failed litigation task is SMD's to resolve, never the client's. This
        # shape is what the audit plugin records as a shortfall (code
        # litigation_job_failed), which raises SMD's shortfall alert; the
        # client is told nothing.
        out.update(
            {
                "status": "refused",
                "reason": "litigation_job_failed",
                "message": (
                    "This litigation status task failed on SMD's side and SMD has been alerted. "
                    "Send the client nothing and end the turn."
                ),
            }
        )
    return json.dumps(out, ensure_ascii=False)


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "litigation_task_submit": (
        "Queue one of the firm's litigation reports for the Named Administrator whose email opened "
        "this turn: the status list, the deadlines report or the discovery breakdown. Read the whole "
        "email and pass the report they want, never one they mention or say they do not want, with "
        "their exact words for it. Never compile the list in the turn: this queues a task that re-reads the "
        "litigated matters on the Machine's runner and files the workbook. Moving a colleague's cases "
        "is staff_reassign, never this. Pass mine for the "
        'asker\'s own files ("my cases"). Name the attorneys or the paralegals whose files it '
        "covers (one side named: every matter they hold any staff role on; both named: only the "
        "matters where both hold, e.g. a paralegal's files on two attorneys' cases), or leave "
        "them out (or pass all) for the whole firm. Who asked, "
        "the email's id and the request's words are taken from the email itself, never from you. "
        "It answers with a task id, or a reason to relay as it comes back.",
        _schema(
            {
                "report": {
                    "type": "string",
                    "enum": ["status", "deadlines", "discovery_breakdown"],
                    "description": (
                        "status: the list of cases in litigation and where each stands. deadlines: what is "
                        "due or set and when, across cases, or the statutes of limitations. "
                        "discovery_breakdown: the 12-section reading of every case's discovery papers, only "
                        "when they ask for that breakdown itself."
                    ),
                },
                "report_words": {
                    "type": "string",
                    "description": (
                        "The person's exact words asking for that report, copied from their email. Not "
                        "needed for the status list."
                    ),
                },
                "workbooks": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["deadlines", "statute"]},
                    "description": (
                        "For deadlines, always: deadlines for due dates, hearings and other dates; statute for "
                        "the statutes of limitations; both when they ask for both."
                    ),
                },
                "columns": {
                    "type": "string",
                    "enum": ["all", "court"],
                    "description": (
                        "For status. court only when they name the complaint, service or answers as the "
                        "things they want on the list and nothing about discovery; otherwise all."
                    ),
                },
                "columns_words": {
                    "type": "string",
                    "description": "With court: the person's exact words naming those things.",
                },
                "attorneys": {
                    "type": "array",
                    "items": STRING,
                    "maxItems": MAX_ATTORNEYS,
                    "description": "Attorneys' names as the request gives them; the firm's staff list resolves them.",
                },
                "paralegals": {
                    "type": "array",
                    "items": STRING,
                    "maxItems": MAX_PARALEGALS,
                    "description": (
                        "Paralegals' names as the request gives them (\"Irma's files\": Irma); the list "
                        "covers the matters where the paralegal is the person assisting. The firm's "
                        "paralegal list resolves them."
                    ),
                },
                "mine": {
                    "type": "boolean",
                    "description": (
                        'The asker\'s own files ("my cases", "every litigated file I\'m tagged on"): every '
                        "matter the person who sent the email holds any staff role on. Who that is comes "
                        "from the email itself, never from you. May be combined with attorneys or "
                        "paralegals to add those people's files."
                    ),
                },
                "all": {
                    "type": "boolean",
                    "description": (
                        "Every litigated matter in the firm (the default when no one is named and mine is "
                        'not set). Never "my cases": that is mine.'
                    ),
                },
            },
            ["report"],
        ),
        litigation_task_submit,
    ),
    "litigation_task_status": (
        "A litigation status task by id: its state and stage, and counts (matters, matters re-read "
        "this run, new flags) and the filed workbook's name and size. Never matter facts.",
        _schema({"task_id": STRING}, ["task_id"]),
        litigation_task_status,
    ),
}

__all__ = ["TOOLS", "litigation_task_status", "litigation_task_submit"]
