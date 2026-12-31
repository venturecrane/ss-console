"""Jobs that wait on a lane SMD closed on purpose: the work runner takes them.

WHY (2026-12-07). The seat's older route for a kind of job is closed by revoking
its lane proof once the work runner in the firm's workspace takes that kind
(``operator/customers/<slug>/kind-proofs.yaml`` ``revoked:``). A request of that
kind still waits on the seat with the lane gate's note, and the hourly reading
said "waiting on SMD's proof run" with a proof command to run: the one act that
would send the job down the closed route. This module says what is true instead,
and only once the wait is long enough to mean something.

What it reads: the authored ``revoked:`` keys for the seat, from this checkout
(the hand-over writes every revocation there as well as at runtime on the seat;
a revocation made only at runtime is not seen here and the job reads as before),
and, for a job nothing takes any more, ``work_kind_takers`` (generated from the
workspace's switched-on kinds and the seat's own commands): its ``taken_by`` may
outlive the workspace kind it named, so the table says who takes it, never the
file (2026-12-27).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from bin.lib import work_kind_takers
from bin.lib.seat_names import heard_reason

CUSTOMERS = Path(__file__).resolve().parents[2] / "customers"
#: The ops machine offers a waiting job within the hour; past this it is worth a line.
PICKUP_MINUTES = 90
#: Where to look (the handbook's work-runner section).
PAGE = 'docs/handbook/ops-machine.md, "Document requests the workspace finishes by itself"'


def revoked_keys(seat: str, root: Path = CUSTOMERS) -> set[str]:
    """The lane keys the seat's authored file revokes for the work runner (``taken_by:
    workrunner``); empty when unreadable or absent."""
    try:
        doc = yaml.safe_load((root / seat / "kind-proofs.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return set()
    items = doc.get("revoked") if isinstance(doc, dict) else None
    # Only a revocation that names the work runner as the kind's taker (``taken_by``):
    # a lane closed for a defect reads as it always did.
    return {
        str(i.get("key"))
        for i in items or []
        if isinstance(i, dict) and i.get("key") and i.get("taken_by") == "workrunner"
    }


#: A lane key (``tasks/work_kind_proof.KEY_RE``): a code-authored key, never free text.
_KEY = re.compile(r"\A[a-z0-9][a-z0-9-]{0,63}(?:\.[a-z0-9_]{1,40})?\Z")
_NOTE = "lane_unproven:"


#: Lanes whose lane gate's note is its own KIND_HELD row (LANE_HELD in older entries) and was a same-state SUBMITTED row before
#: (the chronology, until 2026-12-07, ``medchron_take.WORK_KIND_HELD_AUDIT_TYPE``; a job still waiting on a
#: seat carries that shape). Another lane's KIND_HELD row is read from its card, as before.
NOTE_AS_SUBMITTED = frozenset({"medchron"})


def row_state(work_kind: str, state: str, md: dict[str, Any]) -> str:
    """The state a job row says, as ``work_health.jobs_from_rows`` reads it: the chronology's lane note as
    the SUBMITTED note it replaced, and a PROGRESS row that moved the job (it carries ``prev_state``: a
    chronology taken again after a release) as RUNNING. Every other row says its own state."""
    if state == "KIND_HELD" and work_kind in NOTE_AS_SUBMITTED:
        return "SUBMITTED"
    if state == "PROGRESS" and "prev_state" in md:
        return "RUNNING"
    return state


def note_key(reason: Any) -> Optional[str]:
    """The lane key a ``lane_unproven: <key>`` reason names, or None."""
    reason = heard_reason(reason)
    if not reason.startswith(_NOTE):
        return None
    key = reason[len(_NOTE) :].strip()
    return key if _KEY.match(key) else None


def hold_key(task: Any) -> Optional[str]:
    """The lane key the job's lane note names (``Job.lane_note``), or None when there
    is none or a row the work runner wrote came after it (the workspace took the job).
    ``job.events`` carry reason tokens only (``work_health.reason_token``)."""
    for _t, _s, token in reversed(task.events):
        if token == "workrunner":
            return None
        if token == "lane_unproven":
            return task.work_kind_note
    return None


def work_kind_hold(
    task: Any, holds: Optional[list[dict]], parse_ts: Callable[[Any], Optional[datetime]]
) -> Optional[str]:
    """The lane key a queued job is held on by the lane gate (PR #3148), or None.

    Moved from ``work_health._lane_hold`` (2026-12-07). Medchron writes the hold as
    a second SUBMITTED row with reason "lane_unproven: <key>"; a later row the work
    runner wrote (``workrunner: ...``) means the firm's workspace took the job, so it
    is not held. The other lanes record the hold as a same-state ledger note, which
    writes NO audit row, so their signal is the seat's ``lane_unproven`` request card
    (D1 operator_request_cards, work_kind set) for the same lane at the job's submit time.

    Only the job's NEWEST row says whether its note still holds it: a later row (the gate
    clearing its note, reason "", when the kind is proven again; the job's start) ends the
    hold, as a later take does (2026-12-07, sequence D: a run after a cleared note read as
    held at the gate, never as running)."""
    tokens = [token for _t, _s, token in task.events]
    if any(t and (t.startswith("workrunner") or t.startswith("lane_unproven")) for t in tokens):
        newest = tokens[-1] or ""
        return "unproven lane" if newest.startswith("lane_unproven") else None
    for card in holds or []:
        at = parse_ts(card.get("event_at"))
        if card.get("work_kind") != task.work_kind or at is None:
            continue
        if task.submitted_at - timedelta(minutes=5) <= at <= task.submitted_at + timedelta(minutes=30):
            return str(card.get("task_kind") or "unproven lane")
    return None


def closed_wait(
    seat: str,
    task: Any,
    name: str,
    work_kind_key: Optional[str],
    closed: set[str],
    now: datetime,
    item: Callable[..., Any],
) -> Optional[list[Any]]:
    """None when the job does not wait on a revoked lane, or on one nothing takes; else its
    line ([] while a wait for the work runner is short). The lane is the job's own note
    (medchron), else the seat's card's key."""
    key = (hold_key(task) or work_kind_key) if work_kind_key else None
    if key and _KEY.match(key) and work_kind_takers.nothing_takes(key):
        return [hand_finish_item(seat, task, name, key, task.last[0], now, item)]
    if key not in closed:
        return None
    line = waiting_item(seat, task, name, str(key), task.last[0], now, item)
    return [line] if line else []


def hand_finish_item(
    seat: str, task: Any, name: str, key: str, ts: datetime, now: datetime, item: Callable[..., Any]
) -> Any:
    """The line for a queued job of a kind nothing takes, at once: no pickup is coming to wait for."""
    waited = int((now - ts).total_seconds() // 60)
    return item(
        seat,
        "job_held",
        f"{task.work_kind}:{task.task_id}:hand_finish",
        ts,
        f"The {name} needs a hand finish: {key} (waiting {waited} min). Nothing on the seat or in the firm's "
        "workspace takes this kind of job once it is queued, and repairing the seat's switch file does not release it.",
        "Finish it by hand, then withdraw the queued job: operator/bin/work-kind-proof.sh "
        f'{seat} withdraw {task.work_kind} {task.task_id} --by <you> --why "<reason>".',
        task=task.task_id,
    )


def waiting_item(
    seat: str, task: Any, name: str, key: str, ts: datetime, now: datetime, item: Callable[..., Any]
) -> Optional[Any]:
    """The line for a job waiting for the work runner, or None while the wait is short."""
    if now - ts < timedelta(minutes=PICKUP_MINUTES):
        return None
    waited = int((now - ts).total_seconds() // 60)
    return item(
        seat,
        "job_held",
        f"{task.work_kind}:{task.task_id}:workrunner_waiting",
        ts,
        f"The {name} is waiting for the Document Deliverables System in the firm's workspace: {key} (waiting {waited} min). "
        "The seat's older route for this kind is closed; nothing runs it there.",
        f"Check that the workspace takes it: {PAGE}.",
        task=task.task_id,
    )


__all__ = [
    "NOTE_AS_SUBMITTED",
    "PAGE",
    "PICKUP_MINUTES",
    "closed_wait",
    "hand_finish_item",
    "hold_key",
    "work_kind_hold",
    "note_key",
    "revoked_keys",
    "row_state",
    "waiting_item",
]
