"""A task meets new code: its kind's declaration changed between its claims. Builder C owns this file.

A task continues when its saved version is the current one, or is in the new
declaration's ``resumes_from`` and every step with a saved result in this
generation still exists, and its inputs still pass the declaration
(``kind_version_moved``). Otherwise help opens with
``kind_version_incompatible``: a task is never run blind on code it was not
written for. A kind with no loadable declaration at claim opens help with
``kind_missing`` (D16).

A task submitted while its kind could not be loaded carries version 0 and has
run nothing, so the first declaration that loads adopts it, provided its
inputs pass.
"""

from __future__ import annotations

import json
import sqlite3

from document_deliverables.runs.core import events, help, store
from document_deliverables.runs.core.declaration import KindDecl
from document_deliverables.runs.core.runtime import Claim, Runtime

NEVER_BOUND = 0  # intake.UNKNOWN_KIND_VERSION; restated so this module stays below intake


def check_at_claim(rt: Runtime, claim: Claim) -> bool:
    """True when the claim may run its steps on ``claim.decl``; False after opening help (claim released)."""
    saved = int(store.task(rt.store.conn, claim.task_id)["kind_version"])
    if saved == claim.decl.version:
        return True
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.task_id, claim.epoch)
        problem = incompatibility(conn, claim.task_id, claim.generation, saved, claim.decl)
        if problem is None:
            conn.execute(
                "UPDATE jobs SET kind_version = ?, max_attempts = ? WHERE id = ? AND lease_epoch = ?",
                (claim.decl.version, claim.decl.max_attempts, claim.task_id, claim.epoch),
            )
            events.append(conn, claim.task_id, "kind_version_moved", now, {"from": saved, "to": claim.decl.version})
            return True
        help.open_help(
            rt,
            conn,
            claim.task_id,
            step=_cursor_step(conn, claim.task_id),
            stop_code="kind_version_incompatible",
            tried=problem,
            now=now,
            epoch=claim.epoch,
        )
    return False


def incompatibility(conn: sqlite3.Connection, task_id: int, generation: int, saved: int, decl: KindDecl) -> str | None:
    """Why a task saved on version ``saved`` cannot go on under ``decl``; None when it can."""
    if saved != NEVER_BOUND and saved not in decl.resumes_from:
        return f"version {decl.version} does not resume from version {saved}"
    declared = {s.id for s in decl.steps}
    rows = conn.execute(
        "SELECT DISTINCT step FROM step_results WHERE job_id = ? AND generation = ? ORDER BY step",
        (task_id, generation),
    ).fetchall()
    gone = [str(r[0]) for r in rows if str(r[0]) not in declared]
    if gone:
        return f"version {decl.version} no longer has steps {gone} that hold saved results"
    unrun = _unrun_before_cursor(conn, task_id, decl, saved)
    if unrun is not None:
        return unrun
    try:
        decl.validate_inputs(json.loads(store.task(conn, task_id)["inputs_json"]))
    except ValueError as exc:
        return f"version {decl.version} refuses the task's inputs: {exc}"
    return None


def _unrun_before_cursor(
    conn: sqlite3.Connection, task_id: int, decl: KindDecl, saved: int = NEVER_BOUND
) -> str | None:
    """Resuming at the cursor skips every step ordered before it, so each must already hold a result.

    A new version that adds a step before the task's cursor would otherwise
    never run that step for this task, and the steps after it would read
    nothing where the declaration promises its result. A step the declaration
    says was added after the task's saved version (``since``) is the exception:
    the kind declares that a task saved before it goes on without it, and its
    later steps read no result of it (2026-12-13).
    """
    cursor = store.task(conn, task_id)["cursor_step"]
    if cursor is None:
        return None  # the walk starts from the first step and runs whatever has no result
    if cursor and cursor not in decl.order:
        return f"version {decl.version} no longer has the step {cursor!r} the task stands at"
    before = decl.order if not cursor else decl.order[: decl.order.index(cursor)]
    held = {str(r[0]) for r in conn.execute("SELECT DISTINCT step FROM step_results WHERE job_id = ?", (task_id,))}
    since = {s.id: s.since for s in decl.steps}
    added = {s for s in before if saved != NEVER_BOUND and since.get(s, 1) > saved}
    missing = [s for s in before if s not in held and s not in added]
    if missing:
        return f"version {decl.version} has steps {missing} before the task's place that it never ran"
    return None


def on_kind_missing(rt: Runtime, task_id: int, epoch: int) -> None:
    """At claim, the task's kind has no loadable declaration: help with ``kind_missing`` at the task's
    cursor step (None when it never reached one). The task keeps its state until claimed (risk 6).
    """
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, task_id, epoch)
        kind = str(store.task(conn, task_id)["kind"])
        help.open_help(
            rt,
            conn,
            task_id,
            step=_cursor_step(conn, task_id),
            stop_code="kind_missing",
            tried=f"no loadable declaration for kind {kind!r}",
            now=now,
            epoch=epoch,
        )


def _cursor_step(conn: sqlite3.Connection, task_id: int) -> str | None:
    """The step the task stands at; None before its first step and after its last."""
    cursor = store.task(conn, task_id)["cursor_step"]
    return str(cursor) if cursor else None
