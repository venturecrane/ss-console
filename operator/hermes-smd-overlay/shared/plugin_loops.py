"""The background loops the plugins start as they register, one of each to a process.

WHY HERE (2026-12-31). A gateway start loads every plugin twice: once as Hermes comes up, and again when the
activation hook forces a reload (``hooks/smd-overlay-activation``), which executes each plugin as a FRESH module.
Nothing stops the threads of the first load, and a "started" mark kept in a plugin is a new, empty one in the second.
So a loop started by the plugins ran twice for the life of the process, and two passes took one row together. This
package is not reloaded, so the mark is kept here.

THE LAST PLUGIN LOADED IS THE ONE THAT RUNS. A second start adds no thread, but the running one takes up its ``sweep``
from the next pass: the first load's module holds state nothing writes to any more. A pass under way is finished first.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict
from threading import Event, Lock, Thread
from typing import Any

logger = logging.getLogger(__name__)

_LOCK = Lock()
_THREADS: dict[str, Thread] = {}
_SWEEPS: dict[str, Callable[[], Any]] = {}


def running(name: str) -> bool:
    """Whether this process already runs the loop ``name``."""
    thread = _THREADS.get(name)
    return thread is not None and thread.is_alive()


def start(name: str, sweep: Callable[[], Any], interval_s: float, *, label: str) -> Thread:
    """Run ``sweep`` every ``interval_s`` seconds on the one daemon thread ``name``, and return that thread.

    ``sweep`` answers with a dataclass of counts that says whether anything was ``touched``. No bad pass ends the
    loop. ``label`` is how the log names it."""

    def loop() -> None:
        pause = Event()
        while not pause.wait(interval_s):
            try:
                result = _SWEEPS[name]()
            except Exception as exc:  # noqa: BLE001 - the loop must survive anything
                logger.warning("%s failed (%s)", label, exc)
                continue
            if result.touched:
                logger.info("%s %s", label, " ".join(f"{k}={v}" for k, v in asdict(result).items()))

    with _LOCK:
        _SWEEPS[name] = sweep
        if running(name):
            return _THREADS[name]
        thread = Thread(target=loop, name=name, daemon=True)
        thread.start()
        _THREADS[name] = thread
        return thread


__all__ = ["running", "start"]
