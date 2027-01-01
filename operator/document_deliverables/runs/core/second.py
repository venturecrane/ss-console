"""The second agent: before a step that asked for help goes to a person, a second agent looks at what failed.

A kind marks the stops it may attend (``second = true`` under ``[stops.<code>]``; a runner stop code can
never be one). When the step returns such a stop, the runner, while the attempt is still live, may make
one more paid work run: the consult. It is shown what the step's failed runs were asked (their briefs and
reads), what they left, the stop, the tried line and the step's checkpoint, and it answers in one file,
second.json::

    {"decision": "rerun" | "cannot", "note": "<to the drafter, at most NOTE_MAX characters>",
     "cause": "<one of CAUSES>", "seen": "<what it saw, at most SEEN_MAX characters>"}

Code decides everything else:

- whether to consult at all (``why_not``): the stop is marked; the tried line is one a run again can change
  (never ``output_not_stored``: the same file is refused the same way); no stop or drain is in hand; the
  step has rounds left (``second_rounds`` per step and generation); a run has been made since the last
  consult (a step that ends the same way with nothing run again goes to a person); and the task's room
  covers the consult's ceiling plus the settled cost of the runs a rerun sets aside, the same again for each
  paid step after this one (a draft rerun is checked again);
- whether the answer is usable (``check_answer``): a rerun needs a note of its own (non-empty, within
  NOTE_MAX, never the same words as an earlier note for this step); anything else is ``cannot``;
- the cause on the fix list: from the tried line where code knows it (CAUSE_BY_TRIED); the agent's own
  label only for a run that failed with ``bad_exit`` or ``no_output``.

A rerun is one transaction: the attempt ends, a help row is written already cleared (``cleared_by``
'second', the note as its clearance), the step's failed runs are set aside as a person's clearance would set
them aside, and the task goes back to the queue (``second_cleared``). Nobody is mailed; the same sitting goes
on. The note reaches the step through ``Ctx.second_note()`` only while the step's newest clearance is the
second agent's, so a person's words never reach a brief. Anything else (``cannot``, an unusable answer, no
round or room left) opens help exactly as before, with the consult's answer on the help row.

The consult cannot file, reply, raise a cap or skip a check: it is a work run whose out folder is read for
second.json alone and then removed, and its only effect is the note a later run of the same step reads.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import crashpoint, drain, spend, steps, store, work
from document_deliverables.runs.core.runtime import CtxRefused, Next, Runtime, StepRun
from document_deliverables.runs.ports.errors import CostLimitReached
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.runs.ports.worker import WorkTask

NOTE_MAX = 1200
SEEN_MAX = 300
ANSWER_MAX_BYTES = 16 * 1024
ANSWER = "second.json"
CAUSES = (
    "brief_unclear",
    "input_missing",
    "input_unreadable",
    "output_shape",
    "tool_refused",
    "ran_out_of_time",
    "format_fault",
    "unknown",
)
# The cause where code knows it from the tried line; the agent's label is used only for MODEL_LABELLED.
CAUSE_BY_TRIED = {
    "timeout": "ran_out_of_time",
    "no result.json": "output_shape",
    "listed_not_made": "output_shape",
    "no_request_list": "output_shape",
}
MODEL_LABELLED = ("bad_exit", "no_output")
# Tried lines a run again cannot change: a file the runner refused to keep is made, and refused, the same.
NEVER = ("output_not_stored",)

BRIEF = """You are reviewing a step of a job that another agent could not finish. You do not do the work.

