"""Ctx.work on the runner's side: one whole agent run, paid through the same choke point as a model call.

The runner lays out the inputs (kept files, and folders a named source in the
Doorway gives as a path) in a fresh folder under the state directory, gives the
worker an empty out folder and the task's whole remaining room under its cap,
then keeps every file the run left in the out folder, and removes the folder. A
caller may give a ceiling for one run (one batch of a many-run step): the run
reserves that and no more, and the worker's own budget for it is the ceiling.
A source's files are laid out as hard links, a copy only across devices: a
matter can be gigabytes, and a copy per run filled a small disk twice
(2026-12-06). The worker never writes its inputs: it reads them, and a walled
agent reads its own copy. The reply, with those
files as kept references, is settled in the calls table like a model reply:
a run that settled is replayed from there after a kill, a retry, a pause or a
clearance, never run again. A run that stopped short (a usage limit, its time or budget, a kill) leaves what it
wrote for the next run of the same request to go on from (core/resume.py). A file the volume had no room for waits beside the
kept files and the step defers ``no_space``; the replay that resumes it keeps
the file before the kind sees the reply. The one exception is the run whose ending sent the
step to help: when help opens, that run is set aside (``set_aside_last_run``),
so after a clearance it runs anew while the step's other settled runs replay
(a check that could not read its inputs replayed its failure after every
clearance, 2026-12-06; a step of many runs re-paid every one of them after a
clearance, 2026-12-07).

A run that never got to work, because every account it could use was at its
usage limit or no time was left to start one, is settled for what it cost but
is not the key's answer: the call raises WorkDeferred, the task goes back to the
queue at the same step without counting an attempt (after a usage limit, not
before DEFER_USAGE_LIMIT_S), and the next call with the same key runs again.
Any other failed run is the key's answer as it always was.

A run on no metered key (a worker that says ``metered = False``: an agent on a
subscription rather than a key billed per use) reserves nothing and settles at 0
metered micros, here and nowhere else: the task's cost cap and the month
allowance neither count it nor stop it. What it reported it would have cost is
kept on its reply as ``NOTIONAL``, information only. Such a run is bounded by its wall clock, its turn cap and the
subscription's own usage limit (a usage limit defers the task, as above). A run
that found no subscription login to run on did no work either, and defers the
same way; the driver ends its sitting waiting on SMD.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Any

import json
import sqlite3

from document_deliverables.runs.core import crashpoint, effects, help, kept, resume, spend, store
from document_deliverables.runs.core.runtime import CtxRefused, Next, Runtime, StepRun
from document_deliverables.runs.ports.errors import CostLimitReached, WorkDeferred
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.runs.ports.worker import NOTIONAL, WorkerReply, WorkLimits, WorkTask, metered

# The worker reply's error codes for a run that did no work for a reason outside the task: run again.
NOT_AN_ANSWER = ("usage_limit", "no_time_left", "no_subscription", "worker_unavailable")
# After a usage limit every account the worker could use was tried already: the task waits this long.
DEFER_USAGE_LIMIT_S = 1_800
# A step whose runs keep meeting the usage limit goes to help (stop code ``usage_limit``, one request to
# the ops workspace) at the earlier of: its MAX_USAGE_LIMIT_DEFERRALS-th usage limit in a row, or the first
# usage limit at least USAGE_LIMIT_HELP_AFTER_S after the first of that row. A successful run of the step,
# or a clearance from help, starts the count again; a no-time-left deferral neither counts nor resets it.
MAX_USAGE_LIMIT_DEFERRALS = 4
USAGE_LIMIT_HELP_AFTER_S = 3 * 3_600
# An attempt that went to help on the usage limit (its outcome): the count stops there.
USAGE_LIMIT_HELP = "usage_limit_help"
# Marks a settled reply as a work run's, so help sets aside a work run and never a model turn.
WORK_RUN = "work_run"
# On a settled reply, the ceiling the run was asked under: one batch of a many-run step.
CEILING = "ceiling"
# Marks a settled reply as the second agent's consult (core/second.py): never the step's run, so help never
# sets it aside and it is never taken for the run whose ending sent the step to help. A plug-in may not ask a
# key in its space.
SECOND_RUN = "second_run"
SECOND_KEY = "second-"
#: A model's name or alias as the agent program takes one (its ``--model``).
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,63}$")


def _request(
    brief: str, reads: list[Any], timeout_s: int, max_cost_micros: int | None, model: str | None
) -> dict[str, Any]:
    """A work run's request as it is hashed and settled. The ceiling and the model are in it only when given,
    so a run asked without them hashes as it always did and still replays."""
    request: dict[str, Any] = {"brief": brief, "reads": reads, "timeout_s": int(timeout_s)}
    if max_cost_micros is not None:
        request["max_cost_micros"] = int(max_cost_micros)
    if model is not None:
        if not MODEL_NAME.match(str(model)):
            raise CtxRefused("a work run's model is a model's name or alias: letters, digits, dots and dashes")
        request["model"] = str(model)
    return request


def keeps(reply: ModelReply) -> bool:
    """Whether a settled work run's reply is its key's answer: every reply but one that never got to work."""
    content = reply.content if isinstance(reply.content, dict) else {}
    return content.get("ok") is not False or content.get("error_code") not in NOT_AN_ANSWER


def ctx_work(
    rt: Runtime,
    run: StepRun,
    call_key: str,
    brief: str,
    reads: list[Any],
    timeout_s: int,
    max_cost_micros: int | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    if max_cost_micros is not None and (isinstance(max_cost_micros, bool) or int(max_cost_micros) <= 0):
        raise CtxRefused("a work run's ceiling is a positive number of micros")
    if call_key.startswith(SECOND_KEY):
        raise CtxRefused(f"a work run's key may not start {SECOND_KEY!r}: those are the runner's own")
    # A run that names no model runs on its step's (kind.toml ``model``), as a direct call does (spend.with_model):
    # until 2026-12-13 such a run went to the agent program's own default, whatever the step declared.
    request = _request(brief, reads, timeout_s, max_cost_micros, model if model is not None else run.step.model)

    cost = RunCost(rt, run, None if max_cost_micros is None else int(max_cost_micros))
    ran: list[bool] = []

    def call(idem_key: str, reserved: int) -> ModelReply:
        ran.append(True)
        reply = _run(rt, run, idem_key, request, reserved, cost)
        if max_cost_micros is not None:
            reply.usage[CEILING] = int(max_cost_micros)  # a batch: help sets aside this run alone
        return reply

    if _limited_since(rt.store.conn, run, call_key, rt.now()) is not None and not _cleared_from_limit(rt, run):
        # This key's newest run met the usage limit too recently: running it again now only spends the
        # wait, so the task waits again. Kept in the calls table, so it holds across a kill or a restart.
        # A person clearing the step from help over the limit is the one exception: they ask for a run.
        raise WorkDeferred("usage_limit")
    wire = spend.paid_call(rt, run, call_key, request, price=cost.price, call=call, keeps=keeps)
    if not keeps(ModelReply.from_wire(wire)):
        raise WorkDeferred(str(wire["content"].get("error_code")))
    if ran and wire["content"].get("ok") is True:
        _progressed(rt, run)
    return _files_kept(rt, run, wire, again=not ran)


def _files_kept(rt: Runtime, run: StepRun, wire: dict[str, Any], *, again: bool) -> dict[str, Any]:
    """The settled reply once every file it names is kept, so a kind never acts on a missing file.

    A file the volume had no room for waits as pending (``kept.keep_path``): the step defers ``no_space``
    and the sitting ends. On the replay that resumes it the file is kept first, or the step defers again
    while there is still no room. A pending file gone meanwhile is named in ``files_refused``, as any work
    file that could not be kept is.
    """
    content = wire["content"]
    waiting = kept.unkept(rt.state_dir, run.task_id, list(content.get("files") or []))
    if not waiting:
        return wire
    if not again:
        raise WorkDeferred(kept.NO_SPACE)  # the run that just came back: its files wait for room
    lost = kept.keep_pending(rt, run, waiting)
    if not lost:
        return wire
    gone = {(f["name"], f["sha256"]) for f in lost}
    refused = [
        {"name": f["name"], "size": f["size"], "why": "work file was lost before it could be kept"} for f in lost
    ]
    files = [f for f in content["files"] if (f["name"], f["sha256"]) not in gone]
    return {**wire, "content": {**content, "files": files, "files_refused": [*content["files_refused"], *refused]}}


def _progressed(rt: Runtime, run: StepRun) -> None:
    """This attempt settled a successful run of its own: a run of usage limits is counted from after it."""
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        conn.execute("UPDATE attempts SET progressed = 1 WHERE id = ?", (run.attempt_id,))


def _cleared_from_limit(rt: Runtime, run: StepRun) -> bool:
    """Whether the step's previous attempt went to help on the usage limit (so this one follows a clearance)."""
    prev = rt.store.conn.execute(
        "SELECT outcome FROM attempts WHERE job_id = ? AND step = ? AND id < ? ORDER BY id DESC LIMIT 1",
        (run.task_id, run.step.id, run.attempt_id),
    ).fetchone()
    return prev is not None and prev[0] == USAGE_LIMIT_HELP


