"""SMD records that a drafting task it stopped gets NO hand filing, and why.

    python -m tasks.drafting.deliver_by_smd <task_id> --no-hand-filing <reason> --dry-run
    python -m tasks.drafting.deliver_by_smd <task_id> --no-hand-filing <reason> --confirm <digest>

WHY (2026-12-02, cause 16). A note SMD sends in the thread of a drafting task it
stopped is refused until the task's hand filing is recorded
(``workspace_broker/note_hand_filing.py``). Some stopped tasks never get a filing: the
attorney withdrew the request, it was answered by email, or the Operator redid
it as a new task. Without a record of that, the gate refused every note in that
thread forever. This act writes one ``HAND_FILING_NONE`` audit row (task id and
a reason from ``NO_FILING_REASONS``, nothing else), and the gate accepts the
task from then on. It writes nothing else: the task stays failed, no wake, no
email. Root only, on the seat, after a dry run whose digest the live run repeats.
"""

from __future__ import annotations

from typing import Any

from .. import hand_delivery
from ..hand_delivery import Refused
from .filed_answers import NO_FILING_REASONS

#: The audit row this act writes, and the broker verb that takes only it.
ACTION_TYPE = "HAND_FILING_NONE"
VERB = "hand_filing_none_append"


def plan(d: Any, task_id: str, reason: str) -> dict[str, Any]:
    """The one row to write. Raises Refused for a reason outside the closed
    list, or a task that is not a failed drafting task of this seat."""
    if reason not in NO_FILING_REASONS:
        raise Refused(f"--no-hand-filing takes one of {list(NO_FILING_REASONS)}; nothing was written")
    row = d.broker.status(task_id)
    if row is None:
        raise Refused(f"no drafting task {task_id} on this seat; nothing was written")
    if row.get("state") != "failed":
        raise Refused(
            f"task {task_id} is {row.get('state')}; only a failed or stopped task is marked as getting no hand "
            "filing. Nothing was written"
        )
    # The broker rebuilds the row from these two fields only (audit_verbs.hand_filing_none_append).
    return {
        "task_id": task_id,
        "no_hand_filing": reason,
        "audit": {"action": VERB, "task_id": task_id, "reason": reason},
    }


def apply(d: Any, p: dict[str, Any]) -> None:
    hand_delivery.client(d)._request(p["audit"])
