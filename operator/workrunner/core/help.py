"""Help from the client's ops workspace: clear one obstacle and hand the job back, or step in.

Builder B owns this file. A help row is an obstacle from the moment it opens
(D13; the ``obstacles`` view). The request to the helper is an ``ask_helper``
effect in the outbox (verb ``request`` to clear, ``step_in`` for a step-in), so
a kill cannot lose it. Nothing is told to the client while ``waiting_help``.
"""

from __future__ import annotations

import sqlite3

from workrunner.core.runtime import Next, Runtime, StepRun


def open_help(
    rt: Runtime,
    conn: sqlite3.Connection,
    job_id: int,
    *,
    step: str | None,
    stop_code: str,
    tried: str,
    now: float,
    epoch: int | None = None,
) -> int:
    """Inside the caller's transaction: open a help row (step-in mode past max_round_trips), stage the
    request, ``help_requested`` (running or queued -> waiting_help) and, in step-in mode,
    ``step_in_started``. Returns the help row id.
    """
    raise NotImplementedError(f"builder B: help.open_help ({stop_code})")


def on_need_help(rt: Runtime, run: StepRun, stop_code: str, tried: str) -> Next:
    """The step returned NeedHelp. The code must be declared in the kind's [stops]; an undeclared one
    is a kind defect. Opens help at the step and returns ``release``.
    """
    raise NotImplementedError("builder B: help.on_need_help (a step asked for help)")


def ctx_clearance(rt: Runtime, run: StepRun) -> str | None:
    """Ctx.clearance: what the helper said when clearing this step, recorded in ``run.consumed``."""
    raise NotImplementedError("builder B: help.ctx_clearance")


def expire_due(rt: Runtime) -> None:
    """Tick phase 2: a help row past ``time_limit_s`` turns step-in (``step_in_started``); a step-in past
    ``step_in_limit_s`` records ``help_expired`` and ends ``could_not / step_in_unanswered``.
    """
    due = rt.store.conn.execute(
        "SELECT COUNT(*) FROM help_requests WHERE state = 'open' AND (deadline <= ? OR step_in_deadline <= ?)",
        (rt.now(), rt.now()),
    ).fetchone()[0]
    if due:
        raise NotImplementedError("builder B: help.expire_due (help past its time limit)")