def _limit_streak(conn: sqlite3.Connection, run: StepRun, now: float) -> tuple[int, float]:
    """The run of usage limits this deferral ends, as (how many, this one included; when the first was).

    Walked back through the step's attempts in this generation: a usage-limit deferral counts, a
    no-time-left one is passed over, and an attempt that progressed or went to help on the limit ends
    the walk. The current attempt is counted first; its own progress (a batch done before the limit)
    starts the run at this deferral.
    """
    codes = {
        int(data["attempt"]): str(data.get("code"))
        for data in (
            json.loads(r[0] or "{}")
            for r in conn.execute(
                "SELECT data_json FROM events WHERE job_id = ? AND type = 'step_deferred'", (run.task_id,)
            )
        )
        if "attempt" in data
    }
    times = {
        int(r[0]): float(r[1])
        for r in conn.execute(
            "SELECT id, ended_at FROM attempts WHERE job_id = ? AND ended_at IS NOT NULL", (run.task_id,)
        )
    }
    current = conn.execute("SELECT progressed FROM attempts WHERE id = ?", (run.attempt_id,)).fetchone()
    count, first = 1, now
    if current is not None and int(current[0]):
        return count, first
    for row in conn.execute(
        "SELECT id, outcome, progressed FROM attempts WHERE job_id = ? AND step = ? AND generation = ? AND id < ? "
        "ORDER BY id DESC",
        (run.task_id, run.step.id, run.claim.generation, run.attempt_id),
    ):
        attempt, outcome, progressed = int(row[0]), row[1], int(row[2])
        if outcome == USAGE_LIMIT_HELP:
            break
        if outcome == "deferred" and codes.get(attempt) == "usage_limit":
            count += 1
            first = times.get(attempt, first)
        if progressed:
            break
    return count, first


