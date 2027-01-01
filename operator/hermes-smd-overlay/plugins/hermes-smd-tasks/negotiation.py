"""Agent-facing tool for the negotiation watch (new offers entered on the firm's
Negotiation Details tabs, one email per new offer; ss-console
negotiation_verbs.py).

Scheduled only, so there is NO submit tool: the seat's cron pre_run submits
each run to the broker directly, with the recipient the firm authored. The one
tool here is the status read the completion wake uses:

* a NOTICE (the wake's id, one per new offer): the message the runner composed
  in code from the offer as read and the entry as read back, and the broker's
  subject. The wake's turn sends that message word for word to the person the
  reply binding names; it never words it.
* a TASK that failed: the shortfall shape, which the audit plugin records as a
  shortfall (code ``negotiation_job_failed``) so SMD is alerted; the firm is
  told nothing.
"""

from __future__ import annotations

import json
from typing import Any

from shared.tasks_client import TasksBrokerClient

from .demand import STRING, _schema

#: What the status read projects. A notice's message is the email; a task's
#: counts are never matter facts.
_NOTICE_KEYS = (
    "task_id",
    "kind",
    "state",
    "matter_number",
    "status",
    "message",
    "subject",
    "reply_text",
)
_TASK_KEYS = (
    "task_id",
    "kind",
    "state",
    "stage",
    "matters_total",
    "matters_seeded",
    "docs_read",
    "docs_failed",
    "notices_count",
)


def _project(task: Any) -> dict[str, Any] | None:
    if not isinstance(task, dict):
        return None
    keys = _NOTICE_KEYS if task.get("kind") == "notice" else _TASK_KEYS
    return {k: task.get(k) for k in keys if k in task}


def negotiation_task_status(args: dict[str, Any], **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return json.dumps({"job": None, "reason": "task_id is required"}, ensure_ascii=False)
    resp = TasksBrokerClient().negotiation_status(task_id)
    task = _project(resp.get("job") if "job" in resp else resp)
    if task is not None:
        task.setdefault("task_id", task_id)
    out: dict[str, Any] = {"job": task}
    if task is not None and task.get("state") == "failed":
        # A failed negotiation task is SMD's to resolve, never the firm's. This
        # shape is what the audit plugin records as a shortfall (code
        # negotiation_job_failed), which raises SMD's shortfall alert.
        out.update(
            {
                "status": "refused",
                "reason": "negotiation_job_failed",
                "message": (
                    "This negotiation watch run failed on SMD's side and SMD has been alerted. "
                    "Send the firm nothing and end the turn."
                ),
            }
        )
    return json.dumps(out, ensure_ascii=False)


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "negotiation_task_status": (
        "A negotiation watch notice or task by id. A notice (one per new offer) carries the "
        "message to send, composed from the offer letter and the Negotiation Details entry, "
        "and its subject; send the message word for word. A task carries its state and counts.",
        _schema({"task_id": STRING}, ["task_id"]),
        negotiation_task_status,
    ),
}

__all__ = ["TOOLS", "negotiation_task_status"]
