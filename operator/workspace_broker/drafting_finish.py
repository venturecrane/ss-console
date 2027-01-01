"""Who took a drafting step, for its audit row, and the one refusal a
finisher-era row still needs.

The finisher (``drafting_job_finish_inputs``, ``drafting_job_finish`` and
``drafting_job_finish_resume``, 2026-11-30) is removed (2026-12-12, the
Captain's order to remove the old runner): the firm's workspace finishes a
stopped task. What stays here is shared by the live drafting verbs: who
started a redo (``smd_started``), who a root act names (``who``), who filed a
delivered task (``take_finished_by``), and ``refuse_partial`` for a row an old
finisher filing left as ``finisher_partial``.
"""

from __future__ import annotations

import re
from typing import Any


#: ``drafting/outcome.py``'s code for a finisher filing that sent and did not record.
HAND_FINISH_PARTIAL = "finisher_partial"


def refuse_partial(task_id: str, row: dict[str, Any]) -> None:
    """``drafting_task_resume``'s refusal of a ``finisher_partial`` task: a new
    version is on the matter, and the kind of work run again would file a second one
    and send a second reply."""
    if str(row.get("reason") or "").startswith(f"{HAND_FINISH_PARTIAL}:"):
        raise ValueError(
            f"task {task_id} has a filing by the Coordinator on the matter that is not recorded; "
            "read the matter and record it by hand (deliver_by_smd), never drafting_task_resume"
        )


def take_finished_by(state: str, fields: dict[str, Any]) -> dict[str, str]:
    """Who finished a delivered task, taken out of the ledger fields for its audit
    row only: ``{"finished_by": "operator"}`` when the finisher filed it, and
    ``{"by": "smd:<who>"}`` when a person at SMD filed it by hand
    (``deliver_by_smd --by``)."""
    by = fields.pop("finished_by", None)
    who = fields.pop("by", None)
    out = {"finished_by": "operator"} if state == "delivered" and by == "operator" else {}
    if state == "delivered" and isinstance(who, str) and _SMD_WHO.fullmatch(who):
        out["by"] = who
    return out


def who(request: dict[str, Any], what: str) -> str:
    """The person a root act names (``by``), or ValueError: a step SMD took is
    never recorded as the attorney's request, or as nobody's (2026-12-02)."""
    by = str(request.get("by") or "").strip()
    if not by:
        raise ValueError(f"{what} requires by: who at SMD took this step")
    return by[:120]


def smd_started(request: dict[str, Any], revise_of: str, peer_uid: int | None, waited: bool) -> str:
    """``smd:<who>`` for root's ``revise_of`` (SMD's redo of a delivered draft),
    "" for the attorney's own request (and the broker's release of one that waited)."""
    if not revise_of or peer_uid != 0 or waited:
        return ""
    return f"smd:{who(request, 'drafting_task_submit with revise_of')}"


#: ``smd:`` and a short name or address, nothing else (the audit row carries no text).
_SMD_WHO = re.compile(r"smd:[\w.@+-][\w .@+-]{0,119}")


__all__ = ["HAND_FINISH_PARTIAL", "refuse_partial", "smd_started", "take_finished_by", "who"]
