"""A litigation task the firm's workspace took, on the litigation ledger's audit rows (2026-12-12).

The litigation status list moves onto the firm's workspace the way the chronology, the records kind, the
negotiation watch and the demand did (``work_kind_take``): the seat's runner holds a waiting task unrun under its
revoked kind proof with a same-state note (``queued``, reason ``task_for_workspace: litigation-status``), the
workspace takes it (``running``, a ``workrunner`` reason), notes its stage while it runs it, and may give it
back to wait (``litigation_ledger.RELEASE_EDGE``).

Before this the litigation ledger audited transitions only, so the kind gate's note wrote no row and the ops
machine's pickup (``document_deliverables/pickup/candidates.py``, ``LITIGATION``) could not see a task waiting for the
workspace. Each of those three acts gets its own row: never a second LITIGATION_TASK_SUBMITTED, and never a
row for any other same-state note (the lost-wake note keeps its own handling in ``litigation_verbs``).
"""

from __future__ import annotations

from typing import Any

from .work_kind_take import WORK_KIND_HELD, PROGRESS, note_kind
from .litigation_ledger import RELEASE_EDGE

#: The release edge's own row: the workspace handed a task it took back to the kind gate's wait.
RELEASED_AUDIT_TYPE = "LITIGATION_TASK_RELEASED"
#: Same-state notes with rows of their own (``work_kind_take.note_kind``).
WORK_KIND_HELD_AUDIT_TYPE = "LITIGATION_TASK_KIND_HELD"
PROGRESS_AUDIT_TYPE = "LITIGATION_TASK_PROGRESS"
NOTE_AUDIT_TYPES = {WORK_KIND_HELD: WORK_KIND_HELD_AUDIT_TYPE, PROGRESS: PROGRESS_AUDIT_TYPE}
#: The waiting state a release returns a task to, and the kind gate notes it in.
WAITING = RELEASE_EDGE[1]


def take_action(row: dict[str, Any], state: str, fields: dict[str, Any], transitions: dict[str, str]) -> str | None:
    """The audit row a record writes: its note's own row for a same-state note that has one, None for any
    other same-state note, the release's own row for the release edge, else the state's transition row."""
    if row.get("prev_state") == state:
        return NOTE_AUDIT_TYPES.get(note_kind(WAITING, state, fields, row) or "")
    if (row.get("prev_state"), state) == RELEASE_EDGE:
        return RELEASED_AUDIT_TYPE
    return transitions[state]


def audit_type(
    row: dict[str, Any], state: str, fields: dict[str, Any], transitions: dict[str, str], wake: Any
) -> str | None:
    """The row a litigation record writes (``take_action``), or, for a same-state note that has none, the
    state's own row when it carries a lost deliver wake (``litigation_verbs``: refused twice, 2026-10-30)."""
    action = take_action(row, state, fields, transitions)
    return action if action is not None or not isinstance(wake, dict) else transitions[state]


__all__ = [
    "audit_type",
    "WORK_KIND_HELD_AUDIT_TYPE",
    "NOTE_AUDIT_TYPES",
    "PROGRESS_AUDIT_TYPE",
    "RELEASED_AUDIT_TYPE",
    "WAITING",
    "take_action",
]
