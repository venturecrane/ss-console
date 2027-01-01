"""Named crash points. A no-op unless WORKRUNNER_FAULT is set.

A crash point is named by (point, task, ordinal): the ordinal-th time THIS task
reaches the point in this process. Counting per task is what makes a kill land
in the same place on every run: with two jobs in two slots, the order in which
their points interleave is the scheduler's, but each job's own sequence is not.

``WORKRUNNER_FAULT=<point>:<task>:<ordinal>`` ends the process with
``os._exit(137)`` there: no cleanup, no flush, no ``finally``, which is what a
kill looks like to the store. ``WORKRUNNER_FAULT=record`` appends each
``<point>:<task>:<ordinal>`` reached to the file named by WORKRUNNER_FAULT_LOG,
so the kill matrix knows every place to kill.
"""

from __future__ import annotations

import os

POINTS: tuple[str, ...] = (
    "after_submit",
    "after_claim",
    "call_reserved",
    "call_returned",
    "call_settled",
    "step_committed",
    "effect_performed",
    "effect_sent",
    "effect_confirmed",
    "request_staged",
    "second_decided",
)
ENV = "WORKRUNNER_FAULT"
LOG_ENV = "WORKRUNNER_FAULT_LOG"
KILL_CODE = 137

# Per process on purpose: a restarted runner counts from one again.
_counts: dict[tuple[str, int], int] = {}


def parse(spec: str) -> tuple[str, int, int]:
    """(point, task, ordinal) of a ``<point>:<task>:<ordinal>`` spec. Anything else is refused, never ignored."""
    point, task, ordinal = spec.split(":")
    if point not in POINTS or not task.isdigit() or not ordinal.isdigit() or int(ordinal) < 1:
        raise ValueError(f"{ENV}={spec!r} is not <point>:<task>:<ordinal>")
    return point, int(task), int(ordinal)


def hit(point: str, task_id: int) -> None:
    if point not in POINTS:
        raise ValueError(f"{point!r} is not a crash point")
    spec = os.environ.get(ENV, "")
    if not spec:
        return
    n = _counts[(point, task_id)] = _counts.get((point, task_id), 0) + 1
    if spec == "record":
        with open(os.environ[LOG_ENV], "a", encoding="utf-8") as fh:
            fh.write(f"{point}:{task_id}:{n}\n")
        return
    if parse(spec) == (point, task_id, n):
        os._exit(KILL_CODE)


def arm(point: str, task_id: int, ordinal: int) -> None:
    """Arm a kill at the ordinal-th time ``job_id`` reaches ``point`` from now on (the harness's KillAt)."""
    os.environ[ENV] = f"{point}:{task_id}:{ordinal}"
    parse(os.environ[ENV])
    _counts[(point, task_id)] = 0


def reset() -> None:
    _counts.clear()
