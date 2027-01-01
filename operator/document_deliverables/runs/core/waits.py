"""Waits on a person: a client's answer, the client's consent to go over a cost limit, an approval.

Builder B owns this file. Each wait has a deadline (``WAIT_S``, a week) read
from the Clock port; the question's words come from the declaration
(responses.stage_question), the cost question's from the runner. A wait costs
nothing while it is open: the job holds no slot and no child.

An answer is held in the ``waits`` table, never in the task: ``ctx_answer``
reads the newest answered client wait for the code, so the step that asked
reads exactly what was recorded, after a kill as before one.

The ending helpers (``end_could_not``, ``settle_at_ending``) live here because
every way a person's silence or refusal ends a task goes through them, help's
included, so "could not" is told the same way whichever wait ended it, and
nothing but the ending's own response is ever sent for a task after it ends.

Every request to a person carries the id of the wait it opens (the question's
idem key, the approver's ``wait``), and an answer is applied only to the wait
it names: a late or redelivered answer can never settle a newer question.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from document_deliverables.runs.core import effects, events, responses, store
from document_deliverables.runs.core.declaration import KindDecl
from document_deliverables.runs.core.runtime import CtxRefused, Next, Runtime, RunnerDefect, StepRun
from document_deliverables.runs.ports.errors import NotSupported

WAIT_S = 604_800
COST_QUESTION = responses.COST_QUESTION

# What an expired wait ends in, by its kind.
EXPIRY_REASON = {
    "client_answer": "question_unanswered",
    "cost_consent": "cost_declined",
    "approval": "approval_expired",
}
# The state a task must be in while each kind of wait is open.
WAIT_STATE = {"client_answer": "waiting_client", "cost_consent": "waiting_client", "approval": "waiting_approval"}
# Tells that must not go out once a task has ended: their news is no longer true.
STALE_TELLS = ("here_it_is", "need_something")


# -- shared by every way a wait or help ends a task ------------------------------------------------


def decl_of(rt: Runtime, row: sqlite3.Row) -> KindDecl | None:
    """The task's current declaration, or None when its kind is not loadable (the runner's words are used)."""
    kind = rt.registry.get(str(row["kind"]))
    return None if kind is None else kind.decl


def cancel_stale_tells(conn: sqlite3.Connection, task_id: int, *, now: float) -> None:
    """A "Here it is." or a question not yet attempted is withdrawn when the task ends without it."""
    conn.execute(
        "UPDATE effects SET state = 'cancelled', updated_at = ? WHERE job_id = ? AND act = 'tell' "
        "AND state = 'pending' AND attempted = 0 AND verb IN (?, ?)",
        (now, task_id, *STALE_TELLS),
    )


def cancel_held_acts(conn: sqlite3.Connection, task_id: int, *, now: float) -> None:
    """Every act still held for approval is cancelled, so it can never go out (D15)."""
    rows = conn.execute(
        "SELECT id, verb FROM effects WHERE job_id = ? AND state = 'held' ORDER BY id", (task_id,)
    ).fetchall()
    for row in rows:
        conn.execute("UPDATE effects SET state = 'cancelled', updated_at = ? WHERE id = ?", (now, row["id"]))
        events.append(conn, task_id, "effect_cancelled", now, {"verb": row["verb"], "effect": row["id"]})


def lookup_of(rt: Runtime, eff: sqlite3.Row) -> bool | None:
    """Whether the receiver holds this effect: True, False, or None when it keeps no lookup."""
    key, act = str(eff["idem_key"]), str(eff["act"])
    try:
        if act in effects.ACT_KINDS:
            return rt.ports.doorway.lookup(key) is not None
        if act == "tell":
            return bool(rt.ports.responder.lookup(key))
        if act == "ask_approver":
            return bool(rt.ports.approver.lookup(key))
        return bool(rt.ports.helper.lookup(key))
    except NotSupported:
        return None


def settle_at_ending(rt: Runtime, conn: sqlite3.Connection, task_id: int, *, now: float) -> None:
    """Every effect of the task still on its way is settled once, so nothing goes out after the ending.

    Never attempted (or held): cancelled. Attempted and unconfirmed: asked of
    the receiver once; found is confirmed, not found is cancelled, and with no
    lookup it is recorded unknown and never sent again. Performed (``sent``):
    it happened, so it is confirmed.
    """
    rows = conn.execute(
        "SELECT * FROM effects WHERE job_id = ? AND state IN ('held', 'pending', 'sent') ORDER BY id", (task_id,)
    ).fetchall()
    for eff in rows:
        if eff["state"] == "sent":
            found: bool | None = True
        elif eff["state"] == "held" or not eff["attempted"]:
            found = False
        else:
            found = lookup_of(rt, eff)
        _settle_one(conn, eff, found, now=now)


_SETTLED = {
    True: ("confirmed", "effect_confirmed"),
    False: ("cancelled", "effect_cancelled"),
    None: ("unknown", "effect_unknown"),
}


def _settle_one(conn: sqlite3.Connection, eff: sqlite3.Row, found: bool | None, *, now: float) -> None:
    state, event = _SETTLED[found]
    conn.execute("UPDATE effects SET state = ?, updated_at = ? WHERE id = ?", (state, now, eff["id"]))
    task_id = int(eff["job_id"])
    if eff["act"] in effects.ACT_KINDS:
        events.append(conn, task_id, event, now, {"verb": eff["verb"], "effect": eff["id"], "at_ending": True})
    elif eff["act"] == "tell" and found:
        events.append(conn, task_id, "response_sent", now, {"which": eff["verb"]})


def end_could_not(
    rt: Runtime, conn: sqlite3.Connection, task_id: int, reason: str, *, now: float, epoch: int | None = None
) -> None:
    """Inside the caller's transaction: ``could_not`` with its reason, and the could-not response (D6).
    Everything else of the task still on its way is settled first (``settle_at_ending``)."""
    row = store.task(conn, task_id)
    settle_at_ending(rt, conn, task_id, now=now)
    store.transition(conn, task_id, "could_not", "could_not", now=now, epoch=epoch, reason=reason)
    responses.stage_could_not(conn, task_id, decl_of(rt, row), reason, now=now)


def close_wait(conn: sqlite3.Connection, wait_id: int, state: str, *, now: float, answer: Any = None) -> None:
    conn.execute(
        "UPDATE waits SET state = ?, answer_json = ?, closed_at = ? WHERE id = ?",
        (state, None if answer is None else json.dumps(answer), now, wait_id),
    )


def named_wait(conn: sqlite3.Connection, task_id: int, wait_id: int, kind: str) -> sqlite3.Row | None:
    """The open wait an answer names, if it is this task's and of this kind; any other answers nothing."""
    return conn.execute(
        "SELECT * FROM waits WHERE id = ? AND job_id = ? AND wait_kind = ? AND state = 'open'",
        (wait_id, task_id, kind),
    ).fetchone()


