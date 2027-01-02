"""The seat tells the firm's workspace what a negotiation watch run reads: read only, one JSON line.

    python -m tasks.negotiation.plan_by_workspace <task_id> --by workrunner
    python -m tasks.negotiation.plan_by_workspace --files <id,id,...> --by workrunner
    python -m tasks.negotiation.plan_by_workspace --held --by workrunner
    python -m tasks.negotiation.plan_by_workspace --held --ids-only --by workrunner

The first is a run (waiting, or taken by the workspace: ``tasks.workspace_plan``): the slot's new
offer papers by each matter's cursor, at most ``scan.MAX_DOCS``, its other new emails to look at, and the earlier ones nobody ever looked at of the matters it reads (``view.task_view``). The other two
are for a hold-and-check run ONLY, with no task: exactly the files named, or every file the kind's state
holds for SMD or keeps new (``held.json``, ``retrying.json``), each with its matter,
oldest first, no cap (``view.given_view``); the seat's settings come from the broker's root view.
``--held --ids-only`` is the held set from the kind's state alone, nothing fetched from Smokeball
(``view.held_index``): ``{"ok", "held": [{file_id, matter_id, held, attempts}], "max_docs"}``.
A hold-and-check reads it first and then plans ``--files`` a slot of at most ``max_docs`` at a time: the
whole held set fetched and read in one call ran past the workspace's seat-call timeout (2026-12-13).

It writes nothing of the firm's or the kind's: no ledger row, no daemon state, no cursor, no tab. A run's read
of a taken task keeps what it read under the task's own dir (``plan_budget``: the listings, tabs, documents and
parties, read back by the task's next try, removed when the task ends), prints progress lines on stderr
(counts and seconds only), and with ``SMD_PLAN_BUDGET_S`` set stops cleanly once that budget is spent: exit 3
with ``"resume": true`` and the count of reads kept, so the next try goes on from there. Printed
(``view.to_json``):

* ``documents``: each file to read, oldest first: ``file_id``, ``matter_id``, ``name``, ``ext``, ``saved``,
  ``sha256``, ``text`` (the seat's own reader, no model), ``scan`` and, for a scan, ``transcriptions`` (each
  kept transcription, the first being ``text``); or ``unreadable`` with its code (send it back as failed);
* ``earlier``: the same of each planned matter's other offer papers of the last sixty days, for the readers to see the
  whole negotiation (``view``); never sent back as read;
* ``emails``: each other new email to ask the one question of (``look``): ``file_id`` and ``text``, its own text and the
  opening of each attachment; ``emails_waiting``, how many more there are; the answers go back as the record's ``looked``;
* ``back``: each planned matter's earlier emails nobody ever looked at, whole, with what the look is asked about each, and
  the short papers saved beside them, each with the answers that put it in front of the readers; ``look_left_micros``, what
  the day's looks may still cost (both: ``view``'s docstring);
* ``matters``: each matter's ``number``, ``title``, ``seed``, ``tabs`` (every plaintiff's Negotiation
  Details, tabs and rows numbered from 1) and ``known`` (``other_parties``,
  ``claim_numbers``, ``dates_of_loss`` and ``other_matters``, the client's others, for the readers);
* ``asks`` and ``readers`` (``votes``: the instructions and how many readers), ``seen`` (repeat it in the record: the seat writes nothing when it no longer matches), ``planned``,
  ``max_docs``, ``left``, ``not_read`` (how many papers have text missing, and emails were let go unread), ``firm`` (its own mail domains), ``not_found``, and for a run the caps
  (``per_job_cap_usd``, ``monthly_budget_usd``, ``month_cents_used``).

EXIT: 0 and the plan; 2 refused; 3 a read of the seat failed for now, or its broker did not answer (the same command again goes on).
"""

from __future__ import annotations

import argparse
import functools
import json
import sys
from pathlib import Path
from typing import Any

from .. import retention, workspace_plan, workspace_take, workspace_write
from document_deliverables.seat.wire.broker_client import BrokerError, BrokerUnanswered
from ..hand_delivery import Refused
from ..workspace_write import Transient
from . import plan_budget, view as view_mod
from .workspace_task import BINDING, build


def open_seat(work_kind: Any) -> Any:
    """The seat's client for this run (the Smokeball connector's own, as the old route's child opens it,
    with the daemon's Smokeball settings: ``workspace_task.BINDING.env``). One that cannot be opened now
    is ``Transient``: the same command again goes on, and SMD sees it waiting."""
    from document_deliverables.seat.wire.seat import open_seat as open_

    try:
        return open_(work_kind.customer_slug)
    except Exception as exc:
        raise Transient(f"the seat's Smokeball client could not be opened ({type(exc).__name__})") from exc


def firm_of(env: dict[str, Any], seat: Any) -> Any:
    from .enter_plan import firm_of as firm

    return firm(env, seat)


