"""A recipe run's runner state as row_recipe.py reads it: why it ended, whether it can be resumed, and the resume's
one clearance (a ``work_failed`` stop). Read-only but for that one signal."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

#: The events a run's ending keeps of its runner state (``why.json``).
WHY_EVENTS = 40
#: The one stop a resume clears: a run that failed (the kind's ``work_failed``), asked anew from where it
#: failed (document_deliverables/runs/core/help.py ``clear``: the step's failed runs and refused model calls; its answers replay).
WORK_FAILED = "work_failed"


def why(task_home: Path) -> list[dict[str, Any]]:
    """Each task of a run's runner state: its state, every stop it asked help for (step, code, what was tried), each
    model call that came back an error (its key and the error's name) and its last events. Read before the state is deleted, so a failed run keeps the record of the step that failed."""
    import sqlite3

    out: list[dict[str, Any]] = []
    for db in sorted((task_home / "state").glob("*/state.db")):
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        except sqlite3.Error as exc:
            out.append({"state_db": db.parent.name, "unread": type(exc).__name__})
            continue
        conn.row_factory = sqlite3.Row
        try:
            tasks = [dict(r) for r in conn.execute("SELECT id, state FROM jobs ORDER BY id")]
            helps = [dict(r) for r in conn.execute(
                "SELECT job_id, step, stop_code, tried, mode, state FROM help_requests ORDER BY id")]  # fmt: skip
            last = [dict(r) for r in conn.execute(
                "SELECT job_id, type, at, data_json FROM events ORDER BY id DESC LIMIT ?", (WHY_EVENTS,))]  # fmt: skip
            calls = [dict(r) for r in conn.execute(
                "SELECT job_id, step, call_key, json_extract(reply_json, '$.content.error') AS error FROM calls "
                "WHERE json_valid(reply_json) AND json_extract(reply_json, '$.content.error') IS NOT NULL ORDER BY id")]  # fmt: skip
            out.append({"state_db": db.parent.name, "jobs": tasks, "help": helps, "failed_calls": calls,
                        "events": last[::-1]})  # fmt: skip
        except sqlite3.Error as exc:
            out.append({"state_db": db.parent.name, "unread": f"{type(exc).__name__}: {exc}"[:200]})
        finally:
            conn.close()
    return out


def settled(home: Path) -> bool:
    """The row delivered (seat_home ``keep_as_delivered``) or closed another way (hand_closed ``close``)."""
    return (home / ".DELIVERED").exists() or (home / "closed.json").exists()


def _open_help(task_home: Path) -> list[dict[str, Any]] | None:
    """Every open help request and every task's state in a run's runner state; None when it holds none or does not
    read."""
    import sqlite3

    dbs = sorted((task_home / "state").glob("*/state.db"))
    if not dbs:
        return None
    out: list[dict[str, Any]] = []
    for db in dbs:
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        except sqlite3.Error:
            return None
        try:
            tasks = conn.execute("SELECT id, state FROM jobs").fetchall()
            helps = conn.execute(
                "SELECT id, job_id, stop_code, mode FROM help_requests WHERE state = 'open' ORDER BY id").fetchall()  # fmt: skip
        except sqlite3.Error:
            return None
        finally:
            conn.close()
        out.append({"db": db, "jobs": [(int(j), str(s)) for j, s in tasks],
                    "help": [(int(i), int(j), str(c), str(m)) for i, j, c, m in helps]})  # fmt: skip
    return out


def stepped_in(task_home: Path) -> bool:
    """A task of the run waits on a step-in no resume can clear, any but a ``work_failed`` one: it cannot be resumed."""
    helps = [h for s in _open_help(task_home) or [] for h in s["help"]]
    return any(mode == "step_in" and code != WORK_FAILED for _i, _j, code, mode in helps)


def resumable(home: Path, task_home: Path) -> bool:
    """Whether a run that did not finish keeps its task home: the row not settled, runner state that reads, and every
    task in it neither ended (finished, could not, stopped) nor past its clears."""
    from document_deliverables.runs.core.states import TERMINAL

    if settled(home):
        return False
    states = _open_help(task_home)
    if not states:
        return False
    return not any(st in TERMINAL for s in states for _j, st in s["jobs"]) and not stepped_in(task_home)


def clear_work_failed(task_home: Path, key: str) -> int:
    """The resume's one clearance: each open ``work_failed`` help request sent its help-clear signal, a step-in too,
    applied at the runner's next tick (signals ``help_clear``), so the step runs again from where it failed: each of
    its model calls that came back an error is asked anew (spend ``set_aside_failed_calls``), its answered ones replay
    but the one the step said it stopped on (work ``set_aside_named``).
    Nothing at all is cleared when any open stop is another one: a clearance on the bar or the measure files the chronology as it stood (measure.py), so that run reports its code again. How many were sent."""
    from document_deliverables.runs.core import signals, store

    states = _open_help(task_home) or []
    helps = [(s["db"], h) for s in states for h in s["help"]]
    if not helps or any(code != WORK_FAILED for _db, (_i, _j, code, _mode) in helps):
        return 0
    for db, (help_id, task_id, _code, _mode) in helps:
        st = store.Store(db)
        try:
            payload = {"type": "help_clear", "help": help_id,
                       "clearance": "recipe run again: the run that failed is asked anew"}  # fmt: skip
            signals.receive(st, task_id=task_id, idem_key=f"recipe-resume:{key}:{help_id}", payload=payload,
                            now=time.time())  # fmt: skip
        finally:
            st.conn.close()
    return len(helps)
