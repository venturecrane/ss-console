"""Draining for a release: the running step pauses at ``should_pause()`` and the runner exits.

Builder C owns the pause path. ``request`` and ``is_draining`` are final: the
control table's one row holds the flag, so a drain asked for by another
process is seen at the next tick.
"""

from __future__ import annotations

from workrunner.core.runtime import Next, Runtime, StepRun
from workrunner.core.store import Store


def request(st: Store, *, now: float) -> None:
    with st.tx() as conn:
        conn.execute("UPDATE control SET drain = 1, drain_at = ? WHERE id = 1", (now,))


def clear(st: Store) -> None:
    with st.tx() as conn:
        conn.execute("UPDATE control SET drain = 0, drain_at = NULL WHERE id = 1")


def is_draining(st: Store) -> bool:
    return bool(st.conn.execute("SELECT drain FROM control WHERE id = 1").fetchone()[0])


def ctx_should_pause(rt: Runtime, run: StepRun) -> bool:
    """Inside should_pause(): True while draining; sets ``run.paused`` so the outcome goes to on_paused."""
    if not is_draining(rt.store):
        return False
    raise NotImplementedError("builder C: drain.ctx_should_pause (a drain during a step)")


def on_paused(rt: Runtime, run: StepRun) -> Next:
    """After a paused step's child returns: ``paused_for_release`` (running -> queued), not an attempt."""
    raise NotImplementedError("builder C: drain.on_paused")