In your inputs folder:
- obstacle.json: the step, why it stopped (its stop code, the stop's meaning, and what was tried), the round
  this is, the questions the step may ask, and what the step kept so far;
- briefs/: the task each failed run of the step was given, one file per run;
- read/: what the newest failed run was given to read;
- out/: what each failed run left, one folder per run.

Decide whether the same step, run again with one short note added to its task, would finish. Write exactly
one file in your out folder, second.json:

{"decision": "rerun" or "cannot", "note": "...", "cause": "...", "seen": "..."}

- decision: "rerun" only when a run again with your note would finish; otherwise "cannot".
- note: for "rerun", what the agent doing the step must do differently, at most 1200 characters, plain
  words, about how to do the task, never new facts and never a statement about the matter.
- cause: one of brief_unclear, input_missing, input_unreadable, output_shape, tool_refused, ran_out_of_time,
  format_fault, unknown.
- seen: at most 300 characters, what you saw that decided it.

Write nothing else. Do not answer the task's questions yourself and do not make the task's files.
"""


@dataclass(frozen=True)
class Attended:
    """What the second agent did with a step that asked for help.

    ``next``: the step went back to run (a rerun) or waits (the consult met a usage limit): the runner goes
    on from there and opens no help. Otherwise help opens as before, with ``record`` on its row when the
    stop was one the second agent attends.
    """

    next: Next | None = None
    record: dict[str, Any] | None = None


def _second_rows(conn: sqlite3.Connection, run: StepRun) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM help_requests WHERE job_id = ? AND generation = ? AND step = ? AND cleared_by = 'second' "
        "ORDER BY id",
        (run.task_id, run.claim.generation, run.step.id),
    ).fetchall()


def _ran_since(conn: sqlite3.Connection, run: StepRun, row: sqlite3.Row) -> bool:
    """Whether the step settled a run of its own after the consult that cleared ``row``."""
    after = int(json.loads(row["second_json"] or "{}").get("call") or 0)
    for each in conn.execute(
        "SELECT reply_json FROM calls WHERE job_id = ? AND step = ? AND id > ? AND settled IS NOT NULL",
        (run.task_id, run.step.id, after),
    ):
        if not ModelReply.from_wire(json.loads(each[0])).usage.get(work.SECOND_RUN):
            return True
    return False


def need(rt: Runtime, conn: sqlite3.Connection, run: StepRun) -> int:
    """The room a consult needs: its ceiling, the settled cost of the runs a rerun sets aside, and that cost
    again for every paid step after this one (a redraft is checked again)."""
    decl = run.claim.decl
    aside = work.runs_to_set_aside(conn, run.task_id, run.step.id)
    cost = sum(int(conn.execute("SELECT settled FROM calls WHERE id = ?", (i,)).fetchone()[0] or 0) for i in aside)
    later = decl.order[decl.order.index(run.step.id) + 1 :]
    paid_after = sum(1 for sid in later if decl.step(sid).paid)
    return _cost(rt, run).price() + cost * (1 + paid_after)


def why_not(rt: Runtime, run: StepRun, stop_code: str, tried: str) -> str | None:
    """Why the second agent is not consulted for this stop, or None when it is."""
    decl, conn = run.claim.decl, rt.store.conn
    if stop_code not in decl.second_stops:
        return "not_marked"
    if tried in NEVER:
        return "not_fixable"
    if run.stop_served or drain.is_draining(rt.store):
        return "stopping"
    rows = _second_rows(conn, run)
    if len(rows) >= decl.second_rounds:
        return "rounds_used"
    if rows and not _ran_since(conn, run, rows[-1]):
        return "nothing_ran"
    if spend.room(rt, run) < need(rt, conn, run):
        return "no_room"
    return None


def check_answer(answer: Any, earlier: list[str], tried: str) -> dict[str, Any]:
    """The consult's answer as code takes it: ``decision`` rerun only with a usable note of its own."""
    got = answer if isinstance(answer, dict) else {}
    decision, note = got.get("decision"), got.get("note")
    label = got.get("cause") if got.get("cause") in CAUSES else "unknown"
    cause = CAUSE_BY_TRIED.get(tried) or (label if tried in MODEL_LABELLED else "unknown")
    usable = (
        decision == "rerun"
        and isinstance(note, str)
        and bool(note.strip())
        and len(note) <= NOTE_MAX
        and _hash(note) not in earlier
    )
    return {
        "consulted": True,
        "decision": "rerun" if usable else "cannot",
        "answered": decision if decision in ("rerun", "cannot") else "unusable",
        "note": note if usable else None,
        "cause": cause,
        "seen": str(got.get("seen") or "")[:SEEN_MAX],
    }


def _hash(note: str) -> str:
    return hashlib.sha256(" ".join(note.split()).encode()).hexdigest()


def attend(rt: Runtime, run: StepRun, stop_code: str, tried: str) -> Attended:
    """Consult the second agent when code allows it; act on its answer. Never raises a cost limit."""
    why = why_not(rt, run, stop_code, tried)
    if why == "not_marked":
        return Attended()
    if why is not None:
        return Attended(record={"consulted": False, "why": why})
    rounds = _second_rows(rt.store.conn, run)
    consulted = _consult(rt, run, stop_code, tried, len(rounds) + 1)
    if consulted is None:
        return Attended(record={"consulted": False, "why": "no_room"})
    if isinstance(consulted, str):
        run.deferred = consulted  # the consult met a usage limit or no time: the step waits, nobody is mailed
        return Attended(next=work.on_deferred(rt, run))
    call_id, answer = consulted
    earlier = [_hash(str(json.loads(r["clearance_json"] or "null") or "")) for r in rounds]
    record = {**check_answer(answer, earlier, tried), "call": call_id, "round": len(rounds) + 1}
    if record["decision"] != "rerun":
        return Attended(record=record)
    return Attended(next=_rerun(rt, run, stop_code, tried, record))


def _consult(rt: Runtime, run: StepRun, stop_code: str, tried: str, rnd: int) -> tuple[int, Any] | str | None:
    """The consult, paid through the one choke point: (its call id, its answer), the deferral code of a
    run that never got to work, or None when its ceiling did not fit (no cost question is asked for it)."""
    decl = run.claim.decl
    aside = work.runs_to_set_aside(rt.store.conn, run.task_id, run.step.id)
    request = {"second": rnd, "stop": stop_code, "tried": tried, "runs": aside, "timeout_s": decl.second_timeout_s}
    call_key = f"{work.SECOND_KEY}{rnd}"
    cost = _cost(rt, run)
    try:
        wire = spend.paid_call(
            rt,
            run,
            call_key,
            request,
            price=cost.price,
            call=lambda idem_key, reserved: _run(rt, run, idem_key, request, reserved, cost),
            keeps=work.keeps,
        )
    except CostLimitReached:
        run.limit_hit = None  # the consult's own limit: help opens as before, the firm is never asked
        return None
    if not work.keeps(ModelReply.from_wire(wire)):
        return str(wire["content"].get("error_code"))
    row = rt.store.conn.execute(
        "SELECT id FROM calls WHERE job_id = ? AND step = ? AND call_key = ? AND settled IS NOT NULL "
        "ORDER BY id DESC LIMIT 1",
        (run.task_id, run.step.id, call_key),
    ).fetchone()
    return int(row[0]), wire["content"].get("answer")


def _rerun(rt: Runtime, run: StepRun, stop_code: str, tried: str, record: dict[str, Any]) -> Next:
    """One transaction: the step's failed runs set aside, a help row already cleared by the second agent,
    and the task back to the queue at the same step, its attempts counted from none."""
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'second' WHERE id = ?", (now, run.attempt_id))
        kept = {**record, "aside": work.set_aside_last_run(conn, run.task_id, run.step.id)}
        cur = conn.execute(
            "INSERT INTO help_requests (job_id, generation, step, stop_code, tried, mode, state, deadline, "
            "clearance_json, opened_at, closed_at, cleared_by, second_json) "
            "VALUES (?, ?, ?, ?, ?, 'clear', 'cleared', ?, ?, ?, ?, 'second', ?)",
            (
                run.task_id,
                run.claim.generation,
                run.step.id,
                stop_code,
                tried,
                now,
                json.dumps(record["note"]),
                now,
                now,
                json.dumps(kept, sort_keys=True),
            ),
        )
        conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ? AND lease_epoch = ?", (run.task_id, run.claim.epoch))
        data = {"step": run.step.id, "help": int(cur.lastrowid or 0), "cause": record["cause"]}
        store.transition(
            conn, run.task_id, "queued", "second_cleared", now=now, epoch=run.claim.epoch, bump_epoch=True, data=data
        )
    crashpoint.hit("second_decided", run.task_id)
    return "release"


def _cost(rt: Runtime, run: StepRun) -> work.RunCost:
    """How the consult is paid: a work run with the kind's consult ceiling, by the same rule as the step's own
    runs (nothing reserved or spent on no metered key; a lost cost report presumed at the ceiling)."""
    return work.RunCost(rt, run, run.claim.decl.second_cost_micros)


def _run(
    rt: Runtime, run: StepRun, idem_key: str, request: dict[str, Any], reserved: int, cost: work.RunCost
) -> ModelReply:
    """The consult's run: its inputs laid out, the worker asked, second.json read; the folder then removed
    with everything else it left."""
    folder = work._folder(rt, run, idem_key)
    try:
        _lay_out(rt, run, request, folder / "inputs")
        task: WorkTask = {
            "brief": BRIEF,
            "inputs_dir": str(folder / "inputs"),
            "out_dir": str(folder / "out"),
            "limits": cost.limits(reserved, int(request["timeout_s"])),
        }
        reply = rt.ports.worker.run(idem_key, task)
        answer = _answer(folder / "out" / ANSWER)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    settled, marks = cost.settled(reply, task["limits"])
    content = {"ok": reply.ok, "error_code": reply.error_code, "answer": answer, **marks}
    usage = {"usage_micros": settled, work.SECOND_RUN: True, **marks}
    return ModelReply(content=content, cost_micros=settled, usage=usage)


def _answer(path: Path) -> Any:
    """second.json, parsed; None when it is missing, too large or not JSON."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > ANSWER_MAX_BYTES:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _lay_out(rt: Runtime, run: StepRun, request: dict[str, Any], inputs: Path) -> None:
    """What the consult reads: obstacle.json, each failed run's brief and what it left, and what the newest
    of them read."""
    decl, conn = run.claim.decl, rt.store.conn
    runs = []
    reads: list[Any] = []
    for call_id in request["runs"]:
        row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
        asked = json.loads(row["request_json"] or "{}")
        content = (json.loads(row["reply_json"] or "{}") or {}).get("content") or {}
        tag = f"{row['call_key']}-{call_id}"
        (inputs / "briefs").mkdir(parents=True, exist_ok=True)
        (inputs / "briefs" / f"{tag}.txt").write_text(str(asked.get("brief") or ""), encoding="utf-8")
        for f in content.get("files") or []:
            try:
                work._lay_out(rt, run, [{**f, "name": f"out/{tag}/{f['name']}"}], inputs)
            except CtxRefused:
                continue  # a file kept as pending (the volume was full) is not there to show
        reads = list(asked.get("reads") or [])
        runs.append({"run": tag, "ok": content.get("ok"), "error_code": content.get("error_code")})
    work._lay_out(rt, run, reads, inputs / "read")
    step = decl.step(run.step.id)
    obstacle = {
        "step": run.step.id,
        "stop": request["stop"],
        "stop_means": decl.stops.get(request["stop"], ""),
        "tried": request["tried"],
        "round": request["second"],
        "questions": {code: decl.questions.get(code, "") for code in step.asks},
        "kept_so_far": steps.ctx_saved(rt, run),
        "runs": runs,
    }
    (inputs / "obstacle.json").write_text(json.dumps(obstacle, indent=1, sort_keys=True), encoding="utf-8")


def ctx_second_note(rt: Runtime, run: StepRun) -> dict[str, Any] | None:
    """Ctx.second_note: the second agent's note for this step, with the files the runs it set aside left
    (``held``), while the step's newest clearance is the second agent's; a person's clearance is never one."""
    row = rt.store.conn.execute(
        "SELECT clearance_json, cleared_by, second_json FROM help_requests WHERE job_id = ? AND generation = ? "
        "AND step = ? AND state = 'cleared' ORDER BY id DESC LIMIT 1",
        (run.task_id, run.claim.generation, run.step.id),
    ).fetchone()
    if row is None or row["cleared_by"] != "second":
        return None
    note = str(json.loads(row["clearance_json"]))
    held: list[dict[str, Any]] = []
    for call_id in json.loads(row["second_json"] or "{}").get("aside") or []:
        found = rt.store.conn.execute("SELECT reply_json FROM calls WHERE id = ?", (call_id,)).fetchone()
        content = (json.loads(found[0] or "{}") or {}).get("content") if found else None
        held += list((content or {}).get("files") or [])
    run.consumed["second_note"] = note
    return {"note": note, "held": held}
