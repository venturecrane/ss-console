"""Help from the client's ops workspace: clear one obstacle and hand the task back, or step in.

Builder B owns this file. A help row is an obstacle from the moment it opens
(D13; the ``obstacles`` view). The request to the helper is an ``ask_helper``
effect in the outbox (verb ``request`` to clear, ``step_in`` for a step-in), so
a kill cannot lose it. Nothing is told to the client while ``waiting_help``.

Round trips are counted per generation from the help rows themselves, so a new
generation starts with a fresh count and nothing has to remember to reset one.
Once a generation has stepped in, every later block in it is a step-in too:
the helper hands back the result of any step that blocks after that. A help
row with no step (the kind could not be loaded, say) has no result to hand
back, so it never becomes a step-in: it stays clearable for the time limit and
the step-in limit together, then ends ``could_not``.

Every answer from the helper names the help row it answers (``help`` in the
signal, echoed from the request); an answer naming any other row, a closed
one included, changes nothing.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from document_deliverables.runs.core import (
    crashpoint,
    effects,
    events,
    reruns,
    responses,
    second,
    spend,
    states,
    steps,
    store,
    waits,
    work,
)
from document_deliverables.runs.core.declaration import DEFAULT_HELP
from document_deliverables.runs.core.runtime import Claim, Next, Runtime, StepRun

# Obstacles over an outside act: clearing one settles the act (effects.resolve_after_help).
ACT_OBSTACLES = ("effect_unknown", "readback_mismatch")
# The runner's own stop codes that are the step's ending (its attempts used up, its check failed twice).
STEP_ENDINGS = ("attempts_exhausted", "check_failed")
# A kind's stops that say the step could not run at all, not that a run's answer was wrong: help sets nothing
# aside for them, so after a clearance every settled run replays and none is paid twice. brief_version_unknown:
# a task planned on brief versions newer than the release running it, met after a release is taken back; its
# settled runs were made with the right words and stand.
SETS_NOTHING_ASIDE = ("brief_version_unknown",)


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
    task_id: int,
    *,
    step: str | None,
    stop_code: str,
    tried: str,
    now: float,
    epoch: int | None = None,
    second_record: dict[str, Any] | None = None,
    stopped_on: str = "",
) -> int:
    """Inside the caller's transaction: open a help row (step-in mode past max_round_trips), stage the
    request, ``help_requested`` (running or queued -> waiting_help) and, in step-in mode,
    ``step_in_started``. Returns the help row id. ``second_record``: what the second agent answered
    (core/second.py), kept on the row; the rows it cleared itself never count as a person's round trip.
    """
    row = store.task(conn, task_id)
    generation = int(row["generation"])
    limits = _limits(rt, row)
    opened, stepped = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(mode = 'step_in'), 0) FROM help_requests WHERE job_id = ? AND generation = ? "
        "AND cleared_by IS NULL",
        (task_id, generation),
    ).fetchone()
    step_in = step is not None and (int(stepped) > 0 or int(opened) + 1 > limits["max_round_trips"])
    window = limits["step_in_limit_s"] if step_in else limits["time_limit_s"]
    if step is None:
        window = limits["time_limit_s"] + limits["step_in_limit_s"]
    cur = conn.execute(
        "INSERT INTO help_requests (job_id, generation, step, stop_code, tried, mode, state, deadline, "
        "step_in_deadline, opened_at, second_json) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?)",
        (
            task_id,
            generation,
            step,
            stop_code,
            tried,
            "step_in" if step_in else "clear",
            now + window,
            now + window if step_in else None,
            now,
            None if second_record is None else json.dumps(second_record, sort_keys=True),
        ),
    )
    help_id = int(cur.lastrowid or 0)
    if step is not None and stopped_on:  # the step names the answer it stopped on: that one is asked anew
        work.set_aside_named(conn, task_id, step, stopped_on)
    elif (
        step is not None
        and stop_code not in SETS_NOTHING_ASIDE
        and (stop_code not in states.RUNNER_STOP_CODES or stop_code in STEP_ENDINGS)
    ):
        # The step's own ending sent it here: the run behind that ending is asked anew after a clearance.
        work.set_aside_last_run(conn, task_id, step)
    conn.execute(
        "UPDATE jobs SET help_round = ?, step_in = MAX(step_in, ?) WHERE id = ? AND lease_epoch = ?",
        (int(opened) + 1, int(step_in), task_id, int(row["lease_epoch"])),
    )
    data = {"help": help_id, "step": step, "stop_code": stop_code}
    store.transition(conn, task_id, "waiting_help", "help_requested", now=now, epoch=epoch, data=data)
    if step_in:
        events.append(conn, task_id, "step_in_started", now, {"help": help_id})
    _stage_request(conn, row, help_id, "step_in" if step_in else "request", data, now=now)
    return help_id


def _stage_request(
    conn: sqlite3.Connection, row: sqlite3.Row, help_id: int, verb: str, data: dict[str, Any], *, now: float
) -> None:
    """The request to the helper, in the outbox: one per help row and mode, so a switch to step-in asks again."""
    task_id, generation = int(row["id"]), int(row["generation"])
    conn.execute(
        "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, state, "
        "staged_at, updated_at) VALUES (?, ?, ?, ?, 'ask_helper', ?, 'helper', ?, 'pending', ?, ?)",
        (
            task_id,
            generation,
            data.get("step"),
            f"{task_id}:{generation}:help:{help_id}:{verb}",
            verb,
            json.dumps({**data, "job_id": task_id, "mode": verb}, sort_keys=True),
            now,
            now,
        ),
    )


def on_need_help(rt: Runtime, run: StepRun, stop_code: str, tried: str, *, stopped_on: str = "") -> Next:
    """The step returned NeedHelp. The code must be declared in the kind's [stops]; an undeclared one
    is a kind defect. Opens help at the step and returns ``release``.
    """
    if stop_code not in run.claim.decl.stops:
        return effects.open_kind_defect(rt, run, f"step {run.step.id!r} asked for help with undeclared {stop_code!r}")
    # A stop the kind lets the second agent attend may go back to run with its note, nobody asked.
    attended = second.attend(rt, run, stop_code, tried)
    if attended.next is not None:
        return attended.next
    now = rt.now()
    record = attended.record
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'need_help' WHERE id = ?", (now, run.attempt_id))
        if record is not None and record.get("consulted"):
            data = {"step": run.step.id, "cause": record.get("cause"), "answered": record.get("answered")}
            events.append(conn, run.task_id, "second_declined", now, data)
        open_help(
            rt,
            conn,
            run.task_id,
            step=run.step.id,
            stop_code=stop_code,
            tried=tried,
            now=now,
            epoch=run.claim.epoch,
            second_record=record,
            stopped_on=stopped_on,
        )
    crashpoint.hit("request_staged", run.task_id)
    effects.send_outbox(rt, run.task_id)
    return "release"


def ctx_clearance(rt: Runtime, run: StepRun) -> str | None:
    """Ctx.clearance: what the helper said when clearing this step, recorded in ``run.consumed``."""
    row = rt.store.conn.execute(
        "SELECT clearance_json FROM help_requests WHERE job_id = ? AND generation = ? AND step = ? "
        "AND state = 'cleared' ORDER BY id DESC",
        (run.task_id, run.claim.generation, run.step.id),
    ).fetchone()
    if row is None or row[0] is None:
        return None
    value = str(json.loads(row[0]))
    run.consumed["clearance"] = value
    return value


# -- the helper's answers (called by signals.apply_pending, inside its transaction) ----------------


def named_row(conn: sqlite3.Connection, task_id: int, payload: dict[str, Any]) -> sqlite3.Row | None:
    """The open help row an answer names, if it is this task's; a redelivered answer to a closed row is not."""
    help_id = payload.get("help")
    if not isinstance(help_id, int) or isinstance(help_id, bool):
        return None
    return conn.execute(
        "SELECT * FROM help_requests WHERE id = ? AND job_id = ? AND state = 'open'", (help_id, task_id)
    ).fetchone()


