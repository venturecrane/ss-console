"""What ``visit_cut``'s labeller will spend before it runs, $0.

WHY (2026-12-04). ``visit_cut`` labels every record page no saved answer
already labels (``index.Indexer``), and on a redo of a job written before the
visit-first form that is every record page. The stage is not a paid dag
stage (a $0 rehearsal still cuts), so it asks the paid stages' check itself
(``StageRun.before_paid``, ``visit_cut.check_labelling``) about this
projection before its first labelling request, and ``redo_plan`` adds it to
a redo's total.

THE PROJECTION. The cut is run in memory with ``Pending`` as its labeller: a
batch whose answer is saved under the run's ``visit_answers/`` gives its saved
rows (the stage reuses them for nothing); every other batch is counted as one
request the stage will make, and labels nothing. Each counted request is
priced as ``visits measure`` prices the labeller (``tokens``): its characters
plus the system prompt in, every page at the densest answer out.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import index as IX, labels as L

#: Characters per token for the labeller's input (``visits measure``).
CHARS_PER_TOKEN = 4


class Pending(IX.Saved):
    """``index.Saved``, counting each batch with no saved answer of its own:
    the requests ``visit_cut`` will pay for."""

    def __init__(self, run_dir: Path, model: str, dob: str | None = None) -> None:
        super().__init__(run_dir, model, dob)
        self.due_requests = 0
        self.due_pages = 0
        self.due_chars = 0

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        from ...stages import saved_answers as SA

        user = L.render(f, batch)
        if SA.saved_path(self.cache, IX.KIND, self.system, self.model, user).is_file():
            return super().answers(f, batch)
        self.due_requests += 1
        self.due_pages += len(batch)
        self.due_chars += len(user)
        return {}


def tokens(requests: int, pages: int, chars: int) -> tuple[int, int]:
    """(input tokens, output tokens) of `requests` labelling requests."""
    from .. import prompts

    system = len(prompts.raw(IX.PROMPT))
    return int((chars + requests * system) / CHARS_PER_TOKEN), pages * L.answer_tokens()


def usd(requests: int, pages: int, chars: int, cfg: Any, pricing: Any) -> float:
    """The labeller's projected dollars for these requests, at the mechanical tier's rate."""
    from ... import llm

    tin, out = tokens(requests, pages, chars)
    return float(pricing.price_row({"model": llm.model_for(cfg, IX.TIER), "in": tin, "out": out}))


@dataclass
class Due:
    pages: int
    requests: int
    usd: float
    chars: int = 0

    def priced(self, cfg: Any) -> Callable[[Any], float]:
        """These requests' dollars at a rate card given later (``StageRun.before_paid``)."""
        return lambda pricing: usd(self.requests, self.pages, self.chars, cfg, pricing)

    def line(self) -> str:
        return (f"labeller projected ${self.usd:.2f}: {self.pages} record pages in {self.requests} requests "
                "with no saved answer")  # fmt: skip


def due(
    files: list[dict[str, Any]],
    cfg: Any,
    run_dir: Path,
    pricing: Any,
    read: Callable[[dict[str, Any]], str] | None = None,
    dob: str | None = None,
    price: bool = True,
) -> Due:
    """The labelling ``visit_cut`` will pay for on these files, priced (with
    `price`; else ``usd`` is 0.0 and ``priced`` prices it). Raises the cut's
    ``PartitionError`` (the stage would refuse, $0)."""
    from ... import llm
    from .cut import cut

    lab = Pending(Path(run_dir), llm.model_for(cfg, IX.TIER), dob)
    cut(files, cfg, read, labels=lab)
    dollars = usd(lab.due_requests, lab.due_pages, lab.due_chars, cfg, pricing) if price else 0.0
    return Due(lab.due_pages, lab.due_requests, dollars, lab.due_chars)


__all__ = ["CHARS_PER_TOKEN", "Pending", "Due", "tokens", "usd", "due"]
