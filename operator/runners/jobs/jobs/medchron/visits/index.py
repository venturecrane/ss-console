"""The labeller: every record page's dates, facility and document start, read on the mechanical tier.

``visit_cut`` cuts with ``labels=Indexer(...)``: for each file, its record
pages (billing and non-record pages left out) go out in requests of
``labels.BATCH`` consecutive pages, as text with their page marks, worded in
``prompts/visit-label-system.md``. The answer per page (``labels``) states the
dates printed with the role of each, the facility, whether a document starts
there and a stay's admit and discharge dates; code accepts a date only by the
rules in ``labels`` and the cut decides each page from it (``sections``).

Every answer goes through ``stages/saved_answers.ask``: saved by sha256 of
(system, model, user) under ``runs/<unit>/visit_answers/``, so a resume pays
nothing twice. The accepted labels are recorded in ``visits.json``
(``page_labels``) and given back at $0 (``labels.Replay``) by ``map``'s re-cut.

A request refused, or cut off at its output limit, after its attempts raises
``saved_answers.Refused``/``CutOff``; ``visit_cut`` exits 75 (failed,
resumable: every saved answer is kept). A reply that never parses as the
JSON asked for (``Invalid``) labels nothing: those pages are cut by their
own opening lines and page titles alone.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ... import llm
from ...stages import saved_answers as SA
from .. import prompts
from .. import windows as WN
from . import labels as L

STAGE = "visit_cut"
TIER = "mechanical"
DIR = "visit_answers"
KIND = "label"
PROMPT = "visit-label-system"
MAX_TOKENS = 8_000
RETRY_MAX_TOKENS = 16_000
#: What ends visit_cut with 75: the request refused or cut off after its attempts.
FAILED = (SA.Refused, SA.CutOff)


def valid(answer: Any, _attempt: int = 1) -> dict[str, Any] | None:
    """The answer when it has the label shape (a ``pages`` list), else None."""
    return answer if isinstance(answer, dict) and isinstance(answer.get("pages"), list) else None


class Indexer(L.Labeller):
    """The model labeller for one unit."""

    def __init__(self, sr: Any, run_dir: Path, dob: str | None = None) -> None:
        super().__init__(dob)
        self.sr = sr
        self.cache = Path(run_dir) / DIR
        self.system = prompts.raw(PROMPT)
        self.model = llm.model_for(sr.cfg, TIER)

    def answers(self, f: dict[str, Any], batch: list[WN.Page]) -> dict[int, dict[str, Any]]:
        try:
            got = SA.ask(
                self.sr.doorway,
                self.system,
                self.model,
                L.render(f, batch),
                self.cache,
                stage=STAGE,
                kind=KIND,
                key=f"{f['id']}:{batch[0].number}-{batch[-1].number}",
                validate=valid,
                max_tokens=MAX_TOKENS,
                retry_max_tokens=RETRY_MAX_TOKENS,
                log=self.sr.log,
            )
        except SA.Invalid:
            return {}
        return L.rows_by_page(got)


class Saved(L.Labeller):
    """The answers already saved under ``visit_answers/`` for these exact
    requests, read without asking ($0; a request with none labels nothing)."""

    def __init__(self, run_dir: Path, model: str, dob: str | None = None) -> None:
        super().__init__(dob)
        self.cache = Path(run_dir) / DIR
        self.system = prompts.raw(PROMPT)
        self.model = model
        self.found = 0

    def answers(self, f: dict[str, Any], batch: list[WN.Page]) -> dict[int, dict[str, Any]]:
        user = L.render(f, batch)
        path = SA.saved_path(self.cache, KIND, self.system, self.model, user)
        try:
            saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError):
            saved = None
        if not isinstance(saved, dict) or saved.get("stop_reason") in ("refusal", "max_tokens"):
            return {}
        got = valid(SA.parse_json(str(saved.get("text") or "")))
        if got is None:
            return {}
        self.found += 1
        return L.rows_by_page(got)