def _settle_acts(
    rt: Runtime, conn: sqlite3.Connection, help_row: sqlite3.Row, applied: bool, *, now: float
) -> list[int]:
    """The helper's word on an act whose outcome was unknown or failed its read-back.

    Not applied: back to pending under the same idem key. Applied, on a
    receiver with a lookup: marked sent, so the normal read-back confirms it
    (or finds it wrong again). Applied, with no lookup: confirmed on the
    helper's word; those ids are returned so the help row records it.
    """
    rows = conn.execute(
        "SELECT * FROM effects WHERE job_id = ? AND generation = ? AND state IN ('unknown', 'failed') "
        "AND (? IS NULL OR step = ?) ORDER BY id",
        (help_row["job_id"], help_row["generation"], help_row["step"], help_row["step"]),
    ).fetchall()
    on_word: list[int] = []
    for eff in rows:
        effect_id = int(eff["id"])
        if not applied:
            effects.resolve_after_help(conn, effect_id, applied=False, now=now)
        elif waits.lookup_of(rt, eff) is None:
            effects.resolve_after_help(conn, effect_id, applied=True, now=now)
            on_word.append(effect_id)
        else:
            conn.execute("UPDATE effects SET state = 'sent', updated_at = ? WHERE id = ?", (now, effect_id))
    return on_word