def has_open_question(conn: sqlite3.Connection, task_id: int, code: str) -> bool:
    found = conn.execute(
        "SELECT 1 FROM waits WHERE job_id = ? AND wait_kind = 'client_answer' AND code = ? AND state = 'open'",
        (task_id, code),
    ).fetchone()
    return found is not None


def _insert_wait(
    conn: sqlite3.Connection,
    run: StepRun,
    kind: str,
    code: str | None,
    *,
    now: float,
    effect_id: int | None = None,
    limit: str | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO waits (job_id, generation, step, wait_kind, code, effect_id, limit_hit, deadline, state, "
        "opened_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
        (run.task_id, run.claim.generation, run.step.id, kind, code, effect_id, limit, now + WAIT_S, now),
    )
    return int(cur.lastrowid or 0)


def _end_attempt(conn: sqlite3.Connection, run: StepRun, outcome: str, *, now: float) -> None:
    """The attempt ends in the transaction that decides it; a person's turn is not a failed attempt."""
    conn.execute("UPDATE attempts SET ended_at = ?, outcome = ? WHERE id = ?", (now, outcome, run.attempt_id))
    conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ? AND lease_epoch = ?", (run.task_id, run.claim.epoch))


# -- tick phase 2 ---------------------------------------------------------------------------------


def expire_due(rt: Runtime) -> None:
    """Tick phase 2: every open wait past its deadline: ``wait_expired``, then the ending it implies.

    A client wait ends ``could_not / question_unanswered``; a cost wait
    ``could_not / cost_declined``; an approval ``effect_cancelled`` then
    ``could_not / approval_expired``. Each wait in its own transaction, so a
    store fault leaves the rest for the next tick.
    """
    now = rt.now()
    rows = rt.store.conn.execute(
        "SELECT id, job_id FROM waits WHERE state = 'open' AND deadline <= ? ORDER BY id", (now,)
    ).fetchall()
    for wait_id, task_id in rows:
        if int(task_id) in rt.set_aside:
            continue
        with rt.store.tx() as conn:
            _expire_one(rt, conn, int(wait_id), now=now)


def _expire_one(rt: Runtime, conn: sqlite3.Connection, wait_id: int, *, now: float) -> None:
    wait = conn.execute("SELECT * FROM waits WHERE id = ?", (wait_id,)).fetchone()
    if wait is None or wait["state"] != "open":
        return
    task_id = int(wait["job_id"])
    if store.task(conn, task_id)["state"] != WAIT_STATE[wait["wait_kind"]]:
        raise RunnerDefect(f"task {task_id}: wait {wait_id} is open but the task is not waiting on it", task_id)
    close_wait(conn, wait_id, "expired", now=now)
    events.append(conn, task_id, "wait_expired", now, {"wait": wait_id, "kind": wait["wait_kind"]})
    end_could_not(rt, conn, task_id, EXPIRY_REASON[wait["wait_kind"]], now=now)


# -- a step asked the client ----------------------------------------------------------------------


def ask(rt: Runtime, run: StepRun, code: str) -> Next:
    """The step returned Ask(code). A stored, unused answer for the code records ``answered`` and returns
    ``continue`` (D10); otherwise open a client wait, ``question_asked``, stage the question, ``release``.
    An undeclared code is a kind defect.
    """
    if code not in run.step.asks or code not in run.claim.decl.questions:
        return effects.open_kind_defect(rt, run, f"step {run.step.id!r} asked undeclared question {code!r}")
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        _end_attempt(conn, run, "ask", now=now)
        if _use_stored_answer(conn, run, code, now=now):
            return "continue"
        wait_id = _insert_wait(conn, run, "client_answer", code, now=now)
        store.transition(
            conn, run.task_id, "waiting_client", "question_asked", now=now, epoch=run.claim.epoch, data={"code": code}
        )
        responses.stage_question(conn, run.task_id, run.claim.decl, code, wait_id, now=now)
    effects.send_outbox(rt, run.task_id)
    return "release"


def _use_stored_answer(conn: sqlite3.Connection, run: StepRun, code: str, *, now: float) -> bool:
    """D10: an answer for this code that arrived while no question was open is used now, and only once."""
    rows = conn.execute(
        "SELECT id, payload_json FROM signals WHERE job_id = ? AND type = 'answer' AND state = 'stored' ORDER BY id",
        (run.task_id,),
    ).fetchall()
    for signal_id, payload_json in rows:
        payload = json.loads(payload_json)
        if payload.get("code") != code:
            continue
        conn.execute("UPDATE signals SET state = 'applied', applied_at = ? WHERE id = ?", (now, signal_id))
        wait_id = _insert_wait(conn, run, "client_answer", code, now=now)
        close_wait(conn, wait_id, "answered", now=now, answer=str(payload.get("value", "")))
        events.append(conn, run.task_id, "answered", now, {"code": code, "signal": signal_id})
        return True
    return False


def ctx_answer(rt: Runtime, run: StepRun, code: str) -> str | None:
    """Ctx.answer: the answer held for this task and code, recorded in ``run.consumed`` for the memo hash."""
    if code not in run.step.asks:
        raise CtxRefused(f"step {run.step.id!r} declares no question {code!r}")
    row = rt.store.conn.execute(
        "SELECT answer_json FROM waits WHERE job_id = ? AND wait_kind = 'client_answer' AND code = ? "
        "AND state = 'answered' ORDER BY id DESC",
        (run.task_id, code),
    ).fetchone()
    if row is None or row[0] is None:
        return None
    value = str(json.loads(row[0]))
    run.consumed[f"answer:{code}"] = value
    return value


def resolve_answer(
    rt: Runtime, conn: sqlite3.Connection, task_id: int, wait_id: int, code: str, value: str, *, now: float
) -> bool:
    """A client answer meets the question it names: ``answered`` and back to queued (D8)."""
    wait = named_wait(conn, task_id, wait_id, "client_answer")
    if wait is None or wait["code"] != code:
        return False
    close_wait(conn, int(wait["id"]), "answered", now=now, answer=value)
    store.transition(conn, task_id, "queued", "answered", now=now, data={"code": code, "wait": int(wait["id"])})
    return True


# -- an act held for approval ---------------------------------------------------------------------


def open_approval(
    rt: Runtime, conn: sqlite3.Connection, run: StepRun, effect_ids: tuple[int, ...], *, now: float
) -> None:
    """Inside the step's commit: open an approval wait for the held acts, stage the ``ask_approver``
    effect, ``approval_requested`` (running -> waiting_approval). Called after the acts' events (D4).
    """
    wait_id = _insert_wait(conn, run, "approval", None, now=now, effect_id=effect_ids[0])
    about = {"job_id": run.task_id, "step": run.step.id, "effects": list(effect_ids), "wait": wait_id}
    conn.execute(
        "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, state, "
        "staged_at, updated_at) VALUES (?, ?, ?, ?, 'ask_approver', 'approve', 'approver', ?, 'pending', ?, ?)",
        (
            run.task_id,
            run.claim.generation,
            run.step.id,
            f"{run.task_id}:{run.claim.generation}:approval:{wait_id}",
            json.dumps(about, sort_keys=True),
            now,
            now,
        ),
    )
    store.transition(
        conn, run.task_id, "waiting_approval", "approval_requested", now=now, epoch=run.claim.epoch, data=about
    )


def resolve_approval(
    rt: Runtime, conn: sqlite3.Connection, task_id: int, wait_id: int, approved: bool, *, now: float
) -> bool:
    """The approver's answer to the approval it names: release the held acts, or cancel them and end.

    The level is read again at release: a routine lowered to "surfaces" while
    the act waited may no longer act at all, so its approval counts as a refusal.
    """
    wait = named_wait(conn, task_id, wait_id, "approval")
    if wait is None:
        return False
    close_wait(conn, int(wait["id"]), "answered", now=now, answer=approved)
    lowered = approved and rt.ports.level.level(str(store.task(conn, task_id)["routine_id"])) == "surfaces"
    if not approved or lowered:
        events.append(conn, task_id, "refused", now, {"wait": int(wait["id"]), "level_lowered": lowered})
        end_could_not(rt, conn, task_id, "not_approved", now=now)
        return True
    store.transition(conn, task_id, "queued", "approved", now=now, data={"wait": int(wait["id"])})
    rows = conn.execute("SELECT id, verb FROM effects WHERE job_id = ? AND state = 'held' ORDER BY id", (task_id,))
    for row in rows.fetchall():
        conn.execute("UPDATE effects SET state = 'pending', updated_at = ? WHERE id = ?", (now, row["id"]))
        events.append(conn, task_id, "effect_released", now, {"verb": row["verb"], "effect": row["id"]})
    return True


# -- the cost question ----------------------------------------------------------------------------


def open_cost_wait(rt: Runtime, run: StepRun, limit: str) -> Next:
    """The cost question: a cost_consent wait recording ``limit`` ("cap" or "allowance"),
    ``question_asked`` (running -> waiting_client) and the runner's cost question. Returns ``release``.

    The attempt ends here and is not counted (D9): the step will run again from
    the same place once the client agrees, with its paid calls intact.
    """
    if limit not in ("cap", "allowance"):
        raise RunnerDefect(f"task {run.task_id}: a cost limit named {limit!r}", run.task_id)
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        _end_attempt(conn, run, "cost_limit", now=now)
        wait_id = _insert_wait(conn, run, "cost_consent", COST_QUESTION, now=now, limit=limit)
        store.transition(
            conn,
            run.task_id,
            "waiting_client",
            "question_asked",
            now=now,
            epoch=run.claim.epoch,
            data={"code": COST_QUESTION},
        )
        responses.stage_question(conn, run.task_id, run.claim.decl, COST_QUESTION, wait_id, now=now)
    effects.send_outbox(rt, run.task_id)
    return "release"


def resolve_cost(rt: Runtime, conn: sqlite3.Connection, task_id: int, wait_id: int, yes: bool, *, now: float) -> bool:
    """The client's yes or no to the cost question. Yes records ONE grant against the limit that was
    hit and requeues at the same step; no ends ``could_not / cost_declined``. A closed wait takes no second grant.
    """
    wait = named_wait(conn, task_id, wait_id, "cost_consent")
    if wait is None:
        return False
    close_wait(conn, int(wait["id"]), "answered", now=now, answer="yes" if yes else "no")
    data = {"wait": int(wait["id"]), "limit": wait["limit_hit"]}
    if not yes:
        events.append(conn, task_id, "cost_no", now, data)
        end_could_not(rt, conn, task_id, "cost_declined", now=now)
        return True
    _grant(conn, task_id, int(wait["generation"]), str(wait["limit_hit"]))
    store.transition(conn, task_id, "queued", "cost_yes", now=now, data=data)
    return True


def _grant(conn: sqlite3.Connection, task_id: int, generation: int, limit: str) -> None:
    """One more of whichever limit was hit: the generation's cap again, or the allowance again for this task."""
    run = conn.execute(
        "SELECT cost_cap FROM runs WHERE job_id = ? AND generation = ?", (task_id, generation)
    ).fetchone()
    if limit == "cap":
        conn.execute(
            "UPDATE runs SET cost_granted = cost_granted + ? WHERE job_id = ? AND generation = ?",
            (int(run["cost_cap"]), task_id, generation),
        )
        return
    allowance = conn.execute("SELECT limit_micros FROM allowance WHERE id = 1").fetchone()[0]
    more = int(allowance) if allowance is not None else int(run["cost_cap"])
    conn.execute(
        "UPDATE runs SET allowance_override = allowance_override + ? WHERE job_id = ? AND generation = ?",
        (more, task_id, generation),
    )


def cancel_open_waits(conn: sqlite3.Connection, task_id: int, *, now: float) -> None:
    """A stop during a wait cancels it (D7); a held act it was waiting on is cancelled with it."""
    for wait in conn.execute("SELECT id, wait_kind FROM waits WHERE job_id = ? AND state = 'open'", (task_id,)):
        close_wait(conn, int(wait["id"]), "cancelled", now=now)
        events.append(conn, task_id, "wait_cancelled", now, {"wait": int(wait["id"]), "kind": wait["wait_kind"]})
    cancel_held_acts(conn, task_id, now=now)
