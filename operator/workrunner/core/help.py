"""Help from the client's ops workspace: clear one obstacle and hand the job back, or step in.

Builder B owns this file. A help row is an obstacle from the moment it opens
(D13; the ``obstacles`` view). The request to the helper is an ``ask_helper``
effect in the outbox (verb ``request`` to clear, ``step_in`` for a step-in), so
a kill cannot lose it. Nothing is told to the client while ``waiting_help``.

Round trips are counted per generation from the help rows themselves, so a new
generation starts with a fresh count and nothing has to remember to reset one.
Once a generation has stepped in, every later block in it is a step-in too:
the helper hands back the result of any step that blocks after that.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from workrunner.core import crashpoint, effects, events, reruns, responses, steps, store, waits
from workrunner.core.declaration import DEFAULT_HELP
from workrunner.core.runtime import Claim, Next, Runtime, StepRun

# Obstacles over an outside act: clearing one settles the act (effects.resolve_after_help).
ACT_OBSTACLES = ("effect_unknown", "readback_mismatch")


def _limits(rt: Runtime, row: sqlite3.Row) -> dict[str, int]:
    decl = waits.decl_of(rt, row)
    if decl is None:
        return dict(DEFAULT_HELP)
    return {
        "max_round_trips": decl.max_round_trips,
        "time_limit_s": decl.time_limit_s,
        "step_in_limit_s": decl.step_in_limit_s,
    }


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
    row = store.job(conn, job_id)
    generation = int(row["generation"])
    limits = _limits(rt, row)
    opened, stepped = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(mode = 'step_in'), 0) FROM help_requests WHERE job_id = ? AND generation = ?",
        (job_id, generation),
    ).fetchone()
    step_in = int(stepped) > 0 or int(opened) + 1 > limits["max_round_trips"]
    window = limits["step_in_limit_s"] if step_in else limits["time_limit_s"]
    cur = conn.execute(
        "INSERT INTO help_requests (job_id, generation, step, stop_code, tried, mode, state, deadline, "
        "step_in_deadline, opened_at) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)",
        (
            job_id,
            generation,
            step,
            stop_code,
            tried,
            "step_in" if step_in else "clear",
            now + window,
            now + window if step_in else None,
            now,
        ),
    )
    help_id = int(cur.lastrowid or 0)
    conn.execute(
        "UPDATE jobs SET help_round = ?, step_in = MAX(step_in, ?) WHERE id = ? AND lease_epoch = ?",
        (int(opened) + 1, int(step_in), job_id, int(row["lease_epoch"])),
    )
    data = {"help": help_id, "step": step, "stop_code": stop_code}
    store.transition(conn, job_id, "waiting_help", "help_requested", now=now, epoch=epoch, data=data)
    if step_in:
        events.append(conn, job_id, "step_in_started", now, {"help": help_id})
    _stage_request(conn, row, help_id, "step_in" if step_in else "request", data, now=now)
    return help_id


def _stage_request(
    conn: sqlite3.Connection, row: sqlite3.Row, help_id: int, verb: str, data: dict[str, Any], *, now: float
) -> None:
    """The request to the helper, in the outbox: one per help row and mode, so a switch to step-in asks again."""
    job_id, generation = int(row["id"]), int(row["generation"])
    conn.execute(
        "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, state, "
        "staged_at, updated_at) VALUES (?, ?, ?, ?, 'ask_helper', ?, 'helper', ?, 'pending', ?, ?)",
        (
            job_id,
            generation,
            data.get("step"),
            f"{job_id}:{generation}:help:{help_id}:{verb}",
            verb,
            json.dumps({**data, "job_id": job_id, "mode": verb}, sort_keys=True),
            now,
            now,
        ),
    )


def on_need_help(rt: Runtime, run: StepRun, stop_code: str, tried: str) -> Next:
    """The step returned NeedHelp. The code must be declared in the kind's [stops]; an undeclared one
    is a kind defect. Opens help at the step and returns ``release``.
    """
    if stop_code not in run.claim.decl.stops:
        return effects.open_kind_defect(rt, run, f"step {run.step.id!r} asked for help with undeclared {stop_code!r}")
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'need_help' WHERE id = ?", (now, run.attempt_id))
        open_help(
            rt, conn, run.job_id, step=run.step.id, stop_code=stop_code, tried=tried, now=now, epoch=run.claim.epoch
        )
    crashpoint.hit("request_staged", run.job_id)
    effects.send_outbox(rt, run.job_id)
    return "release"


def ctx_clearance(rt: Runtime, run: StepRun) -> str | None:
    """Ctx.clearance: what the helper said when clearing this step, recorded in ``run.consumed``."""
    row = rt.store.conn.execute(
        "SELECT clearance_json FROM help_requests WHERE job_id = ? AND generation = ? AND step = ? "
        "AND state = 'cleared' ORDER BY id DESC",
        (run.job_id, run.claim.generation, run.step.id),
    ).fetchone()
    if row is None or row[0] is None:
        return None
    value = str(json.loads(row[0]))
    run.consumed["clearance"] = value
    return value


# -- the helper's answers (called by signals.apply_pending, inside its transaction) ----------------


def open_row(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM help_requests WHERE job_id = ? AND state = 'open' ORDER BY id DESC", (job_id,)
    ).fetchone()


def _settle_acts(conn: sqlite3.Connection, help_row: sqlite3.Row, applied: bool, *, now: float) -> None:
    """The helper's word on an act whose outcome was unknown or failed its read-back."""
    rows = conn.execute(
        "SELECT id FROM effects WHERE job_id = ? AND generation = ? AND state IN ('unknown', 'failed') "
        "AND (? IS NULL OR step = ?) ORDER BY id",
        (help_row["job_id"], help_row["generation"], help_row["step"], help_row["step"]),
    ).fetchall()
    for (effect_id,) in rows:
        effects.resolve_after_help(conn, int(effect_id), applied=applied, now=now)


