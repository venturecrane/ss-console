"""The worker port: one agent program doing a whole task, as the ops workspace's agent does by hand.

The runner reaches it only through ``Ctx.work``, which reserves the run's own
ceiling (or, given none, the task's remaining room) under its cost cap first and
passes the same amount as ``limits.max_cost_micros``, and the run's own spending bound as
``limits.budget_micros`` (the step's ceiling, never the reservation), settles what the run reports it cost
(one that brings back no cost report, ``usage_micros`` None, at its budget, as presumed spend), and replays a settled run's reply after a kill, so a finished run is never run
twice. The task names a folder of inputs the runner laid out and an empty
folder for the work; everything the program leaves in ``out_dir`` comes back
as kept files.

A worker whose runs are billed to no metered key says so with ``metered =
False`` (an agent on a subscription rather than a key billed per use). The runner then reserves nothing for its
runs and settles each at 0 metered micros: the task's cost cap and the month
allowance neither count nor stop them. What such a run reported it would have
cost is kept beside it as information (``NOTIONAL``), never as spend. A worker
that says nothing is metered, as every worker was before.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NotRequired, Protocol, TypedDict


class WorkLimits(TypedDict):
    max_cost_micros: int
    timeout_s: int
    #: The run's own spending bound, for the program's budget flag: the step's ceiling, or the task's room when
    #: it gives none. Separate from ``max_cost_micros``, the reservation, which is 0 for an unmetered worker:
    #: a budget derived from the reservation was 0 and ended every subscription run (2026-12-10).
    budget_micros: NotRequired[int]


class WorkTask(TypedDict):
    brief: str
    inputs_dir: str
    out_dir: str
    limits: WorkLimits
    #: The model the run is named to run on (the program's ``--model``); absent, the program's own choice.
    model: NotRequired[str]


# usage_limit, no_time_left, no_subscription and worker_unavailable: the run did no work (every account at
# its limit, no time to start one, no subscription login to run it on, or the worker's program not reachable);
# the runner defers the task rather than keeping the reply as the run's answer (core/work.py).
# credential_in_output: the run's output held a credential, and nothing of it came back.
ERROR_CODES = (
    "timeout",
    "budget",
    "no_output",
    "bad_exit",
    "usage_limit",
    "no_time_left",
    "no_subscription",
    "worker_unavailable",
    "credential_in_output",
)

#: What a run that goes on from an earlier run of the same task is told (core/resume.py, and the worker's own
#: account loop, document_deliverables/support/worker_cli.py): its out folder already holds what that run wrote.
RESUME_NOTE = (
    "An earlier run of this same task was stopped before it finished (a usage limit, its time or its budget). "
    "What it had written is already in your out folder: read it first, keep what is finished and right, and "
    "finish the rest. Do not start again from nothing."
)

#: On a settled work run's reply (its usage and its content): what a run on no metered key reported it
#: would have cost, in micros. Information only: never counted against a cap, an allowance or a bill.
NOTIONAL = "subscription_notional_micros"


@dataclass(frozen=True)
class WorkerReply:
    """``files`` are references (name relative to out_dir, sha256, size) to what the program left there."""

    ok: bool
    files: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)
    #: What the run reported it cost. None when it brought back no cost report (a timeout, a crash that printed
    #: nothing, a reply withheld): never 0 for a lost report, since 0 is a cost (core/work.py RunCost).
    usage_micros: int | None = 0
    error_code: str | None = None

    def to_wire(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "files": [dict(f) for f in self.files],
            "result": dict(self.result),
            "usage_micros": None if self.usage_micros is None else int(self.usage_micros),
            "error_code": self.error_code,
        }


class Worker(Protocol):
    def run(self, idem_key: str, task: WorkTask) -> WorkerReply: ...


def metered(worker: object) -> bool:
    """Whether ``worker``'s runs are paid from a metered key: True unless it says ``metered = False``."""
    return getattr(worker, "metered", True) is not False
