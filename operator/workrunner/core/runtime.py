"""The shared types every core module passes around: the ports, the runtime, a claim, one step attempt.

They live here, not in runner.py, so a module owned by one builder can name
them without importing the runner.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from workrunner.core.declaration import KindDecl, StepDecl
from workrunner.core.registry import Registry
from workrunner.core.store import Store
from workrunner.ports.approver import Approver
from workrunner.ports.client import ClientAnswers
from workrunner.ports.clock import Clock
from workrunner.ports.doorway import Doorway
from workrunner.ports.helper import Helper
from workrunner.ports.level import LevelPort
from workrunner.ports.library import LibraryPort
from workrunner.ports.model import Model
from workrunner.ports.responder import Responder

# What a handler tells the runner after a step attempt ends:
#   "continue": the job is still running under this claim; go to the next step or finish.
#   "release":  the handler moved the job out of running (a wait, help, an ending); drop the claim.
Next = Literal["continue", "release"]


class CtxRefused(Exception):
    """A Ctx call the step may not make (a read it did not declare, an undeclared verb). The step sees an error."""


class RunnerDefect(Exception):
    """The runner itself is wrong about one job (a constraint its own writes broke, a state that cannot
    happen). Not the kind's fault and not the client's: the runner sets that job aside and goes on."""

    def __init__(self, detail: str, job_id: int | None = None) -> None:
        super().__init__(detail)
        self.job_id = job_id


@dataclass
class Ports:
    responder: Responder
    model: Model
    doorway: Doorway
    library: LibraryPort
    level: LevelPort
    clock: Clock
    client: ClientAnswers
    approver: Approver
    helper: Helper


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
    # Jobs the runner set aside after its own defect about them (RunnerDefect, an SQLite error
    # that is not a store fault): not claimed, not sent for, until the next start retries them.
    set_aside: set[int] = field(default_factory=set)

    def now(self) -> float:
        return self.ports.clock.now()


@dataclass(frozen=True)
class Claim:
    job_id: int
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
    # Model replies received but not yet recorded, by "<call_key>:<request hash>": a store
    # fault while settling is retried from here, never by calling the model again.
    unsettled: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def job_id(self) -> int:
        return self.claim.job_id
