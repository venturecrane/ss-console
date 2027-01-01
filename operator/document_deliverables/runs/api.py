"""The only import surface for a plug-in: Ctx, the four outcomes, the check verdict, the ports.

A step cannot end a task or summon a person. It returns one of four outcomes;
the runner decides everything else (the order of steps, limits, cost, what is
filed and sent, the words of every response, and when a person checks).

Everything that crosses Ctx is JSON: a step's inputs, results, the requests it
makes and the payloads it stages. The step runs in a child process and every
Ctx call is one JSON line each way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

# The shared agent loop: plug-in-side code that touches only Ctx, kept in this package so every
# kind uses the one loop. agent.py imports this module only inside run_agent, so there is no cycle.
from document_deliverables.runs.agent import Tool, ToolError, run_agent
from document_deliverables.runs.ports.approver import Approver
from document_deliverables.runs.ports.client import ClientAnswers
from document_deliverables.runs.ports.clock import Clock
from document_deliverables.runs.ports.doorway import Doorway
from document_deliverables.runs.ports.errors import (
    CostLimitReached,
    LeaseLost,
    LibraryUnavailable,
    NotSupported,
    ReceiverError,
    StopRequested,
    WorkDeferred,
)
from document_deliverables.runs.ports.helper import Helper
from document_deliverables.runs.ports.kept import MAX_KEPT_BYTES, KeptRef
from document_deliverables.runs.ports.level import LevelPort
from document_deliverables.runs.ports.library import LibraryPort
from document_deliverables.runs.ports.model import Model, ModelReply
from document_deliverables.runs.ports.responder import Responder
from document_deliverables.runs.ports.worker import Worker, WorkerReply

__all__ = [
    "MAX_KEPT_BYTES",
    "Approver",
    "Ask",
    "CheckVerdict",
    "ClientAnswers",
    "Clock",
    "CostLimitReached",
    "Ctx",
    "Done",
    "Doorway",
    "Helper",
    "KeptRef",
    "LeaseLost",
    "LevelPort",
    "LibraryPort",
    "LibraryUnavailable",
    "LibraryView",
    "Model",
    "ModelReply",
    "NeedHelp",
    "NotSupported",
    "Outcome",
    "Plugin",
    "ReceiverError",
    "Responder",
    "Retry",
    "StopRequested",
    "Worker",
    "WorkDeferred",
    "WorkerReply",
    "Tool",
    "ToolError",
    "outcome_to_wire",
    "run_agent",
]


@dataclass(frozen=True)
class Done:
    """The step's result, saved once and never paid for twice."""

    result: Any


@dataclass(frozen=True)
class Retry:
    """Run the step again. The attempt is counted against ``max_attempts``."""


@dataclass(frozen=True)
class Ask:
    """Ask the client the question the kind declares under this code. The words are the declaration's."""

    question_code: str


@dataclass(frozen=True)
class NeedHelp:
    """Blocked: ask the ops workspace. ``stop_code`` is declared in ``[stops.<code>]``.

    ``stopped_on``: the call key whose answer the step could not use. Its answer, and those under it (the key, then
    ``:`` or ``.``), are asked anew after a clearance; every other answer of the step replays."""

    stop_code: str
    tried: str = ""
    stopped_on: str = ""


Outcome = Done | Retry | Ask | NeedHelp


@dataclass(frozen=True)
class CheckVerdict:
    ok: bool
    detail: str = ""


def outcome_to_wire(outcome: Outcome) -> dict[str, Any]:
    if isinstance(outcome, Done):
        return {"type": "done", "result": outcome.result}
    if isinstance(outcome, Retry):
        return {"type": "retry"}
    if isinstance(outcome, Ask):
        return {"type": "ask", "code": outcome.question_code}
    if isinstance(outcome, NeedHelp):
        said = {"type": "need_help", "stop_code": outcome.stop_code, "tried": outcome.tried}
        return {**said, "stopped_on": outcome.stopped_on} if outcome.stopped_on else said
    raise TypeError(f"a step returned {type(outcome).__name__}, not Done, Retry, Ask or NeedHelp")


class LibraryView(Protocol):
    """The client's library as a step sees it. Every document read is fingerprinted into the step's memo."""

    def examples(self, document_kind: str) -> list[dict[str, Any]]: ...

    def read(self, doc_id: str) -> dict[str, Any]: ...


