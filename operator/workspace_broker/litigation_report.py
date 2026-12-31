"""The report kinds' half of the litigation ledger (2026-10-15), held apart so
``litigation_ledger`` stays under the module ceiling: the envelope's optional
keys, the runner's named counts and a staff reassignment's write list.

A status-list envelope carries none of the keys, so its envelope (and its
digest) is byte for byte what it was before the reports existed. The counts are
a closed key set of integers: nothing in them can name a matter, a party or a
date. The write list (a reassignment's ``writes``) carries methods, paths of
the form ``/matters/<uuid>`` or ``/tasks/<uuid>``, HTTP statuses, and the staff
ids each write replaced (``before``), so a move can be put back from the audit
row; it
rides the task's audit row and is never stored on the row the agent reads.
"""

from __future__ import annotations

import re
from typing import Any

from .litigation_reassign import validate as _reassign

#: The report kinds, and the deadlines report's workbooks in filing order.
REPORTS = ("status", "deadlines", "reassign", "discovery12")
#: The reports that act on the firm's records instead of making a document: always the seat's own task, never handed
#: to the firm's workspace.
ACTS = ("reassign",)
WORKBOOKS = ("deadlines", "statute")
#: The one narrowing of a status list's columns: the court papers (complaint, service, answers), no discovery.
COURT_COLUMNS = "court"
REPORT_KEYS = frozenset({"report", "workbooks", "reassign", "columns"})
#: The named counts the deadlines runner reports (``deadlines/book.py``).
DEADLINES_COUNTS = (
    "matters_read",
    "litigation",
    "dates_next_14",
    "dates_last_14",
    "dates_ahead",
    "tasks_due",
    "tasks_overdue",
    "cases_without_date",
    "statute_upcoming",
    "statute_passed_open",
)
#: The staff reassignment's named counts (``litigation/reassign/run.py``).
REASSIGN_COUNTS = (
    "matters_read",
    "cases_to_move",
    "tasks_naming_from",
    "cases_moved",
    "cases_not_moved",
    "cases_skipped",
    "tasks_moved",
    "tasks_auto_moved",
    "tasks_swept",
    "tasks_not_moved",
    "cases_outside_scope",
    "cases_left",
    "cases_since",
    "events_naming_from",
    "events_to_move",
    "events_moved",
    "events_skipped",
    "events_not_moved",
    "events_outside_scope",
    "events_repeating",
)
#: The discovery breakdown's named counts (``discovery12/run.py``): chunk
#: results kept per pass, and cases the reading service declined. Missing
#: here, the broker refused the run's delivered record and the task row stayed
#: ``running`` with its files already filed (2026-10-30).
DISCOVERY12_COUNTS = (
    "d12_read_chunks",
    "d12_verify_chunks",
    "d12_audit_chunks",
    "d12_declined",
    "d12_reused",
    "d12_read",
)
ALL_COUNTS = tuple(dict.fromkeys((*DEADLINES_COUNTS, *REASSIGN_COUNTS, *DISCOVERY12_COUNTS)))
#: A reassignment's writes: at most this many ride one audit row. One person's
#: upcoming calendar alone was 1,827 events on 2026-12-14, beside their cases
#: and tasks, each write possibly sent up to three times.
MAX_WRITES = 20000
#: What each write says was there before, by the kind of record: staff ids only.
_BEFORE = {"matters": {"main", "additional", "tasks"}, "tasks": {"assignees", "owner"}, "events": {"attendees"}}
_STAFF_ID = re.compile(r"^[0-9A-Za-z-]{0,64}$")
_WRITE_PATH = re.compile(r"^/(matters|tasks|events)/[0-9a-fA-F-]{32,40}$")


class EnvelopeError(ValueError):
    """A request the ledger will not queue. The message names the field."""


def report_keys(req: dict[str, Any]) -> dict[str, Any]:
    """``{}`` for the status list, or ``{"columns": "court"}`` for its court-paper columns alone;
    ``{"report": "deadlines", "workbooks": [...]}`` for the deadlines report;
    ``{"report": "reassign", "reassign": {...}}`` for a staff reassignment."""
    extra = set(req) & REPORT_KEYS
    if not extra:
        return {}
    if extra == {"columns"} and req["columns"] == COURT_COLUMNS:
        return {"columns": COURT_COLUMNS}
    if req.get("report") == "discovery12" and extra == {"report"}:
        return {"report": "discovery12"}
    if req.get("report") == "reassign" and extra == {"report", "reassign"}:
        try:
            return {"report": "reassign", "reassign": _reassign(req["reassign"])}
        except ValueError as exc:
            raise EnvelopeError(str(exc)) from exc
    if req.get("report") != "deadlines" or extra != {"report", "workbooks"}:
        raise EnvelopeError(
            'report must be "deadlines" with workbooks, "reassign" with reassign, or "discovery12" alone; a status '
            f'list carries columns "{COURT_COLUMNS}" or nothing'
        )
    books = req["workbooks"]
    if not (isinstance(books, list) and books and set(books) <= set(WORKBOOKS) and len(set(books)) == len(books)):
        raise EnvelopeError(f"workbooks must be a non-empty subset of {list(WORKBOOKS)}")
    return {"report": "deadlines", "workbooks": [w for w in WORKBOOKS if w in books]}