def on_deferred(rt: Runtime, run: StepRun) -> Next:
    """After a step whose work run did no work (``run.deferred``, its error code): back to the queue.

    Not an attempt: the attempt row is closed as ``deferred`` and the task's count given back, as a
    pause is. After a usage limit the task is not claimed again before DEFER_USAGE_LIMIT_S; after no
    time left this runner process does not claim it again. Whatever the step staged is dropped with the
    attempt. A step whose usage limits keep coming (MAX_USAGE_LIMIT_DEFERRALS, USAGE_LIMIT_HELP_AFTER_S)
    goes to help with stop code ``usage_limit`` instead of back to the queue.
    """
    code = str(run.deferred)
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        count, first = _limit_streak(conn, run, now) if code == "usage_limit" else (0, now)
        to_help = code == "usage_limit" and (
            count >= MAX_USAGE_LIMIT_DEFERRALS or now - first >= USAGE_LIMIT_HELP_AFTER_S
        )
        if to_help:
            _limit_to_help(rt, conn, run, count, now)
        else:
            _requeue(rt, conn, run, code, count, now)
    if to_help:
        crashpoint.hit("request_staged", run.task_id)
        effects.send_outbox(rt, run.task_id)  # the request to the ops workspace goes now, as NeedHelp's does
    return "release"