def _act_answer(
    rt: Runtime, conn: sqlite3.Connection, help_row: sqlite3.Row, payload: dict[str, Any], *, now: float
) -> dict[str, Any] | None:
    """An answer over an act must say whether it happened; one that does not settles nothing."""
    applied = payload.get("applied")
    if not isinstance(applied, bool):
        return None
    return {"applied": applied, "confirmed_on_helpers_word": _settle_acts(rt, conn, help_row, applied, now=now)}


def _close(conn: sqlite3.Connection, help_row: sqlite3.Row, state: str, *, now: float, **saved: Any) -> None:
    conn.execute(
        "UPDATE help_requests SET state = ?, clearance_json = ?, result_json = ?, closed_at = ? WHERE id = ?",
        (
            state,
            json.dumps(saved["clearance"]) if "clearance" in saved else None,
            json.dumps(saved["result"], sort_keys=True) if "result" in saved else None,
            now,
            help_row["id"],
        ),
    )


def clear(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], *, now: float) -> bool:
    """``help_cleared``: back to queued at the same step with the clearance. An act obstacle needs the
    helper to say whether the act happened (``applied``); a clearance without it settles nothing. A step-in is
    cleared too: a helper who put the obstacle right need not hand back the step's result.
    """
    row = named_row(conn, task_id, payload)
    if row is None:
        return False
    saved: dict[str, Any] = {"clearance": str(payload.get("clearance", ""))}
    if row["stop_code"] in ACT_OBSTACLES:
        settled = _act_answer(rt, conn, row, payload, now=now)
        if settled is None:
            return False
        saved["result"] = settled
    if row["stop_code"] == "presumed_spend_at_cap":
        spend.absorb_presumed(conn, task_id, int(row["generation"]))
    # A refused call kept as its key's answer would only be refused again, free, whatever was put right since.
    spend.set_aside_failed_calls(conn, task_id, row["step"])
    _close(conn, row, "cleared", now=now, **saved)
    conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ?", (task_id,))
    store.transition(conn, task_id, "queued", "help_cleared", now=now, data={"help": int(row["id"])})
    reruns.after_help(rt, conn, task_id, now=now)
    return True


