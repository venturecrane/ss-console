"""The task host's loop for a kind of work that BACKS_OFF (``daemon.Daemon.tick``):
the demand kind of work and the drafting family. No head-of-line starvation, and a
held task is final.

A mixin of ``daemon.Daemon`` (it holds no state of its own): every method
reads and writes the task's ``daemon.json`` through the host's own
``_daemon_state`` / ``_write_state``, and logs to the kind's loop logger.
"""

from __future__ import annotations

from typing import Any

from . import resume as resume_mod


class BackOff:
    def _refuse_held_resumes(self: Any) -> None:
        """A held task is FINAL. Its ledger has no held -> running edge, and a
        hold means a person must read the reason (a refused letter, a wrong
        destination); resuming it would replay the same refusal or, worse,
        file what was refused. A marker for one is removed, loudly."""
        if not self.queue.is_dir():
            return
        for marker in self.queue.glob(f"{resume_mod.MARKER_PREFIX}*.json"):
            task_id = marker.name[len(resume_mod.MARKER_PREFIX) : -len(".json")]
            if self._daemon_state(task_id).get("state") == "held":
                self._loop_log.error(self.HELD_RESUME_REFUSED, task_id)
                marker.unlink(missing_ok=True)

    def _ready(self: Any) -> list[str]:
        now = self.clock()
        return [j for j in self._in_progress() if float(self._daemon_state(j).get("retry_after") or 0) <= now]

    def _defer(self: Any, task_id: str) -> None:
        """Back the task off (1, 2, 4 ... 60 minutes) so a task that keeps
        deferring cannot hold the head of the queue: the next tick claims the
        task behind it (review of #3074)."""
        n = int(self._daemon_state(task_id).get("deferrals") or 0) + 1
        self._write_state(task_id, deferrals=n, retry_after=self.clock() + min(60.0 * 2 ** (n - 1), 3600.0))

    def _run_backing_off(self: Any, task_id: str) -> str:
        try:
            result = self.run_task(task_id)
        except Exception:  # noqa: BLE001 - one task's crash backs that task off (logged with its trace); it must not wedge the kind's head
            self._loop_log.exception("%s task %s could not be started; backing it off", self.TASK_WORD, task_id)
            result = "deferred"
        if result == "deferred":
            self._defer(task_id)
        elif result in ("waiting", "requeued"):
            # Another kind's child is running, or the task is retried after a
            # delay (requeue.py): the kind of work set retry_after itself, and clearing
            # it fired every retry within seconds (review, 2026-12-03).
            pass
        else:
            self._write_state(task_id, deferrals=0, retry_after=None)
        return result


__all__ = ["BackOff"]
