"""Waits on a person: a client's answer, the client's consent to go over a cost limit, an approval.

Builder B owns this file. Each wait has a deadline (schema WAIT_S in the
scenario table, a week); the question's words come from the declaration
(responses.stage_question). The skeleton leaves every function to builder B
except ``expire_due``'s nothing-is-due path, which every tick runs.
"""

from __future__ import annotations

import sqlite3

from workrunner.core.runtime import Next, Runtime, StepRun

WAIT_S = 604_800


def expire_due(rt: Runtime) -> None:
    """Tick phase 2: every open wait past its deadline: ``wait_expired``, then the ending it implies.

    A client wait ends ``could_not / question_unanswered``; a cost wait
    ``could_not / cost_declined``; an approval ``effect_cancelled`` then
    ``could_not / approval_expired``. Each staged with its response (D6).
    """
    due = rt.store.conn.execute(
        "SELECT COUNT(*) FROM waits WHERE state = 'open' AND deadline <= ?", (rt.now(),)
    ).fetchone()[0]
    if due:
        raise NotImplementedError("builder B: waits.expire_due (a wait past its deadline)")


def ask(rt: Runtime, run: StepRun, code: str) -> Next:
    """The step returned Ask(code). A stored, unused answer for the code records ``answered`` and returns
    ``continue`` (D10); otherwise open a client wait, ``question_asked``, stage the question, ``release``.
    An undeclared code is a kind defect.
    """
    raise NotImplementedError("builder B: waits.ask (a step asked the client a question)")


def ctx_answer(rt: Runtime, run: StepRun, code: str) -> str | None:
    """Ctx.answer: the answer held for this job and code, recorded in ``run.consumed`` for the memo hash."""
    raise NotImplementedError("builder B: waits.ctx_answer")


def open_approval(
    rt: Runtime, conn: sqlite3.Connection, run: StepRun, effect_ids: tuple[int, ...], *, now: float
) -> None:
    """Inside the step's commit: open an approval wait for the held acts, stage the ``ask_approver``
    effect, ``approval_requested`` (running -> waiting_approval). Called after the acts' events (D4).
    """
    raise NotImplementedError("builder B: waits.open_approval (an act held at the prepares level)")


def open_cost_wait(rt: Runtime, run: StepRun, limit: str) -> Next:
    """The cost question: a cost_consent wait recording ``limit`` ("cap" or "allowance"),
    ``question_asked`` (running -> waiting_client) and the runner's cost question. Returns ``release``.
    """
    raise NotImplementedError("builder B: waits.open_cost_wait (the client is asked about the cost limit)")
