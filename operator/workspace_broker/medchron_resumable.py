"""Which held chronology a root ``medchron_task_resume`` may take, and on what terms.

Split out of ``medchron_verbs.py`` (2026-12-06) when the dollar-limit resume
took that module over the size ceiling: these rules are one decision, "may
SMD restart this held task", read by the resume verb alone.

A held task is parked by default (the daemon never re-runs one: re-running
changes nothing but the audit log). Five kinds of hold are SMD's to restart:
a hold at the final audit gate or another hold that is our own pipeline's
(``audit_gate_hold``), a hold at the visit check (``VISIT_CHECK_HOLD_PREFIX``,
in ``audit_gate_hold``), a page-allowance hold with an approved overage
(``allowance_overage``), and a hold on a dollar limit SMD has raised
(``limit_raised``).
"""

from __future__ import annotations

from typing import Any, Callable

from . import hold_class
from .medchron_ledger import ALLOWANCE_KEY

# The reason the runner records for a hold at the final audit gate: the audit
# stage's exit-1 text in the runner's `dag.py`, which the daemon passes through
# as the row's reason. Pinned there by `test_audit_gate_hold_reason_is_the_one_the_broker_resumes`.
AUDIT_GATE_HOLD_PREFIX = "audit coverage:"
#: The update's independent review held on a must-fix its finisher could not
#: correct (``dag_update.py``, the ``update_review`` stage's exit-2 text, and
#: ``update_review_settle.hold_line``). Pinned by
#: `test_update_review_hold_reason_is_the_one_the_broker_resumes`.
UPDATE_REVIEW_HOLD_PREFIX = "update_held: the independent review of the update"
#: The visit check's holds (``dag_visits.VISIT_CHECK_EXITS``: a held class left
#: after the repair, or a visit with more than one entry). Pinned by
#: `test_visit_check_holds_are_the_ones_the_broker_resumes` (runner tests).
VISIT_CHECK_HOLD_PREFIX = "visit_check held:"
#: The dollar limits a held chronology can be resumed past once SMD raised them.
DOLLAR_LIMIT_KEYS = ("monthly_budget_usd", "per_job_cap_usd")


def audit_gate_hold(row: dict[str, Any]) -> bool:
    """A task held at the final audit gate, which a resume re-enters (2026-10-07).

    That hold is OURS: the loop left a claim it exists to weaken or drop, which
    is a pipeline defect, and once the fix ships the audit stage re-runs from its
    cached verdicts for the price of the handful of claims still open. A limit
    hold lifts through the limit (``allowance_overage``, ``limit_raised``), a
    seat-pause hold self-resumes, and a question for the firm (``identity:``)
    waits for the firm, so none of those resumes here."""
    # The pre-delivery review's hold (proof/review.py, 2026-10-13) is the same
    # kind: resumable by SMD, as a redo of the review or a release past it; and
    # so is a dry run that reached the ledger (nothing was filed).
    reason = str(row.get("reason") or "")
    if row.get("state") != "held":
        return False
    if reason.startswith((AUDIT_GATE_HOLD_PREFIX, "review_held", "dry_run_reported")):
        return True
    # The update's independent review held on a finding the finisher could not
    # correct: "SMD finishes it" in its own words. 2026-10-29: Oleksandra's
    # update held there with the reviewer right and the audit wrong, and this
    # rule refused the resume, so SMD had no way to finish what the hold says
    # SMD finishes. The correction is recorded first (``tasks.medchron.update_decide``,
    # root on the seat, which writes its own marker); a bare resume settles the
    # held findings again by today's rules at $0 and holds again if any is left.
    if reason.startswith(UPDATE_REVIEW_HOLD_PREFIX):
        return True
    # The visit check held on an entry code could not prove against its pages
    # (2026-12-07): a citation the check's widening did not yet reach, or an
    # entry SMD corrects on the seat. Ours either way, and until then nothing
    # restarted it short of root writing the daemon's marker by hand. The
    # stage never finished, so the resume re-runs it in full on the corrected
    # text (``visit_check_orig.originals``) and holds again if anything is left.
    if reason.startswith(VISIT_CHECK_HOLD_PREFIX):
        return True
    # A stage refusal is a pipeline integrity stop the hold classifier already
    # pages to SMD as ours (``stage_refused``); once the fix ships, SMD resumes
    # it. 2026-10-24: one chronology held at strip_falsify on a cited page the
    # classifier called non-record (#3460) and this rule, which still read
    # every refusal as the firm's decision, refused the resume.
    return hold_class.classify("medchron", reason) == (hold_class.SMD_FINISHING, "stage_refused")


