"""A demand the firm's workspace took, on the demand ledger's audit rows (2026-12-11).

The demand moves onto the rebuilt job runner in the firm's workspace the way the chronology, the records
kind and the negotiation watch did (``work_kind_take``): the seat's runner holds a waiting demand unrun under
its revoked lane proof with a same-state note (``submitted``, reason ``task_for_workspace:
demand-letter-drafter``), the workspace takes it (``running``, a ``workrunner`` reason), notes its stage and
cost while it runs it, and may give it back to wait (``demand_ledger.RELEASE_EDGE``).

Before this the demand ledger audited transitions only, so the lane gate's note wrote no row at all and the
ops machine's pickup (``document_deliverables/pickup/candidates.py``, ``DEMAND``) could not see a demand waiting for
the workspace. Each of those three acts now gets its own row: never a second DEMAND_TASK_SUBMITTED (the
firm's portal would show a second start), and never a row for any other same-state note.
"""

from __future__ import annotations

from typing import Any

from .demand_ledger import RELEASE_EDGE
from .work_kind_take import WORK_KIND_HELD, PROGRESS, note_kind

#: The release edge's own row: the workspace handed a demand it took back to the lane gate's wait.
RELEASED_AUDIT_TYPE = "DEMAND_TASK_RELEASED"
#: Same-state notes with rows of their own (``work_kind_take.note_kind``).
WORK_KIND_HELD_AUDIT_TYPE = "DEMAND_TASK_KIND_HELD"
PROGRESS_AUDIT_TYPE = "DEMAND_TASK_PROGRESS"
NOTE_AUDIT_TYPES = {WORK_KIND_HELD: WORK_KIND_HELD_AUDIT_TYPE, PROGRESS: PROGRESS_AUDIT_TYPE}
#: The waiting state a release returns a demand to, and the lane gate notes it in.
WAITING = RELEASE_EDGE[1]


def take_action(row: dict[str, Any], state: str, fields: dict[str, Any], transitions: dict[str, str]) -> str | None:
    """The audit row a record writes: its note's own row for a same-state note that has one, None for any
    other same-state note, the release's own row for the release edge, else the state's transition row."""
    if row.get("prev_state") == state:
        return NOTE_AUDIT_TYPES.get(note_kind(WAITING, state, fields, row) or "")
    if (row.get("prev_state"), state) == RELEASE_EDGE:
        return RELEASED_AUDIT_TYPE
    return transitions[state]


__all__ = [
    "WORK_KIND_HELD_AUDIT_TYPE",
    "NOTE_AUDIT_TYPES",
    "PROGRESS_AUDIT_TYPE",
    "RELEASED_AUDIT_TYPE",
    "WAITING",
    "take_action",
]