def clear(rt: Runtime, conn: sqlite3.Connection, job_id: int, payload: dict[str, Any], *, now: float) -> bool:
    """``help_cleared``: back to queued at the same step with the clearance. An act obstacle needs the
    helper to say whether the act happened (``applied``); a clearance without it settles nothing.
    """
    row = open_row(conn, job_id)
    if row is None or row["mode"] != "clear":
        return False
    applied = payload.get("applied")
    if row["stop_code"] in ACT_OBSTACLES:
        if not isinstance(applied, bool):
            return False
        _settle_acts(conn, row, applied, now=now)
    clearance = str(payload.get("clearance", ""))
    conn.execute(
        "UPDATE help_requests SET state = 'cleared', clearance_json = ?, closed_at = ? WHERE id = ?",
        (json.dumps(clearance), now, row["id"]),
    )
    conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ?", (job_id,))
    store.transition(conn, job_id, "queued", "help_cleared", now=now, data={"help": int(row["id"])})
    reruns.after_help(rt, conn, job_id, now=now)
    return True


def step_in_result(rt: Runtime, conn: sqlite3.Connection, job_id: int, result: Any, *, now: float) -> bool:
    """The helper hands back the blocked step's result: saved as that step's commit (D13) and the job goes
    on from the next step, so the runner, not the helper, files and replies. On an act obstacle the
    step-in means the helper did the act.
    """
    row = open_row(conn, job_id)
    if row is None or row["mode"] != "step_in":
        return False
    claim = _claim_for(rt, conn, row)
    if row["stop_code"] not in ACT_OBSTACLES and claim is None:
        return False
    conn.execute(
        "UPDATE help_requests SET state = 'stepped_in', result_json = ?, closed_at = ? WHERE id = ?",
        (json.dumps(result, sort_keys=True), now, row["id"]),
    )
    store.transition(conn, job_id, "queued", "step_in_result", now=now, data={"help": int(row["id"])})
    if row["stop_code"] in ACT_OBSTACLES:
        _settle_acts(conn, row, True, now=now)
    elif claim is not None:
        _commit_handed_back(conn, claim, str(row["step"]), result, now=now)
    conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ?", (job_id,))
    reruns.after_help(rt, conn, job_id, now=now)
    return True