class Ctx(Protocol):
    """What a step may touch. Each method is one round trip to the runner."""

    library: LibraryView

    def inputs(self) -> dict[str, Any]:
        """Only the inputs the step declares in ``reads``."""
        ...

    def result_of(self, step_id: str) -> Any:
        """The saved result of a step named in this step's ``after``; any other is refused."""
        ...

    def answer(self, question_code: str) -> str | None:
        """The client's answer to this declared question, if one is held for the task."""
        ...

    def clearance(self) -> str | None:
        """What the helper said when it cleared this step's obstacle, if it did."""
        ...

    def second_note(self) -> dict[str, Any] | None:
        """The second agent's note for this step, while its newest clearance is the second agent's.

        ``{"note": <words for the step's next run>, "held": [<kept files the runs it set aside left>]}``,
        or None (no clearance, or a person's: a person's words never reach a brief this way).
        """
        ...

    def saved(self) -> Any:
        """What this step saved on an earlier attempt in this generation, or None."""
        ...

    def save(self, value: Any) -> None:
        """Keep a value across attempts of this step (an agent's finished passes)."""
        ...

    def model(self, call_key: str, request: dict[str, Any]) -> ModelReply:
        """The only path to the model. Reserves first; raises CostLimitReached at a limit.

        A call whose key and request match a settled call replays it at no cost. A request that names no
        ``model`` is given the step's declared one (kind.toml ``model``) before it is hashed.
        """
        ...

    def model_batch(self, calls: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        """Many ``model`` calls at once, ``(call_key, request)`` each, answered in order: each is reserved,
        settled and replayed as its own ``model`` call, and the port may answer the new ones together (a
        provider's half-price batch). Raises CostLimitReached, reserving none, when their price does not fit."""
        ...

    def work(
        self,
        call_key: str,
        brief: str,
        *,
        reads: list[Any],
        timeout_s: int,
        max_cost_micros: int | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """One whole agent run on a task, through the same cost choke point as ``model``.

        ``model``: the model the run is named to run on, passed to the agent program; None runs it on the
        step's declared one (kind.toml ``model``, which every paid step names), hashed with the request.

        ``reads`` are kept-file references, or ``{"source", "query", "as"}`` naming a Doorway read that
        gives a path, laid out in the run's inputs folder. With ``max_cost_micros`` (one batch of a
        many-run step), the run reserves that ceiling against the task's cap and allowance and the agent's
        budget for it is the ceiling; without it, the run reserves the task's whole remaining room. Raises
        CostLimitReached when the reservation does not fit. Returns ``{ok, files, files_refused, result,
        usage_micros, error_code}``, ``files`` being kept references to what the run left in its out
        folder. A run whose key and request match a settled one is replayed, never run again, except one
        that ended ``usage_limit`` or ``no_time_left``: that is paid for, the call raises WorkDeferred
        (the runner puts the task back in the queue, not as an attempt), and the next call runs again.
        After help is cleared, the one run whose ending sent the step to help runs anew; the step's
        other settled runs replay.
        """
        ...

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        """Stage an outside act for when the step commits.

        ``key`` names the act: its verb as declared in the step's ``effects``,
        optionally followed by ``:<suffix>`` when the step makes two of one verb.
        ``target`` says where in the receiver it goes.
        """
        ...

    def read(self, target: str, query: dict[str, Any]) -> Any:
        """What the client's system holds now, through the doorway."""
        ...

    def keep(self, name: str, data: bytes) -> KeptRef:
        """Store bytes for this task and return their reference, written whole before it returns.

        At most MAX_KEPT_BYTES. The same bytes kept twice are stored once.
        """
        ...

    def scratch(self) -> str:
        """An empty folder of this attempt's own, for a file too large to hold in memory; removed after it."""
        ...

    def keep_file(self, name: str, file: str) -> KeptRef:
        """Keep a file the step wrote in its ``scratch()`` folder, by its name there, and return its reference.

        The bytes never cross the pipe. At most MAX_KEPT_BYTES, refused by its size before it is read.
        """
        ...

    def kept(self, ref: KeptRef) -> bytes:
        """The bytes of a reference this task kept. Refused for another task's reference, or bytes that changed.

        Not a source read: it adds nothing to the step's fingerprints (the sha256 already fixes the bytes).
        """
        ...

    def should_pause(self) -> bool:
        """True when the runner is releasing: return promptly. May raise StopRequested."""
        ...

    def now(self) -> float: ...


class Plugin(Protocol):
    """A kind's plugin.py: two module-level functions."""

    def run_step(self, step_id: str, ctx: Ctx) -> Outcome: ...

    def check_step(self, step_id: str, ctx: Ctx, result: Any) -> CheckVerdict: ...
