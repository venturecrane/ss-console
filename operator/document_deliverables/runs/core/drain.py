"""Draining for a release: the running step pauses at ``should_pause()`` and the runner exits.

``request`` and ``is_draining`` are final: the control table's one row holds
the flag, so a drain asked for by another process is seen at the next tick.
A paused step is not an attempt and saves nothing; its task goes back to
queued at the same cursor, so the new release resumes it there (versions.py
decides whether it may).
"""

from __future__ import annotations

from document_deliverables.runs.core import store
from document_deliverables.runs.core.runtime import Next, Runtime, StepRun
from document_deliverables.runs.core.store import Store


def request(st: Store, *, now: float) -> None:
    with st.tx() as conn:
        conn.execute("UPDATE control SET drain = 1, drain_at = ? WHERE id = 1", (now,))


def clear(st: Store) -> None:
    with st.tx() as conn:
        conn.execute("UPDATE control SET drain = 0, drain_at = NULL WHERE id = 1")


def is_draining(st: Store) -> bool:
    return bool(st.conn.execute("SELECT drain FROM control WHERE id = 1").fetchone()[0])


def ctx_should_pause(rt: Runtime, run: StepRun) -> bool:
    """Inside should_pause(): True while draining; the caller sets ``run.paused`` so the outcome goes to on_paused."""
    return is_draining(rt.store)


def on_paused(rt: Runtime, run: StepRun) -> Next:
    """After a paused step's child returns: ``paused_for_release`` (running -> queued), not an attempt.

    The attempt row is closed as ``paused`` and the task's attempt count given
    back, so a release can never use up a step's attempts. Whatever the step
    held to stage is dropped with the attempt: nothing it did was committed.
    """
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'paused' WHERE id = ?", (now, run.attempt_id))
        conn.execute(
            "UPDATE jobs SET attempt = MAX(attempt - 1, 0) WHERE id = ? AND lease_epoch = ?",
            (run.task_id, run.claim.epoch),
        )
        store.transition(
            conn,
            run.task_id,
            "queued",
            "paused_for_release",
            now=now,
            epoch=run.claim.epoch,
            data={"step": run.step.id},
        )
    return "release"
