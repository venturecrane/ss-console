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

from packs.law_ca.chronology import common
from workrunner.api import Ctx

#: Reads an answer: the shape code uses, or None when it is not that shape.
Valid = Callable[[Any, int], Any]


class Failed(Exception):
    """A run left no usable answer, twice, or failed outright: the step goes to help with ``work_failed``."""

    def __init__(self, key: str, why: str) -> None:
        super().__init__(f"{key}: {why}")
        self.key, self.why = key, why


class Runs:
    """The runs one step makes: what they spent, how many ran again."""

    def __init__(self, ctx: Ctx, version: str) -> None:
        self.ctx, self.version = ctx, version
        self.spent = 0
        self.again: list[str] = []
        #: The runs that left no usable answer twice and only propose, so the step went on without them.
        self.empty: list[str] = []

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
    ) -> Any:
        """The run's answer as ``valid`` reads it (the JSON itself without one); ``Failed`` when two runs left
        none (``None`` for a run that only `proposes`), or the first failed outright."""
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
        raise Failed(key, f"no usable {answer}, twice")

    def text_input(self, name: str, text: str) -> dict[str, Any]:
        """A text kept as a run's input file, by reference."""
        return common.ref(dict(self.ctx.keep(name, text.encode("utf-8"))), name)

    def asker(self, prefix: str, name: str, brief: str, answer: str, ceiling: int) -> Callable[[str, Valid, str], Any]:
        """``ask(text, validate, key)`` as the ported fact list and page check call it: the request kept as
        ``inputs/<name>``, the run keyed ``<prefix>:<key>``."""

        def ask(text: str, validate: Valid, key: str) -> Any:
            return self.run(f"{prefix}:{key}", brief, [self.text_input(name, text)], answer, ceiling, valid=validate)

        return ask