def read(
    work_kind: Any, task_id: str, env: dict[str, Any], *, budget_s: float | None = None, keep: bool = True
) -> dict[str, Any]:
    """A run's plan (``workspace_plan.Reader``). ``keep``: the task's reads kept on the seat under its own dir and
    read back on its next try (``plan_budget.Checkpoint``; a dry read keeps nothing). ``budget_s``: the try
    stops cleanly once it is spent (``plan_budget.BudgetSpent``, exit 3 with ``resume``), so every try advances
    and none is killed mid-call. Progress lines on stderr either way."""
    ck = plan_budget.Checkpoint(plan_budget.root_of(work_kind, task_id) if keep else None)
    pace = plan_budget.Pace(budget_s, kept=ck.count)
    pace.line("start", budget_s=budget_s or 0, kept_before=ck.count())
    try:
        with pace.bounding():
            seat = open_seat(work_kind)
            firm = pace.step("open", lambda: firm_of(env, seat))
            with retention.workspace_scratch(work_kind, f"plan-{task_id}") as tmp:
                v = view_mod.task_view(work_kind, env, seat, Path(tmp), ck, pace)
    except Exception as exc:
        if plan_budget.spent(exc) and not isinstance(exc, plan_budget.BudgetSpent):
            raise plan_budget.BudgetSpent("reading", ck.count()) from None
        raise
    chosen, matters = len(v.planned), len(v.matters)
    pace.line("done", named=chosen + v.left, planned=chosen, matters=matters, skipped=len(v.skipped))
    return {
        **view_mod.to_json(v, firm),
        "per_job_cap_usd": env.get("per_job_cap_usd"),
        "monthly_budget_usd": env.get("monthly_budget_usd"),
        "month_cents_used": work_kind.broker.month_cents(task_id),
    }


READER = workspace_plan.Reader(binding=BINDING, read=read)


def reader_for(budget_s: float | None, dry: bool) -> workspace_plan.Reader:
    """The run's read with its budget (the workspace's ``plan_budget.BUDGET_ENV``); a dry read keeps nothing."""
    return workspace_plan.Reader(binding=BINDING, read=functools.partial(read, budget_s=budget_s, keep=not dry))


def given(work_kind: Any, ids: list[str] | None) -> dict[str, Any]:
    """A hold-and-check run's plan: given documents, no task."""
    env = view_mod.env_of_seat(work_kind)
    seat = open_seat(work_kind)
    firm = firm_of(env, seat)
    with retention.workspace_scratch(work_kind, "plan-given") as tmp:
        v = view_mod.given_view(work_kind, env, seat, Path(tmp), ids)
    return view_mod.to_json(v, firm)


def _gate(work_kind: Any, by: str) -> None:
    """A read with no task: by the workspace, on a seat that runs the kind (``workspace_plan.SHARED``)."""
    if by != workspace_write.DOCUMENT_DELIVERABLES:
        raise workspace_plan.PlanRefused(
            "bad_by",
            f"only the Document Deliverables System reads this way (--by {workspace_write.DOCUMENT_DELIVERABLES})",
        )
    if work_kind is None:
        raise workspace_plan.PlanRefused("no_lane", f"this seat runs no {BINDING.noun} kind of work")


def _refused(exc: BaseException) -> int:
    print(workspace_plan.refusal_line(exc))
    return workspace_plan.REFUSED


def run_ids(work_kind: Any, by: str) -> int:
    """The held set's ids, matters and failed reads from the kind's state, one line; no seat is opened."""
    try:
        _gate(work_kind, by)
        held = view_mod.held_index(view_mod.state_mod.state_dir(getattr(work_kind, "state_dir", None)))
    except (Refused, OSError, ValueError) as exc:
        return _refused(exc)
    print(json.dumps({"ok": True, "held": held, "max_docs": view_mod.scan_mod.MAX_DOCS}, sort_keys=True))
    return workspace_plan.DONE


def run_given(work_kind: Any, ids: list[str] | None, by: str) -> int:
    """One read for a hold-and-check run, one line (the exits of ``workspace_plan.run``)."""
    try:
        _gate(work_kind, by)
        out = given(work_kind, ids)
    except (Transient, BrokerUnanswered) as exc:
        print(json.dumps({"ok": False, "retry": True, "reason": str(exc)}))
        return workspace_plan.RETRY
    except (Refused, OSError, ValueError, BrokerError) as exc:
        return _refused(exc)
    print(json.dumps({"ok": True, **out}, sort_keys=True, default=str))
    return workspace_plan.DONE


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="tasks.negotiation.plan_by_workspace", description=(__doc__ or "").split("\n\n")[0]
    )
    ap.add_argument("task_id", nargs="?", default=None)
    ap.add_argument(
        "--by", required=True, help=f"'{workspace_write.DOCUMENT_DELIVERABLES}': the Document Deliverables System"
    )
    ap.add_argument("--files", default=None, help="a hold-and-check run only: these file ids, comma-joined")
    ap.add_argument("--held", action="store_true", help="a hold-and-check run only: the files the kind holds")
    ap.add_argument(
        "--ids-only", action="store_true", help="with --held: ids, matters and failed reads, nothing fetched"
    )
    ap.add_argument("--dry", action="store_true", help="with a task id: a dry sitting's read, any task, never taken")
    a = ap.parse_args(argv)
    if sum(x is not None and x is not False for x in (a.task_id, a.files, a.held or None)) != 1:
        ap.error("give exactly one of: a task id, --files, --held")
    if a.ids_only and not a.held:
        ap.error("--ids-only goes with --held")
    workspace_take.daemon_env(BINDING)
    if a.ids_only:
        return run_ids(build(), a.by.strip())
    if a.task_id:
        reader = reader_for(plan_budget.budget_from_env(), a.dry)
        return workspace_plan.run(build(), a.task_id, reader, by=a.by.strip(), dry=a.dry)
    ids = None if a.held else [x.strip() for x in str(a.files).split(",") if x.strip()]
    return run_given(build(), ids, a.by.strip())


__all__ = ["READER", "given", "main", "open_seat", "read", "reader_for", "run_given", "run_ids"]


if __name__ == "__main__":
    sys.exit(main())
