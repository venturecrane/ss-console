"""One agent run of the visit-facts method, as its steps make it: its input kept, its answer read, run once
more when it left none. $0 itself.

Every run of the method reads one kept input file under ``inputs/`` and writes one JSON file. A run that left
no usable answer (no file, not JSON, or not the shape asked for) is run ONCE more under ``<key>:again``, a new
paid run inside the job's cap that replays once settled, as a read batch is; when that one too leaves none,
the step goes to help naming the run (``Failed``), unless the run only proposes (the reviser, the gap run):
then two empty answers are no answer, ``None``, listed in ``empty``. A run that failed otherwise (time,
budget, its own exit) is not run again. The fact runs of the old route are asked through ``ask``: the ported fact list and page
check call it with the request's text, a validator and a key, as the old route's model calls were made.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from packs.law_ca.chronology import common, direct as DR
from document_deliverables.runs.api import Ctx, NeedHelp

#: Reads an answer: the shape code uses, or None when it is not that shape.
Valid = Callable[[Any, int], Any]


class Failed(Exception):
    """A run left no usable answer, twice, or failed outright: the step goes to help with ``work_failed``."""

    def __init__(self, key: str, why: str) -> None:
        super().__init__(f"{key}: {why}")
        self.key, self.why = key, why

    def help(self) -> NeedHelp:
        """The step's stop on it: after a clearance this answer is asked anew, the step's others replay."""
        return NeedHelp("work_failed", tried=f"{self.key}: {self.why}", stopped_on=self.key)


class Unread(Failed):
    """The run was answered both times, and neither answer could be read: asking again is no help, another way of
    reading the same pages may be. Never raised for a run the model did not answer."""


class Runs:
    """The runs one step makes: what they spent, how many ran again. On a job planned on direct calls
    (``direct.py``), a run whose inputs are kept texts and page pictures is one model call; any other stays an
    agent session."""

    def __init__(self, ctx: Ctx, version: str, direct: bool = False, batch: tuple[str, ...] = ()) -> None:
        self.ctx, self.version = ctx, version
        self.direct, self.batch = direct, frozenset(batch)
        self.spent = 0
        self.again: list[str] = []
        #: The runs that left no usable answer twice and only propose, so the step went on without them.
        self.empty: list[str] = []
        #: Each kept input text by its sha256 (a direct call carries it in its message), each direct request
        #: by its key, and the reply text it was answered with (a follow-up turn quotes it).
        self.texts: dict[str, str] = {}
        self.requests: dict[str, dict[str, Any]] = {}
        self.said: dict[str, str] = {}

    @classmethod
    def of(cls, ctx: Ctx, planned: dict[str, Any]) -> Runs:
        """The step's runs, on the route its job was planned on (``pages``' ``calls``) when the workspace can
        still make it; a job planned on agent sessions keeps them, so its settled runs replay."""
        if planned.get("calls") != DR.DIRECT:
            return cls(ctx, planned["briefs"])
        can = DR.route(ctx)
        return cls(ctx, planned["briefs"], direct=can["direct"], batch=tuple(can["batch"]))

    def run(
        self,
        key: str,
        brief: str,
        reads: list[Any],
        answer: str,
        ceiling: int,
        timeout_s: int = common.READ_TIMEOUT_S,
        valid: Valid | None = None,
        proposes: bool = False,
        cache_inputs: bool = False,
    ) -> Any:
        """The run's answer as ``valid`` reads it (the JSON itself without one); ``Failed`` when two runs left
        none (``None`` for a run that only `proposes`), or the first failed outright. ``cache_inputs``: a direct
        call marks its inputs for the cache (a follow-up turn reads the same pages again)."""
        if (
            self.direct
            and (asked := DR.request(self.ctx, key, brief, reads, answer, self.texts, cache_inputs)) is not None
        ):
            return self.call(key, asked, answer, valid, proposes)
        for n, k in enumerate((key, f"{key}:again")):
            reply = self.ctx.work(k, brief, reads=reads, timeout_s=timeout_s, max_cost_micros=ceiling)
            self.spent += common.usage(reply)
            if not reply.get("ok") and reply.get("error_code") != "no_output":
                raise Failed(k, str(reply.get("error_code") or "failed"))
            data = common.json_out(self.ctx, reply, answer)
            got = data if valid is None or data is None else valid(data, n)
            if got is not None:
                return got
            if n == 0:
                self.again.append(key)
        if proposes:
            self.empty.append(key)
            return None
        raise Unread(key, f"no usable {answer}, twice")

    def call(self, key: str, asked: dict[str, Any], answer: str, valid: Valid | None, proposes: bool) -> Any:
        """One direct call's answer, as ``run`` reads a session's: asked once more (``:again``) when it left no
        usable answer, with the larger token cap when it was cut off."""
        self.requests[key] = asked
        silent = ""
        for n, k in enumerate((key, f"{key}:again")):
            reply = self.ctx.model(k, asked)
            self.spent += max(int(reply.cost_micros), 0)
            data, cut = DR.answer_of(reply.content)
            got = data if valid is None or data is None else valid(data, n)
            if got is not None:
                self.said[key] = str(reply.content.get("text") or "")
                return got
            if n == 0 and key not in self.again:  # a step may read a prefetched call twice: counted once
                self.again.append(key)
            if cut:
                asked = {**asked, "max_tokens": DR.RETRY_MAX_TOKENS}
            silent = silent or str(reply.content.get("error") or "")
        if proposes:
            if key not in self.empty:
                self.empty.append(key)
            return None
        if silent:
            raise Failed(key, f"no usable {answer}, twice (the model did not answer: {silent})")
        raise Unread(key, f"no usable {answer}, twice")

    def follow(self, key: str, first: str, task: str, answer: str, valid: Valid | None = None,
               proposes: bool = False) -> Any:  # fmt: skip
        """A second task on the inputs the direct call ``first`` read: its pages a cached prefix, not read again."""
        asked = DR.follow_up(self.requests[first], self.said[first], task)
        return self.call(key, asked, answer, valid, proposes)

    def prefetch(self, asks: list[tuple[str, dict[str, Any]]]) -> None:
        """Ask a round's direct calls at once when the firm batches their stage (half price): each later call with
        the same key and request replays its answer free. Anything else is asked as the step reaches it."""
        if self.direct:
            DR.prefetch(self.ctx, list(asks), self.batch)

    def batches(self, stage: str) -> bool:
        """Whether this step's calls of ``stage`` (the firm's name for it) are asked as one half-price round."""
        return self.direct and stage in self.batch

    def asked(self, key: str, brief: str, reads: list[Any], answer: str, cache_inputs: bool = False) -> list[tuple[str, dict[str, Any]]]:  # fmt: skip
        """``[(key, request)]`` for ``prefetch``: the direct call ``run`` would make, or nothing."""
        got = DR.request(self.ctx, key, brief, reads, answer, self.texts, cache_inputs) if self.direct else None
        return [] if got is None else [(key, got)]

    def text_input(self, name: str, text: str) -> dict[str, Any]:
        """A text kept as a run's input file, by reference (and held, so a direct call can carry it)."""
        ref = common.ref(dict(self.ctx.keep(name, text.encode("utf-8"))), name)
        self.texts[ref["sha256"]] = text
        return ref

    def asker(self, prefix: str, name: str, brief: str, answer: str, ceiling: int) -> Callable[[str, Valid, str], Any]:
        """``ask(text, validate, key)`` as the ported fact list and page check call it: the request kept as
        ``inputs/<name>``, the run keyed ``<prefix>:<key>``."""

        def ask(text: str, validate: Valid, key: str) -> Any:
            return self.run(f"{prefix}:{key}", brief, [self.text_input(name, text)], answer, ceiling, valid=validate)

        return ask
