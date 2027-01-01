"""The audit row for a drafting task held at its kind gate (2026-12-02).

The kind gate (``runners/tasks/tasks/work_kind_proof.py``) notes ``task_for_workspace: <key>``
on a queued task in the same state. A same-state record writes no transition
row, so without this one the hold never reached the ledger the hourly miss
collector reads (``operator/bin/lib/miss_derive.py``). NOT a transition.

NO MATTER ON THE ROW (review r30 re-read). It is written with ``matter_ref`` NULL:
the firm's per-matter audit record and its CSV list a matter's rows by
``matter_ref`` (``src/lib/portal/operator/object-audit-record.ts`` scopeToRef),
and a kind hold is SMD's bookkeeping, not an act on the matter. The collector
keys on ``job_id``.
"""

from __future__ import annotations

from typing import Any

from .work_kind_take import WAITING_PREFIXES

WORK_KIND_HELD_AUDIT_TYPE = "DRAFTING_TASK_KIND_HELD"


def audit(verbs: Any, task_id: str, state: str, row: dict[str, Any], fields: dict[str, Any]) -> None:
    """One row when a same-state record carries the kind gate's note. The key
    names the kind of task only, never a matter or a word of the ask."""
    reason = str(fields.get("reason") or "")
    if not reason.startswith(WAITING_PREFIXES):
        return
    held = {"task_id": task_id, "state": state, "document_class": row["document_class"], "reason": reason[:120]}
    verbs._audit(WORK_KIND_HELD_AUDIT_TYPE, held, None)
