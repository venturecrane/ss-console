"""The signal inbox: answers, approvals, help cleared or handed back, stops and re-runs.

Builder B owns this file. ``receive`` only records (it runs outside the
runner, from the command line or the harness); ``apply_pending`` applies them
at the start of every tick, in arrival order (D2). An idem key seen before is a
duplicate (same payload) or a conflict (different payload): the first wins and
the later one is recorded, at apply time, so the record keeps arrival order.

Payloads (``type`` is one of SIGNAL_TYPES):
  answer        {"code": <question code or "cost_limit">, "value": str, "wait": <wait id from the question>}
                (no "wait": kept for when the task asks that code, D10; never a cost answer)
  approval      {"approved": bool, "wait": <wait id from the approval request>}
  help_clear    {"help": <help row id>, "clearance": str, "applied": bool (over an act only)}
  help_step_in  {"help": <help row id>, "result": <the blocked step's result>,
                 "effects": {<key>: {"target": str, "payload": {...}}} (each act the step declares),
                 or over an act only: "applied": bool}
  stop          {}
  rerun         {"inputs": {...}}

Which signal applies to which state is one table, ``RULES``: each type names
the task states in which it can resolve something and the handler that tries.
A handler returns the signal's new state; when nothing open matches, an
answer is kept for later (``signal_stored``, D10) while the task lives, and any
other signal is recorded and changes nothing (``signal_ignored``).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from document_deliverables.runs.core import events, hashing, help, reruns, store, waits
from document_deliverables.runs.core.runtime import Next, Runtime, RunnerDefect, StepRun
from document_deliverables.runs.core.store import Store, task
from document_deliverables.runs.ports.errors import StopRequested

SIGNAL_TYPES = ("answer", "approval", "help_clear", "help_step_in", "stop", "rerun")


def receive(st: Store, *, task_id: int, idem_key: str, payload: dict[str, Any], now: float) -> int:
    """Record one signal for the next tick. Never applies it."""
    kind = payload.get("type")
    if kind not in SIGNAL_TYPES:
        raise ValueError(f"signal type {kind!r}")
    with st.tx() as conn:
        task(conn, task_id)
        cur = conn.execute(
            "INSERT INTO signals (idem_key, job_id, type, payload_json, payload_hash, state, received_at) "
            "VALUES (?, ?, ?, ?, ?, 'new', ?)",
            (idem_key, task_id, kind, hashing.canonical(payload), hashing.sha256_of(payload), now),
        )
    return int(cur.lastrowid or 0)


def pending_count(rt: Runtime) -> int:
    """New signals the runner can still apply (a task it set aside waits for the next start)."""
    rows = rt.store.conn.execute("SELECT job_id FROM signals WHERE state = 'new'").fetchall()
    return sum(1 for (task_id,) in rows if int(task_id) not in rt.set_aside)


def apply_pending(rt: Runtime) -> None:
    """Tick phase 1: apply every new signal in arrival order (answers, approvals, help, stop, re-run).

    One transaction per signal, so a store fault leaves the later ones for the
    next tick and each decision is written with the signal's own new state.
    """
    rows = rt.store.conn.execute("SELECT id, job_id FROM signals WHERE state = 'new' ORDER BY id").fetchall()
    for signal_id, task_id in rows:
        if int(task_id) not in rt.set_aside:
            _apply_one(rt, int(signal_id))


def _apply_one(rt: Runtime, signal_id: int) -> None:
    now = rt.now()
    with rt.store.tx() as conn:
        sig = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id,)).fetchone()
        if sig is None or sig["state"] != "new":
            return
        task_id = int(sig["job_id"])
        try:
            state = _repeat_of(conn, sig, now=now) or _decide(rt, conn, sig, now=now)
        except sqlite3.Error as exc:
            raise RunnerDefect(f"task {task_id}: applying signal {signal_id}: {exc!r}", task_id) from exc
        conn.execute("UPDATE signals SET state = ?, applied_at = ? WHERE id = ?", (state, now, signal_id))


def _repeat_of(conn: sqlite3.Connection, sig: sqlite3.Row, *, now: float) -> str | None:
    """Risk 7: an idem key seen before. Same payload is a no-op; a different one is a conflict. The first wins."""
    first = conn.execute(
        "SELECT id, payload_hash FROM signals WHERE idem_key = ? AND id < ? ORDER BY id", (sig["idem_key"], sig["id"])
    ).fetchone()
    if first is None:
        return None
    state = "duplicate" if first["payload_hash"] == sig["payload_hash"] else "conflict"
    events.append(
        conn, int(sig["job_id"]), f"signal_{state}", now, {"signal": int(sig["id"]), "first": int(first["id"])}
    )
    return state


Handler = Callable[[Runtime, sqlite3.Connection, int, dict[str, Any], float], str | None]


def _decide(rt: Runtime, conn: sqlite3.Connection, sig: sqlite3.Row, *, now: float) -> str:
    task_id = int(sig["job_id"])
    payload = json.loads(sig["payload_json"])
    applies, handler = RULES[str(sig["type"])]
    state = str(task(conn, task_id)["state"])
    decided = handler(rt, conn, task_id, payload, now) if state in applies else None
    if decided is not None:
        if decided == "stored":
            events.append(conn, task_id, "signal_stored", now, {"signal": int(sig["id"]), "code": payload.get("code")})
        return decided
    events.append(conn, task_id, "signal_ignored", now, {"signal": int(sig["id"]), "type": sig["type"]})
    return "ignored"


def _wait_id(payload: dict[str, Any]) -> int | None:
    found = payload.get("wait")
    return found if isinstance(found, int) and not isinstance(found, bool) else None


def _answer(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], now: float) -> str | None:
    """An answer applies only to the question it names (``wait``). One naming none, for a question
    that is not open, is kept for when the task asks it (D10); for an open question it must name it.
    """
    code, value, wait_id = str(payload.get("code", "")), str(payload.get("value", "")), _wait_id(payload)
    if wait_id is None:
        if code == waits.COST_QUESTION or waits.has_open_question(conn, task_id, code):
            return None
        return "stored"
    if code != waits.COST_QUESTION:
        return "applied" if waits.resolve_answer(rt, conn, task_id, wait_id, code, value, now=now) else None
    said = value.strip().lower()
    if said not in ("yes", "no"):
        return None  # not a clear yes or no: the question stays open and its deadline decides
    return "applied" if waits.resolve_cost(rt, conn, task_id, wait_id, said == "yes", now=now) else None


def _approval(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], now: float) -> str | None:
    approved, wait_id = payload.get("approved"), _wait_id(payload)
    if not isinstance(approved, bool) or wait_id is None:
        return None
    return "applied" if waits.resolve_approval(rt, conn, task_id, wait_id, approved, now=now) else None


def _help_clear(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], now: float) -> str | None:
    return "applied" if help.clear(rt, conn, task_id, payload, now=now) else None


def _help_step_in(
    rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], now: float
) -> str | None:
    return "applied" if help.step_in_result(rt, conn, task_id, payload, now=now) else None


def _stop(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], now: float) -> str | None:
    """D7: a queued or waiting task stops now; a running one is told at its next should_pause()."""
    row = task(conn, task_id)
    if row["stop_requested"]:
        return None
    # A re-run held before the stop is dropped: only one asked for after the stop restarts the task.
    conn.execute("UPDATE jobs SET stop_requested = 1, pending_rerun_json = NULL WHERE id = ?", (task_id,))
    events.append(conn, task_id, "stop_requested", now, None)
    if row["state"] == "running":
        return "applied"
    waits.cancel_open_waits(conn, task_id, now=now)
    helped = help.cancel_open(conn, task_id, now=now)
    end_stopped(rt, conn, task_id, now=now)
    if helped:
        reruns.after_help(rt, conn, task_id, now=now)
    return "applied"


def _rerun(rt: Runtime, conn: sqlite3.Connection, task_id: int, payload: dict[str, Any], now: float) -> str | None:
    inputs = payload.get("inputs")
    if not isinstance(inputs, dict):
        return None
    return reruns.receive(rt, conn, task_id, inputs, now=now)


_ENDED = ("finished", "could_not", "stopped")
_LIVE = ("queued", "running", "waiting_client", "waiting_approval", "waiting_help")
_ANY = _LIVE + _ENDED

# The one rule table: signal type -> (task states it can act in, the handler that tries).
RULES: dict[str, tuple[tuple[str, ...], Handler]] = {
    "answer": (_LIVE, _answer),
    "approval": (("waiting_approval",), _approval),
    "help_clear": (("waiting_help",), _help_clear),
    "help_step_in": (("waiting_help",), _help_step_in),
    "stop": (_LIVE, _stop),
    "rerun": (_ANY, _rerun),
}


def end_stopped(rt: Runtime, conn: sqlite3.Connection, task_id: int, *, now: float, epoch: int | None = None) -> None:
    """``stopped / stop_requested``. A stopped task is told nothing (D7), and nothing staged for it goes
    out after the stop: whatever is still on its way is settled once (waits.settle_at_ending).
    """
    waits.settle_at_ending(rt, conn, task_id, now=now)
    store.transition(conn, task_id, "stopped", "stopped", now=now, epoch=epoch, reason="stop_requested")


def ctx_stop_check(rt: Runtime, run: StepRun) -> None:
    """Inside should_pause(): a task with a stop recorded raises StopRequested in the step.

    A stop that arrived while the step runs is applied here, with every signal
    of this task before it in arrival order, so the step stops before its next
    paid call rather than at the next tick.
    """
    waiting = rt.store.conn.execute(
        "SELECT MAX(id) FROM signals WHERE job_id = ? AND state = 'new' AND type = 'stop'", (run.task_id,)
    ).fetchone()[0]
    if waiting is not None:
        for (signal_id,) in rt.store.conn.execute(
            "SELECT id FROM signals WHERE job_id = ? AND state = 'new' AND id <= ? ORDER BY id",
            (run.task_id, int(waiting)),
        ).fetchall():
            _apply_one(rt, int(signal_id))
    if task(rt.store.conn, run.task_id)["stop_requested"]:
        raise StopRequested(f"job {run.task_id}")


def on_stopped(rt: Runtime, run: StepRun) -> Next:
    """The step's child raised StopRequested: ``stopped / stop_requested``, no response (D7). ``release``."""
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'stopped' WHERE id = ?", (now, run.attempt_id))
        end_stopped(rt, conn, run.task_id, now=now, epoch=run.claim.epoch)
    return "release"