def _claim_for(rt: Runtime, conn: sqlite3.Connection, help_row: sqlite3.Row) -> Claim | None:
    """The blocked step, on the job's current declaration; None when it cannot take a result."""
    job = store.job(conn, int(help_row["job_id"]))
    kind = rt.registry.get(str(job["kind"]))
    step = help_row["step"]
    if kind is None or step is None or step not in kind.decl.order:
        return None
    return Claim(int(job["id"]), int(job["lease_epoch"]), int(job["generation"]), kind.decl, kind.dir)


def _commit_handed_back(conn: sqlite3.Connection, claim: Claim, step_id: str, result: Any, *, now: float) -> None:
    """Saved under the input hash of the step's last attempt, as if the step had returned it."""
    found = conn.execute(
        "SELECT input_hash FROM attempts WHERE job_id = ? AND generation = ? AND step = ? ORDER BY id DESC",
        (claim.job_id, claim.generation, step_id),
    ).fetchone()
    input_hash = "" if found is None else str(found[0])
    run = StepRun(claim=claim, step=claim.decl.step(step_id), number=0, input_hash=input_hash, attempt_id=0)
    steps.commit_result(conn, run, result, source="step_in", now=now)
    following = claim.decl.next_after(step_id)
    conn.execute(
        "UPDATE jobs SET cursor_step = ? WHERE id = ?",
        (following if following is not None else steps.DONE_CURSOR, claim.job_id),
    )
    if following is None:
        needs = effects.act_ids(conn, claim.job_id, claim.generation)
        responses.stage_here_it_is(conn, claim.job_id, needs, now=now)


def cancel_open(conn: sqlite3.Connection, job_id: int, *, now: float) -> bool:
    """A stop during help closes the help row. True when one was open."""
    row = open_row(conn, job_id)
    if row is None:
        return False
    conn.execute("UPDATE help_requests SET state = 'cancelled', closed_at = ? WHERE id = ?", (now, row["id"]))
    return True


# -- tick phase 2 ---------------------------------------------------------------------------------


def expire_due(rt: Runtime) -> None:
    """Tick phase 2: a help row past ``time_limit_s`` turns step-in (``step_in_started``); a step-in past
    ``step_in_limit_s`` records ``help_expired`` and ends ``could_not / step_in_unanswered``.
    """
    now = rt.now()
    rows = rt.store.conn.execute(
        "SELECT id, job_id FROM help_requests WHERE state = 'open' AND (deadline <= ? OR step_in_deadline <= ?) "
        "ORDER BY id",
        (now, now),
    ).fetchall()
    for help_id, job_id in rows:
        if int(job_id) in rt.set_aside:
            continue
        with rt.store.tx() as conn:
            row = conn.execute("SELECT * FROM help_requests WHERE id = ?", (help_id,)).fetchone()
            if row is None or row["state"] != "open":
                continue
            if row["mode"] == "clear":
                _switch_to_step_in(rt, conn, row, now=now)
            else:
                _expire_step_in(rt, conn, row, now=now)


def _switch_to_step_in(rt: Runtime, conn: sqlite3.Connection, row: sqlite3.Row, *, now: float) -> None:
    job = store.job(conn, int(row["job_id"]))
    deadline = now + _limits(rt, job)["step_in_limit_s"]
    conn.execute(
        "UPDATE help_requests SET mode = 'step_in', deadline = ?, step_in_deadline = ? WHERE id = ?",
        (deadline, deadline, row["id"]),
    )
    conn.execute("UPDATE jobs SET step_in = 1 WHERE id = ?", (job["id"],))
    events.append(conn, int(job["id"]), "step_in_started", now, {"help": int(row["id"])})
    data = {"help": int(row["id"]), "step": row["step"], "stop_code": row["stop_code"]}
    _stage_request(conn, job, int(row["id"]), "step_in", data, now=now)


def _expire_step_in(rt: Runtime, conn: sqlite3.Connection, row: sqlite3.Row, *, now: float) -> None:
    job_id = int(row["job_id"])
    conn.execute("UPDATE help_requests SET state = 'expired', closed_at = ? WHERE id = ?", (now, row["id"]))
    events.append(conn, job_id, "help_expired", now, {"help": int(row["id"])})
    waits.end_could_not(rt, conn, job_id, "step_in_unanswered", now=now)
    reruns.after_help(rt, conn, job_id, now=now)
