"""The worker port: one agent program doing a whole task, as the ops workspace's agent does by hand.

The runner reaches it only through ``Ctx.work``, which reserves the run's own
ceiling (or, given none, the job's remaining room) under its cost cap first and
passes the same amount as ``limits.max_cost_micros``, settles what the run reports it cost,
and replays a settled run's reply after a kill, so a finished run is never run
twice. The task names a folder of inputs the runner laid out and an empty
folder for the work; everything the program leaves in ``out_dir`` comes back
as kept files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict


class WorkLimits(TypedDict):
    max_cost_micros: int
    timeout_s: int


class WorkTask(TypedDict):
    brief: str
    inputs_dir: str
    out_dir: str
    limits: WorkLimits


# usage_limit and no_time_left: the run did no work (every account at its limit, or no time to start one);
# the runner defers the job rather than keeping the reply as the run's answer (core/work.py).
ERROR_CODES = ("timeout", "budget", "no_output", "bad_exit", "usage_limit", "no_time_left")


@dataclass(frozen=True)
class WorkerReply:
    """``files`` are references (name relative to out_dir, sha256, size) to what the program left there."""

    ok: bool
    files: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)
    usage_micros: int = 0
    error_code: str | None = None

    def to_wire(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "files": [dict(f) for f in self.files],
            "result": dict(self.result),
            "usage_micros": int(self.usage_micros),
            "error_code": self.error_code,
        }


class Worker(Protocol):
    def run(self, idem_key: str, task: WorkTask) -> WorkerReply: ...