def step_in_result(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], *, now: float) -> bool:
    """The helper hands back the blocked step's result: saved as that step's commit (D13), with the acts
    the step declares staged by the runner as if the step had staged them, and the task goes on from the
    next step, so the runner, not the helper, files and replies. On an act obstacle the step-in says
    whether the act happened, exactly as a clearance does.
    """
    row = named_row(conn, task_id, payload)
    if row is None or row["mode"] != "step_in":
        return False
    data = {"help": int(row["id"])}
    if row["stop_code"] in ACT_OBSTACLES:
        settled = _act_answer(rt, conn, row, payload, now=now)
        if settled is None:
            return False
        _close(conn, row, "stepped_in", now=now, result=settled)
        store.transition(conn, task_id, "queued", "step_in_result", now=now, data=data)
    else:
        run = _handed_back_run(rt, conn, row, payload)
        if run is None:
            return False
        _close(conn, row, "stepped_in", now=now, result=payload["result"])
        store.transition(conn, task_id, "queued", "step_in_result", now=now, data=data)
        _commit_handed_back(rt, conn, run, payload["result"], now=now)
    conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ?", (task_id,))
    reruns.after_help(rt, conn, task_id, now=now)
    return True


def _claim_for(rt: Runtime, conn: sqlite3.Connection, help_row: sqlite3.Row) -> Claim | None:
    """The blocked step, on the task's current declaration; None when it cannot take a result."""
    task = store.task(conn, int(help_row["job_id"]))
    kind = rt.registry.get(str(task["kind"]))
    step = help_row["step"]
    if kind is None or step is None or step not in kind.decl.order:
        return None
    return Claim(int(task["id"]), int(task["lease_epoch"]), int(task["generation"]), kind.decl, kind.dir)


def _handed_back_run(
    rt: Runtime, conn: sqlite3.Connection, help_row: sqlite3.Row, payload: dict[str, Any]
) -> StepRun | None:
    """The step attempt a step-in stands for, or None when the hand-back cannot be taken as it is.

    Refused: no result, an act the step declares left out (or one it does not
    declare), or acts the level does not let this routine take now.
    """
    claim = _claim_for(rt, conn, help_row)
    if claim is None or "result" not in payload:
        return None
    step = claim.decl.step(str(help_row["step"]))
    acts = _handed_back_acts(step.effects, payload.get("effects"))
    if acts is None:
        return None
    found = conn.execute(
        "SELECT input_hash FROM attempts WHERE job_id = ? AND generation = ? AND step = ? ORDER BY id DESC",
        (claim.task_id, claim.generation, step.id),
    ).fetchone()
    run = StepRun(claim=claim, step=step, number=0, input_hash="" if found is None else str(found[0]), attempt_id=0)
    run.effects.extend(acts)
    if effects.level_refuses(rt, run):
        return None
    return run


def _handed_back_acts(declared: tuple[str, ...], given: Any) -> list[dict[str, Any]] | None:
    """Each declared act as ``{key: {"target", "payload"}}``, in the shape Ctx.effect stages."""
    if not declared:
        return [] if not given else None
    if not isinstance(given, dict):
        return None
    out: list[dict[str, Any]] = []
    for key, spec in given.items():
        verb = str(key).partition(":")[0]
        if verb not in declared or not isinstance(spec, dict):
            return None
        if not isinstance(spec.get("target"), str) or not isinstance(spec.get("payload"), dict):
            return None
        out.append({"key": str(key), "verb": verb, "target": spec["target"], "payload": spec["payload"]})
    return out if {a["verb"] for a in out} == set(declared) else None


def _commit_handed_back(rt: Runtime, conn: sqlite3.Connection, run: StepRun, result: Any, *, now: float) -> None:
    """Saved under the input hash of the step's last attempt, its acts staged through the one staging path."""
    claim = run.claim
    steps.commit_result(conn, run, result, source="step_in", now=now)
    effects.stage_step_effects(rt, conn, run, now=now)
    following = claim.decl.next_after(run.step.id)
    conn.execute(
        "UPDATE jobs SET cursor_step = ? WHERE id = ?",
        (following if following is not None else steps.DONE_CURSOR, claim.task_id),
    )
    if following is None:
        needs = effects.act_ids(conn, claim.task_id, claim.generation)
        responses.stage_here_it_is(conn, claim.task_id, needs, now=now)


