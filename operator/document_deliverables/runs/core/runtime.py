"""The shared types every core module passes around: the ports, the runtime, a claim, one step attempt.

They live here, not in runner.py, so a module owned by one builder can name
them without importing the runner.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from document_deliverables.runs.core.declaration import KindDecl, StepDecl
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.store import Store
from document_deliverables.runs.ports.bundle import Ports

# What a handler tells the runner after a step attempt ends:
#   "continue": the task is still running under this claim; go to the next step or finish.
#   "release":  the handler moved the task out of running (a wait, help, an ending); drop the claim.
Next = Literal["continue", "release"]


class CtxRefused(Exception):
    """A Ctx call the step may not make (a read it did not declare, an undeclared verb). The step sees an error."""


class RunnerDefect(Exception):
    """The runner itself is wrong about one task (a constraint its own writes broke, a state that cannot
    happen). Not the kind's fault and not the client's: the runner sets that task aside and goes on."""

    def __init__(self, detail: str, task_id: int | None = None) -> None:
        super().__init__(detail)
        self.task_id = task_id


@dataclass
class Hooks:
    """Points the harness watches. ``before_ctx_reply(run, op)`` runs before a Ctx call is answered (D19)."""

    before_ctx_reply: Callable[[StepRun, str], None] | None = None


@dataclass
class Runtime:
    store: Store
    registry: Registry
    ports: Ports
    state_dir: Path
    hooks: Hooks = field(default_factory=Hooks)
    # Receipts of effects performed but not yet marked sent, by effect id: a store fault while
    # marking is retried from here, never by performing again. Lost with the process, which is
    # right: after a kill the outcome is uncertain and the lookup (or unknown) path decides.
    performed: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Tasks the runner set aside after its own defect about them (RunnerDefect, an SQLite error
    # that is not a store fault): not claimed, not sent for, until the next start retries them.
    set_aside: set[int] = field(default_factory=set)
    # Tasks whose work run found no time left in this sitting (work.on_deferred): not claimed again by
    # this process. The caller's next sitting, a new process, claims them at once.
    out_of_time: set[int] = field(default_factory=set)

    def now(self) -> float:
        return self.ports.clock.now()


@dataclass(frozen=True)
class Claim:
    task_id: int
    epoch: int
    generation: int
    decl: KindDecl
    kind_dir: Path


@dataclass
class StepRun:
    """One attempt of one step: what the runner knows while the step's child runs."""

    claim: Claim
    step: StepDecl
    number: int
    input_hash: str
    attempt_id: int
    effects: list[dict[str, Any]] = field(default_factory=list)
    consumed: dict[str, Any] = field(default_factory=dict)
    fingerprints: list[dict[str, Any]] = field(default_factory=list)
    ctx_calls: int = 0
    # What the runner has SERVED to the child. A plug-in can swallow the raise it was sent;
    # the runner decides from these, never from what the child reports afterwards.
    paused: bool = False
    limit_hit: str | None = None
    stop_served: bool = False
    # A work run that did no work (its error code): the task goes back to the queue, not as an attempt.
    deferred: str | None = None
    # Model replies received but not yet recorded, by "<call_key>:<request hash>": a store
    # fault while settling is retried from here, never by calling the model again.
    unsettled: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def task_id(self) -> int:
        return self.claim.task_id