def _by(request: dict[str, Any], key: str, what: str) -> str:
    by = request.get(key)
    if not isinstance(by, str) or not by.strip() or len(by) > 120:
        raise ValueError(f"{key} must name who {what} (at most 120 characters)")
    return by.strip()


def allowance_overage(request: dict[str, Any], row: dict[str, Any]) -> dict[str, Any] | None:
    """SMD's approval of pages past the cycle allowance (``tasks.medchron.allowance
    approve``, root only, no agent tool): the one resume a page-allowance hold
    takes. None when the request carries no approval; refused when it carries
    a malformed one or the task is not held on the allowance."""
    pages = request.get("allowance_approved_pages")
    if pages is None:
        return None
    if not isinstance(pages, int) or isinstance(pages, bool) or pages <= 0:
        raise ValueError("allowance_approved_pages must be a positive integer")
    by = _by(request, "allowance_approved_by", "approved")
    if row.get("state") != "held" or not str(row.get("reason") or "").startswith(ALLOWANCE_KEY):
        raise ValueError(f"task {row.get('id')} is not held on the page allowance; an approved overage does not apply")
    return {"allowance_approved_pages": pages, "allowance_approved_by": by}


def limit_raised(request: dict[str, Any], row: dict[str, Any]) -> dict[str, Any] | None:
    """SMD's resume of a task held on a dollar limit after raising it
    (``tasks.medchron.allowance resume-limit``, root only, no agent tool,
    2026-12-06). Until then nothing released such a hold. The runner re-checks
    both limits before every paid stage and call, so a resume whose limit was
    not raised holds again at no cost. None when the request carries no
    ``limit_raised_by``; refused when the task is not held on a dollar limit."""
    if request.get("limit_raised_by") is None:
        return None
    by = _by(request, "limit_raised_by", "raised the limit")
    if row.get("state") != "held" or not str(row.get("reason") or "").startswith(DOLLAR_LIMIT_KEYS):
        raise ValueError(f"task {row.get('id')} is not held on a dollar limit; limit_raised_by does not apply")
    return {"limit_raised_by": by}


#: The record field that carries SMD's approval of a workspace-held task's overage.
WORKSPACE_OVERAGE_FIELD = "allowance_overage"


def workspace_record(
    fields: dict[str, Any], state: str, read: Callable[[str], dict[str, Any] | None], task_id: str
) -> dict[str, Any] | None:
    """The workspace fields a ``medchron_task_record`` may carry, checked against
    the row before the move: its debit date (``medchron_take.debit_now``) and
    SMD's approved overage (``workspace_overage``, returned for the audit row).
    Reads the row only when one of them is there."""
    from .medchron_take import DEBIT_NOW, debit_now

    if DEBIT_NOW not in fields and WORKSPACE_OVERAGE_FIELD not in fields:
        return None
    row = read(task_id)
    debit_now(fields, state, row)
    return workspace_overage(fields, state, row) if WORKSPACE_OVERAGE_FIELD in fields else None


def workspace_overage(fields: dict[str, Any], state: str, row: dict[str, Any] | None) -> dict[str, Any] | None:
    """SMD's approved overage on a task the firm's workspace took and held on the
    page allowance (``tasks.medchron.allowance approve``, 2026-12-07), popped
    from a ``medchron_task_record``'s fields. The workspace task has no daemon to
    resume and never leaves ``running`` (the ops machine's pickup re-offers only
    a ``workrunner`` row), so the approval rides a same-state record from the
    wait (``workrunner: waiting on page allowance approval``) to another
    ``workrunner`` reason. Its audit row carries the same
    ``allowance_overage_approved`` the resume writes for the old route: the
    record the overage is billed from. None when the record carries none;
    refused when malformed or off that move."""
    from .medchron_take import DOCUMENT_DELIVERABLES_PREFIX, WORKSPACE_WAITING

    raw = fields.pop(WORKSPACE_OVERAGE_FIELD, None)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{WORKSPACE_OVERAGE_FIELD} must be an object with pages and by")
    if state != "running" or not str(fields.get("reason") or "").startswith(DOCUMENT_DELIVERABLES_PREFIX):
        raise ValueError(f"{WORKSPACE_OVERAGE_FIELD} rides only a record that keeps the task in the workspace")
    cur = row or {}
    if cur.get("state") != "running" or not str(cur.get("reason") or "").startswith(WORKSPACE_WAITING):
        raise ValueError(f"task {cur.get('id')} does not wait in the workspace on the page allowance")
    pages, by = raw.get("pages"), raw.get("by")
    if not isinstance(pages, int) or isinstance(pages, bool) or pages <= 0:
        raise ValueError("allowance_approved_pages must be a positive integer")
    key = "allowance_approved_by"
    return {"allowance_approved_pages": pages, key: _by({key: by}, key, "approved")}