def _requeue(rt: Runtime, conn: sqlite3.Connection, run: StepRun, code: str, count: int, now: float) -> None:
    """Inside on_deferred's transaction: back to the queue at the same step, not as an attempt."""
    conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'deferred' WHERE id = ?", (now, run.attempt_id))
    run_after = None
    if code in ("no_time_left", "no_space", "no_subscription", "worker_unavailable"):
        # This sitting has no time for a run, no room on the volume for what the step keeps, or no
        # subscription login to run one on: the runner does not claim the task again in this process, so a
        # driver ends the sitting rather than spin (see ``deferral``). The next sitting claims it at once
        # (after SMD frees the volume, for no_space).
        rt.out_of_time.add(run.task_id)
    if code == "usage_limit":
        met = _limited_since(conn, run, None, now)
        run_after = (now if met is None else met) + DEFER_USAGE_LIMIT_S
    conn.execute(
        "UPDATE jobs SET attempt = MAX(attempt - 1, 0), run_after = ? WHERE id = ? AND lease_epoch = ?",
        (run_after, run.task_id, run.claim.epoch),
    )
    store.transition(
        conn,
        run.task_id,
        "queued",
        "step_deferred",
        now=now,
        epoch=run.claim.epoch,
        bump_epoch=True,
        data={"step": run.step.id, "code": code, "attempt": run.attempt_id, "in_a_row": count},
    )


def _limit_to_help(rt: Runtime, conn: sqlite3.Connection, run: StepRun, count: int, now: float) -> None:
    """Inside on_deferred's transaction: the step's runs keep meeting the usage limit. Help, not the queue."""
    conn.execute("UPDATE attempts SET ended_at = ?, outcome = ? WHERE id = ?", (now, USAGE_LIMIT_HELP, run.attempt_id))
    conn.execute(
        "UPDATE jobs SET attempt = MAX(attempt - 1, 0), run_after = NULL WHERE id = ? AND lease_epoch = ?",
        (run.task_id, run.claim.epoch),
    )
    help.open_help(
        rt,
        conn,
        run.task_id,
        step=run.step.id,
        stop_code="usage_limit",
        tried=f"{count} usage limits in a row",
        now=now,
        epoch=run.claim.epoch,
    )


def deferral(conn: sqlite3.Connection, task_id: int) -> dict[str, Any] | None:
    """Why a queued task is waiting on a deferred work run, for a driver to end its sitting on.

    ``{"code": "no_time_left" | "usage_limit" | "no_space" | "no_subscription", "step": ...,
    "run_after": <time or None>}`` when the task is queued and its newest event is ``step_deferred``; else
    None. After ``no_time_left`` or ``no_subscription`` this runner process never claims the task again
    (``Runtime.out_of_time``); after ``usage_limit`` no runner claims it before
    ``run_after``. Either way a driver gains nothing by waiting in this sitting.
    """
    task = store.task(conn, task_id)
    if str(task["state"]) != "queued":
        return None
    last = conn.execute(
        "SELECT type, data_json FROM events WHERE job_id = ? ORDER BY id DESC LIMIT 1", (task_id,)
    ).fetchone()
    if last is None or last[0] != "step_deferred":
        return None
    data = json.loads(last[1] or "{}")
    return {"code": data.get("code"), "step": data.get("step"), "run_after": task["run_after"]}