def asked_for(env: dict[str, Any]) -> dict[str, Any]:
    """What the row keeps of the report's own values, so the task can be rebuilt from it."""
    return {k: env[k] for k in ("workbooks", "columns") if env.get(k)}


def counts(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict) or set(raw) - set(ALL_COUNTS):
        raise ValueError(f"counts carries only {list(ALL_COUNTS)}")
    for v in raw.values():
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise ValueError("each count must be a non-negative int")
    return {k: int(raw[k]) for k in ALL_COUNTS if k in raw}


def writes(raw: Any) -> list[dict[str, Any]]:
    """A reassignment's write list, checked: method, path, status, ok, and the
    staff ids that were there before. Never a body, a subject or a name."""
    if not isinstance(raw, list) or len(raw) > MAX_WRITES:
        raise ValueError(f"writes must be a list of at most {MAX_WRITES} entries")
    out = []
    for w in raw:
        shaped = isinstance(w, dict) and set(w) <= {"method", "path", "status", "ok", "before"}
        path = _WRITE_PATH.match(str(w.get("path") or "")) if shaped else None
        if path is None or w.get("method") not in ("PATCH", "PUT"):
            raise ValueError(
                "each write is {method: PATCH|PUT, path: /matters/<id>|/tasks/<id>|/events/<id>, status, ok, before}"
            )
        status = w.get("status")
        ok = w.get("ok") is True
        out.append(
            {
                "method": w["method"],
                "path": w["path"],
                "status": status if isinstance(status, int) else None,
                "ok": ok,
                "before": _before(path.group(1), w.get("before")),
            }
        )
    return out


def _before(kind: str, raw: Any) -> dict[str, Any]:
    """The staff ids a write replaced. A runner from before 2026-12-28 sends none."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"a write to {kind} says what was there before: {sorted(_BEFORE[kind])}")
    tasks = raw.get("tasks") or {}  # a case's open tasks of the outgoing person's: {task id: [whose]}
    said = [*(v for k, v in raw.items() if k != "tasks"), *([list(tasks), *tasks.values()] if tasks else [])]
    ids = [i for v in said for i in (v if isinstance(v, list) else [v])]
    if not all(isinstance(i, str) and _STAFF_ID.match(i) for i in ids) or not set(raw) <= _BEFORE[kind]:
        raise ValueError(f"a write to {kind} says what was there before in ids: {sorted(_BEFORE[kind])}")
    return dict(raw)


#: A reassignment's list (``litigation/reassign/run.py`` ``_list``), by the type of each value.
_PLAN = {
    "from": list, "from_ids": list, "idle": list, "to": str, "to_id": str, "attorneys": list, "cases": list, "left": list,
    "seen": list, "outside": list, "tasks": int, "events": dict, "unresolved": list,
    "unread": list,
}  # fmt: skip
_PLAN_EVENTS = {"on_cases": int, "another_case": int, "no_case": int, "repeating": int, "staying": int, "ids": list}
_PLAN_ROWS = {
    "cases": {"id", "number", "from", "attorney"}, "left": {"id", "number", "index"},
    "outside": {"why", "attorney", "n", "named"}, "unresolved": {"how", "index", "numbers"},
}  # fmt: skip


def plan(raw: Any) -> dict[str, Any]:
    """The list, its shape checked: names of staff, case numbers, ids and counts."""

    def fits(value: Any, shape: dict[str, type]) -> bool:
        return (
            isinstance(value, dict)
            and set(value) == set(shape)
            and all(type(value[k]) is t for k, t in shape.items())
            and all(value[k] >= 0 for k, t in shape.items() if t is int)
        )

    if not fits(raw, _PLAN) or not fits(raw["events"], _PLAN_EVENTS):
        raise ValueError("plan is not a staff reassignment's list")
    for key, keys in _PLAN_ROWS.items():
        if not all(isinstance(r, dict) and set(r) == keys for r in raw[key]):
            raise ValueError(f"each of plan.{key} carries exactly {sorted(keys)}")
    return dict(raw)


__all__ = [
    "ALL_COUNTS",
    "DEADLINES_COUNTS",
    "REASSIGN_COUNTS",
    "REPORTS",
    "WORKBOOKS",
    "EnvelopeError",
    "counts",
    "plan",
    "COURT_COLUMNS",
    "REPORT_KEYS",
    "asked_for",
    "report_keys",
    "writes",
]
