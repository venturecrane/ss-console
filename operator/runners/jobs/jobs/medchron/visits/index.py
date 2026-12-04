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

A request cut off at its output limit after its attempts is split in half and
each half asked on its own, down to one page. A request refused after its
attempts, or one page still cut off, raises ``saved_answers.Refused``/
``CutOff``; ``visit_cut`` exits 75 (failed, resumable: every saved answer is
kept). Each reply's output tokens per page are logged. A reply that never parses as the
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
        self.splits = 0

    def answers(self, f: dict[str, Any], batch: list[WN.Page]) -> dict[int, dict[str, Any]]:
        """The rows of one batch. A batch cut off at its larger cap is split in
        half and each half asked on its own (its own saved answer, keyed by its
        own text), down to one page; only one page still cut off raises."""
        key = f"{f['id']}:{batch[0].number}-{batch[-1].number}"
        try:
            if len(batch) > 1 and self._cut_off_before(L.render(f, batch)):
                raise SA.CutOff(KIND, key, 0, "on an earlier run")  # a resume never pays for it again
            got = SA.ask(
                self.sr.doorway,
                self.system,
                self.model,
                L.render(f, batch),
                self.cache,
                stage=STAGE,
                kind=KIND,
                key=key,
                validate=valid,
                max_tokens=MAX_TOKENS,
                retry_max_tokens=RETRY_MAX_TOKENS,
                log=self.sr.log,
                on_reply=lambda r: self._tokens(key, len(batch), r),
            )
        except SA.Invalid:
            return {}
        except SA.CutOff:
            if len(batch) == 1:
                raise
            half = len(batch) // 2
            self.splits += 1
            self.sr.log(f"  {STAGE} {KIND} {key}: cut off at {RETRY_MAX_TOKENS} tokens; asking its halves")
            return {**self.answers(f, batch[:half]), **self.answers(f, batch[half:])}
        return L.rows_by_page(got)

    def _cut_off_before(self, user: str) -> bool:
        """This request's saved answer was cut off at the larger cap after its attempts."""
        path = SA.saved_path(self.cache, KIND, self.system, self.model, user)
        try:
            saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError):
            return False
        return (
            isinstance(saved, dict)
            and saved.get("stop_reason") == "max_tokens"
            and int(saved.get("attempt") or 0) >= SA.ATTEMPTS
        )

    def _tokens(self, key: str, pages: int, reply: Any) -> None:
        out = getattr(getattr(reply, "usage", None), "output_tokens", None)
        if isinstance(out, int):
            stop = getattr(reply, "stop_reason", None)
            self.sr.log(f"  {STAGE} {KIND} {key}: {out} output tokens, {out // max(pages, 1)} a page ({stop})")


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
        """One batch's saved rows; a batch with no usable answer of its own (cut
        off, or never saved whole) is read from its halves, split exactly as
        ``Indexer.answers`` splits it, down to one page."""
        user = L.render(f, batch)
        path = SA.saved_path(self.cache, KIND, self.system, self.model, user)
        try:
            saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError):
            saved = None
        if isinstance(saved, dict) and saved.get("stop_reason") == "refusal":
            return {}
        if not isinstance(saved, dict) or saved.get("stop_reason") == "max_tokens":
            if len(batch) == 1:
                return {}
            half = len(batch) // 2
            return {**self.answers(f, batch[:half]), **self.answers(f, batch[half:])}
        got = valid(SA.parse_json(str(saved.get("text") or "")))
        if got is None:
            return {}
        self.found += 1
        return L.rows_by_page(got)