def _limited_since(conn: sqlite3.Connection, run: StepRun, call_key: str | None, now: float) -> float | None:
    """When the newest settled run of this step (of ``call_key``, or of any key) met the usage limit, if it
    did and DEFER_USAGE_LIMIT_S has not passed since; else None. Read from the calls table, never memory."""
    sql = "SELECT reply_json, settled_at FROM calls WHERE job_id = ? AND step = ? AND step_input_hash = ? "
    args: list[Any] = [run.task_id, run.step.id, run.input_hash]
    if call_key is not None:
        sql += "AND call_key = ? "
        args.append(call_key)
    row = conn.execute(sql + "AND settled IS NOT NULL ORDER BY id DESC LIMIT 1", args).fetchone()
    if row is None or row["settled_at"] is None:
        return None
    content = (json.loads(row["reply_json"]) or {}).get("content")
    if not isinstance(content, dict) or content.get("ok") is not False or content.get("error_code") != "usage_limit":
        return None
    met = float(row["settled_at"])
    return met if now < met + DEFER_USAGE_LIMIT_S else None


def set_aside_last_run(conn: sqlite3.Connection, task_id: int, step: str) -> list[int]:
    """Inside the caller's transaction (help opening at ``step``): set aside the runs whose ending sent the
    step to help, so after a clearance they run anew while the step's other settled runs replay.

    Which runs depends on the step's shape, read from its newest settled run that got to work:

    - one batch of many (asked with a ceiling): that run alone. Every other batch replays free.
    - single runs (asked with no ceiling, a document drafted, checked, redrafted and checked again):
      every work run made after the step's save point (``ctx.save``, its ``call_mark``), or every work
      run of the step when it saved nothing. A redraft and its recheck go together: replaying the
      redraft would only check the same draft again and be held again, every clearance.

    A newest call that is a model turn sets nothing aside, as a clearance never re-asked one; a row
    already set aside is left alone. Returns the calls set aside.
    """
    ids = runs_to_set_aside(conn, task_id, step)
    for call_id in ids:
        _aside(conn, call_id)
    return ids


def set_aside_named(conn: sqlite3.Connection, task_id: int, step: str, stopped_on: str) -> list[int]:
    """Inside the caller's transaction (help opening at ``step``): set aside every settled answer, a work run's or a
    model call's, under the call key the step says it stopped on: the key itself, and keys that carry it on past a
    ``:`` or ``.`` (its second asking, its parts). No other answer of the step is asked anew. Returns the calls."""
    rows = conn.execute(
        "SELECT id, call_key, request_hash FROM calls WHERE job_id = ? AND step = ? AND settled IS NOT NULL",
        (task_id, step),
    ).fetchall()
    under = (f"{stopped_on}:", f"{stopped_on}.")
    ids = [int(r["id"]) for r in rows if (r["call_key"] == stopped_on or str(r["call_key"]).startswith(under))
           and not str(r["request_hash"]).endswith(spend.ASIDE)]  # fmt: skip
    for call_id in ids:
        _aside(conn, call_id)
    return ids


def runs_to_set_aside(conn: sqlite3.Connection, task_id: int, step: str) -> list[int]:
    """The calls ``set_aside_last_run`` would set aside now, changing nothing (the second agent prices them)."""
    newest = _newest_answer(conn, task_id, step)
    if newest is None:
        return []
    row, reply = newest
    if reply.usage.get(CEILING) is not None:
        return [int(row["id"])]
    mark = conn.execute(
        "SELECT call_mark FROM checkpoints WHERE job_id = ? AND step = ? AND input_hash = ?",
        (task_id, step, row["step_input_hash"]),
    ).fetchone()
    after = int(mark[0]) if mark is not None and mark[0] is not None else 0
    rows = conn.execute(
        "SELECT id, request_hash, reply_json FROM calls WHERE job_id = ? AND step = ? AND step_input_hash = ? "
        "AND settled IS NOT NULL AND id > ? ORDER BY id",
        (task_id, step, row["step_input_hash"], after),
    ).fetchall()
    out = []
    for each in rows:
        if str(each["request_hash"]).endswith(spend.ASIDE):
            continue
        answer = ModelReply.from_wire(json.loads(each["reply_json"]))
        if answer.usage.get(WORK_RUN) and keeps(answer):
            out.append(int(each["id"]))
    return out