def newest_open(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM help_requests WHERE job_id = ? AND state = 'open' ORDER BY id DESC", (task_id,)
    ).fetchone()


def cancel_open(conn: sqlite3.Connection, task_id: int, *, now: float) -> bool:
    """A stop during help closes the help row. True when one was open."""
    row = newest_open(conn, task_id)
    if row is None:
        return False
    conn.execute("UPDATE help_requests SET state = 'cancelled', closed_at = ? WHERE id = ?", (now, row["id"]))
    return True


def open_for_runner_defect(rt: Runtime, task_id: int, detail: str) -> bool:
    """The runner failed on this task and set it aside: a person is asked, in a fresh transaction.

    Only from running or queued (a task waiting on a person is already in a
    person's hands). A reservation the killed step left is presumed spend, as
    after a kill. True when help was opened.
    """
    with rt.store.tx() as conn:
        row = store.task(conn, task_id)
        if row["state"] not in ("running", "queued"):
            return False
        store.presume_reserved(conn, task_id)
        step = row["cursor_step"] or None
        open_help(rt, conn, task_id, step=step, stop_code="runner_defect", tried=detail, now=rt.now())
    return True


# -- tick phase 2 ---------------------------------------------------------------------------------


def expire_due(rt: Runtime) -> None:
    """Tick phase 2: a help row past ``time_limit_s`` turns step-in (``step_in_started``); a step-in, or a
    row with no step past both limits, records ``help_expired`` and ends ``could_not / step_in_unanswered``.
    """
    now = rt.now()
    rows = rt.store.conn.execute(
        "SELECT id, job_id FROM help_requests WHERE state = 'open' AND (deadline <= ? OR step_in_deadline <= ?) "
        "ORDER BY id",
        (now, now),
    ).fetchall()
    for help_id, task_id in rows:
        if int(task_id) in rt.set_aside:
            continue
        with rt.store.tx() as conn:
            row = conn.execute("SELECT * FROM help_requests WHERE id = ?", (help_id,)).fetchone()
            if row is None or row["state"] != "open":
                continue
            if row["mode"] == "clear" and row["step"] is not None:
                _switch_to_step_in(rt, conn, row, now=now)
            else:
                _expire(rt, conn, row, now=now)


def _switch_to_step_in(rt: Runtime, conn: sqlite3.Connection, row: sqlite3.Row, *, now: float) -> None:
    task = store.task(conn, int(row["job_id"]))
    deadline = now + _limits(rt, task)["step_in_limit_s"]
    conn.execute(
        "UPDATE help_requests SET mode = 'step_in', deadline = ?, step_in_deadline = ? WHERE id = ?",
        (deadline, deadline, row["id"]),
    )
    conn.execute("UPDATE jobs SET step_in = 1 WHERE id = ?", (task["id"],))
    events.append(conn, int(task["id"]), "step_in_started", now, {"help": int(row["id"])})
    data = {"help": int(row["id"]), "step": row["step"], "stop_code": row["stop_code"]}
    _stage_request(conn, task, int(row["id"]), "step_in", data, now=now)


def _expire(rt: Runtime, conn: sqlite3.Connection, row: sqlite3.Row, *, now: float) -> None:
    task_id = int(row["job_id"])
    conn.execute("UPDATE help_requests SET state = 'expired', closed_at = ? WHERE id = ?", (now, row["id"]))
    events.append(conn, task_id, "help_expired", now, {"help": int(row["id"])})
    waits.end_could_not(rt, conn, task_id, "step_in_unanswered", now=now)
    reruns.after_help(rt, conn, task_id, now=now)
