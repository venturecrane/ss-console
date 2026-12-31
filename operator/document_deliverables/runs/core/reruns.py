"""Re-runs (D11, D12). Builder C owns this file.

On a queued task a re-run merges into the same generation (later values win
per key). On a task waiting on the client or an approver it merges too, and the
open wait, its held acts and any reply not yet sent are withdrawn in the same
transaction, so the walk asks again from the new inputs and an act prepared
from the old ones can never go out. While running or in help it is held (``rerun_held``,
``jobs.pending_rerun_json``) until the step boundary or the end of help. On an
ended task it starts a new generation (``rerun_started``, a new "Got it.").

Applying one sets the cursor back to NULL in the same transaction: the next
claim walks the steps from the first, and a step whose input hash still
matches records ``step_reused`` (the walk is steps.py's). That is what lets a
re-run redo exactly the steps its new inputs touch and nothing else.

Every function here runs inside the caller's transaction except
``apply_at_boundary``, which is the runner's own step boundary.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from document_deliverables.runs.core import events, hashing, responses, states, store, waits
from document_deliverables.runs.core.runtime import Claim, Runtime

HELD_STATES = ("running", "waiting_help")
WITHDRAWN_STATES = ("waiting_client", "waiting_approval")


def receive(rt: Runtime, conn: sqlite3.Connection, task_id: int, inputs: dict[str, Any], *, now: float) -> str:
    """A re-run signal, inside the signal's apply transaction. Returns the signal's state to write.

    "ignored" when the merged inputs would not pass the kind's declaration: a
    re-run must never put a task into a shape its kind refuses, so it is
    recorded (``signal_ignored``) and changes nothing.
    """
    row = store.task(conn, task_id)
    held = _pending(row)
    merged = {**json.loads(row["inputs_json"]), **held, **inputs}
    if not _inputs_valid(rt, row, merged):
        events.append(conn, task_id, "signal_ignored", now, {"why": "rerun_inputs_refused"})
        return "ignored"
    state = str(row["state"])
    if state in HELD_STATES:
        conn.execute(
            "UPDATE jobs SET pending_rerun_json = ? WHERE id = ?", (hashing.canonical({**held, **inputs}), task_id)
        )
        events.append(conn, task_id, "rerun_held", now, {"keys": sorted(inputs)})
    elif state in states.TERMINAL:
        _new_generation(conn, row, merged, now=now)
    elif state in WITHDRAWN_STATES:
        _withdraw_and_merge(conn, task_id, merged, now=now)
    else:
        _merge(conn, task_id, merged, now=now)
    return "applied"


def after_help(rt: Runtime, conn: sqlite3.Connection, task_id: int, *, now: float) -> None:
    """Inside the transaction that ends a help row, after the task's new state is written.

    A held re-run is applied whatever the ending: a task help left ended gets a
    new generation; one help handed back merges into its own generation before
    any step runs again, so a clearance is never applied to stale inputs.
    """
    row = store.task(conn, task_id)
    held = _pending(row)
    # A stop during help drops the held re-run: a person asked for the task to stop, so it stays stopped.
    if row["pending_rerun_json"] is None or row["state"] == "stopped":
        return
    merged = {**json.loads(row["inputs_json"]), **held}
    if str(row["state"]) in states.TERMINAL:
        _new_generation(conn, row, merged, now=now)
    else:
        _merge(conn, task_id, merged, now=now)


def apply_at_boundary(rt: Runtime, claim: Claim) -> bool:
    """Between steps of a claim: apply a held re-run. True when one was applied (the walk starts over)."""
    if store.task(rt.store.conn, claim.task_id)["pending_rerun_json"] is None:
        return False
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.task_id, claim.epoch)
        row = store.task(conn, claim.task_id)
        if row["pending_rerun_json"] is None:
            return False
        _merge(conn, claim.task_id, {**json.loads(row["inputs_json"]), **_pending(row)}, now=now)
    return True


def _pending(row: sqlite3.Row) -> dict[str, Any]:
    raw = row["pending_rerun_json"]
    return {} if raw is None else dict(json.loads(raw))


def _inputs_valid(rt: Runtime, row: sqlite3.Row, merged: dict[str, Any]) -> bool:
    """Checked against the kind as declared now. A kind that is not loadable is checked at its claim instead."""
    kind = rt.registry.get(str(row["kind"]))
    if kind is None:
        return True
    try:
        kind.decl.validate_inputs(merged)
    except ValueError:
        return False
    return True


def _merge(conn: sqlite3.Connection, task_id: int, merged: dict[str, Any], *, now: float, record: bool = True) -> None:
    """Same generation: no new "Got it." (D11). The cursor goes back so the walk decides what to redo."""
    conn.execute(
        "UPDATE jobs SET inputs_json = ?, inputs_hash = ?, pending_rerun_json = NULL, cursor_step = NULL, "
        "attempt = 0, updated_at = ? WHERE id = ?",
        (json.dumps(merged, sort_keys=True), hashing.sha256_of(merged), now, task_id),
    )
    if record:
        events.append(conn, task_id, "rerun_applied", now, {"inputs_hash": hashing.sha256_of(merged)})


def _withdraw_and_merge(conn: sqlite3.Connection, task_id: int, merged: dict[str, Any], *, now: float) -> None:
    """A waiting task asked again: what it waits on was built from the old inputs, so it is all withdrawn.

    The open wait (a question, the cost question, an approval) and every act
    it held are cancelled, and a reply staged but not yet attempted is taken
    back; the task is queued so the walk runs from the new inputs and asks
    again only if it still needs to.
    """
    waits.cancel_open_waits(conn, task_id, now=now)
    waits.cancel_stale_tells(conn, task_id, now=now)
    _merge(conn, task_id, merged, now=now, record=False)
    store.transition(conn, task_id, "queued", "rerun_applied", now=now, data={"inputs_hash": hashing.sha256_of(merged)})


def _new_generation(conn: sqlite3.Connection, row: sqlite3.Row, merged: dict[str, Any], *, now: float) -> None:
    """An ended task asked again: a fresh run with a fresh cap, the stop cleared, and its own "Got it.".

    ``step_in`` is kept: it records that a helper once stepped in on this task.
    ``help_round`` starts again, because round trips are counted per run.
    """
    task_id = int(row["id"])
    generation = int(row["generation"]) + 1
    cap = conn.execute(
        "SELECT cost_cap FROM runs WHERE job_id = ? ORDER BY generation DESC LIMIT 1", (task_id,)
    ).fetchone()[0]
    conn.execute(
        "UPDATE jobs SET generation = ?, inputs_json = ?, inputs_hash = ?, pending_rerun_json = NULL, "
        "cursor_step = NULL, attempt = 0, help_round = 0, stop_requested = 0, run_after = NULL WHERE id = ?",
        (generation, json.dumps(merged, sort_keys=True), hashing.sha256_of(merged), task_id),
    )
    conn.execute(
        "INSERT INTO runs (job_id, generation, cost_cap, started_at) VALUES (?, ?, ?, ?)",
        (task_id, generation, int(cap), now),
    )
    store.transition(conn, task_id, "queued", "rerun_started", now=now, data={"generation": generation})
    responses.stage_got_it(conn, task_id, now=now)