def _newest_answer(conn: sqlite3.Connection, task_id: int, step: str) -> tuple[sqlite3.Row, ModelReply] | None:
    """The step's newest settled call that is an answer, when it is a work run not already set aside."""
    rows = conn.execute(
        "SELECT id, request_hash, step_input_hash, reply_json FROM calls WHERE job_id = ? AND step = ? "
        "AND settled IS NOT NULL ORDER BY id DESC",
        (task_id, step),
    )
    for row in rows:
        if str(row["request_hash"]).endswith(spend.ASIDE):
            return None
        reply = ModelReply.from_wire(json.loads(row["reply_json"]))
        if reply.usage.get(SECOND_RUN):
            continue  # the second agent's consult is never the step's run
        if not reply.usage.get(WORK_RUN):
            return None
        if keeps(reply):
            return row, reply
    return None


def _aside(conn: sqlite3.Connection, call_id: int) -> None:
    conn.execute("UPDATE calls SET request_hash = request_hash || ? WHERE id = ?", (spend.ASIDE, call_id))


def _folder(rt: Runtime, run: StepRun, idem_key: str, resumes: str = "") -> Path:
    tag = hashlib.sha256(idem_key.encode()).hexdigest()[:16]
    folder = rt.state_dir / "work" / str(run.task_id) / tag
    if folder.exists():
        resume.keep(rt, run, resumes or idem_key, folder / "out")  # cut short by a kill: what it wrote is kept
        shutil.rmtree(folder)
    (folder / "inputs").mkdir(parents=True)
    (folder / "out").mkdir()
    return folder


def _lay_out(rt: Runtime, run: StepRun, reads: list[Any], inputs: Path) -> None:
    for item in reads:
        if not isinstance(item, dict):
            raise CtxRefused("a work read is a kept-file reference or {source, query, as}")
        if "sha256" in item:
            target = _inside(inputs, str(item.get("name") or item["sha256"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(kept.read_kept(rt.state_dir, run.task_id, item))
            continue
        found = rt.ports.doorway.read(str(item["source"]), dict(item.get("query") or {}))
        source = Path(str(found["path"]))
        target = _inside(inputs, str(item.get("as") or item["source"]))
        if source.is_dir():
            shutil.copytree(source, target, copy_function=_link_or_copy)
        else:
            _link_or_copy(str(source), str(target))


def _link_or_copy(source: str, target: str) -> str:
    """The file at ``target`` as a hard link to ``source``, or a copy where a link cannot be made."""
    try:
        os.link(source, target, follow_symlinks=False)
    except OSError:
        shutil.copy2(source, target, follow_symlinks=False)  # another device, or links not allowed there
    return target


def _inside(folder: Path, name: str) -> Path:
    """A step-chosen name as a path under the inputs folder; one that could leave it is refused."""
    parts = Path(name).parts
    if not parts or Path(name).is_absolute() or ".." in parts:
        raise CtxRefused(f"a work input's name must stay inside its folder: {name!r}")
    return folder.joinpath(*parts)


class RunCost:
    """How one work run is paid, decided here and nowhere else: the price it reserves, the limits its task is
    given, and what it settles at. A step's run and the second agent's consult (core/second.py) both take it,
    so the two never disagree about a worker (a consult on a subscription booked its notional dollars as real
    spend, and a metered run that lost its cost report settled at nothing, 2026-12-13).

    ``ceiling``: the most this one run may spend (a batch's, or the consult's), or None for the task's room.

    - On no metered key (``metered = False``) the run reserves nothing and settles at 0; what it reported is
      kept as ``NOTIONAL``, information only. Its budget is still the ceiling or the task's room: it is bounded.
    - On a metered key it reserves its ceiling (or the task's whole room) and settles what it reported. A run
      that brought back no cost report (``usage_micros`` None: a timeout, a crash that printed nothing, a
      reply withheld for a credential) may have spent up to its budget: it settles at the budget as presumed
      spend (``spend.PRESUMED``), counted against the cap and the allowance exactly as a killed call's
      reservation is, so at the cap a person is asked (``presumed_spend_at_cap``), never the client.
    """

    def __init__(self, rt: Runtime, run: StepRun, ceiling: int | None) -> None:
        self.rt, self.run, self.ceiling = rt, run, ceiling
        self.metered = metered(rt.ports.worker)

    def price(self) -> int:
        """What the run reserves before it starts."""
        if not self.metered:
            return 0  # billed to no metered key: nothing reserved, so no cap or allowance stops the run
        if self.ceiling is not None:
            return self.ceiling  # the reservation checks it against the cap and the allowance
        left = spend.room(self.rt, self.run)
        if left <= 0:
            self.run.limit_hit = self.run.limit_hit or "cap"
            raise CostLimitReached("cap")
        return left

    def limits(self, reserved: int, timeout_s: int) -> WorkLimits:
        """The task's limits: the reservation, the wall clock, and the run's own spending bound for its
        program's budget flag (the ceiling, else what was reserved, else the task's room). Never 0 for a run
        that may work: an unmetered run is settled at 0, but it is still bounded."""
        if self.ceiling is not None:
            budget = self.ceiling
        else:
            budget = reserved if reserved > 0 else spend.room(self.rt, self.run)
        return {"max_cost_micros": reserved, "timeout_s": int(timeout_s), "budget_micros": budget}

    def settled(self, reply: WorkerReply, limits: WorkLimits) -> tuple[int, dict[str, Any]]:
        """(what the run settles at, the marks its settled reply carries beside that)."""
        reported = reply.usage_micros
        if not self.metered:
            return 0, {NOTIONAL: int(reported or 0)}
        if reported is None:
            return int(limits.get("budget_micros", limits["max_cost_micros"])), {spend.PRESUMED: True}
        return int(reported), {}


def _run(
    rt: Runtime,
    run: StepRun,
    idem_key: str,
    request: dict[str, Any],
    reserved: int,
    cost: RunCost | None = None,
) -> ModelReply:
    if cost is None:
        ceiling = request.get("max_cost_micros")
        cost = RunCost(rt, run, None if ceiling is None else int(ceiling))
    resumes = resume.key_of(idem_key, request)
    folder = _folder(rt, run, idem_key, resumes)
    try:
        resumed = resume.take(rt, run, resumes, folder / "out")  # goes on from a run that stopped short
        reply = _run_in(rt, run, idem_key, request, cost, reserved, folder, resumed)
        content = reply.content if isinstance(reply.content, dict) else {}
        resume.settle(rt, run, resumes, folder / "out", content.get("error_code"))
        return reply
    finally:
        # Its files are kept, its reply is settled: the folder is a duplicate of the inputs from here on.
        shutil.rmtree(folder, ignore_errors=True)


def _run_in(
    rt: Runtime,
    run: StepRun,
    idem_key: str,
    request: dict[str, Any],
    cost: RunCost,
    reserved: int,
    folder: Path,
    resumed: bool = False,
) -> ModelReply:
    _lay_out(rt, run, list(request["reads"]), folder / "inputs")
    task: WorkTask = {
        "brief": resume.briefed(str(request["brief"]), resumed),
        "inputs_dir": str(folder / "inputs"),
        "out_dir": str(folder / "out"),
        "limits": cost.limits(reserved, int(request["timeout_s"])),
    }
    if request.get("model"):
        task["model"] = str(request["model"])
    reply = rt.ports.worker.run(idem_key, task)
    # A run that came back is paid for and is settled whatever its files are: one that cannot be kept
    # is named in the reply for the kind to act on. Raising here lost three finished runs' replies and
    # left their reservations to read as a cost limit (2026-12-06).
    files, refused = [], []
    for path in sorted(p for p in (folder / "out").rglob("*") if p.is_file() and not p.is_symlink()):
        name = str(path.relative_to(folder / "out"))
        try:
            files.append(kept.keep_path(rt, run, name, path))
        except CtxRefused as exc:
            refused.append({"name": name, "size": path.stat().st_size, "why": str(exc)})
    settled, marks = cost.settled(reply, task["limits"])
    wire = {**reply.to_wire(), "usage_micros": settled, "files": files, "files_refused": refused, **marks}
    usage: dict[str, Any] = {"usage_micros": settled, WORK_RUN: True, **marks}
    return ModelReply(content=wire, cost_micros=settled, usage=usage)
