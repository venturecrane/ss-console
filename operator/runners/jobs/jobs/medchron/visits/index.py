"""The index request: one per section code cannot date, on the mechanical tier.

A run of pages with no dated heading (ahead of a file's first one, or a new
document a page title starts after a dated note) is a section no date keys
(``sections.FileCut.undated``). ``visit_cut`` sends each such section once
(the count is code's: one per undated section, ``Cut.undated_sections``), as
text with its page marks, and asks for the row shape of the page finder's
index (``smokeball_connector.page_finder_prompts.INDEX_SCHEMA``: per page, the
sections that start on it with heading, document type, date and provider),
worded in ``prompts/visit-index-system.md``. The date of the first section
that states one is the answer; ``cut`` accepts it only when a heading or
service line of the section prints it (``cut._printed``), else the pages stay
residual and the writer reads them in a window as before.

Every answer goes through ``stages/saved_answers.ask``: saved by sha256 of
(system, model, user) under ``runs/<unit>/visit_answers/``, so a resume, and
the re-cut inside ``map`` (which rebuilds the cut from ``visits.json``), pay
for nothing twice.

A request refused, or cut off at its output limit, after its attempts raises
``saved_answers.Refused``/``CutOff``; ``visit_cut`` exits 75 (failed,
resumable: every saved answer is kept). A reply that never parses as the
JSON asked for (``Invalid``) is no date: the section stays residual.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ... import llm
from ...stages import saved_answers as SA
from .. import prompts
from . import signals as S
from .packets import render
from .sections import Section

STAGE = "visit_cut"
TIER = "mechanical"
DIR = "visit_answers"
KIND = "index"
PROMPT = "visit-index-system"
MAX_TOKENS = 4_000
RETRY_MAX_TOKENS = 12_000
#: The page finder's index row (``page_finder_prompts._SECTION_FIELDS``).
SECTION_FIELDS = ("heading", "document_type", "date", "provider")
#: What ends visit_cut with 75: the request refused or cut off after its attempts.
FAILED = (SA.Refused, SA.CutOff)


def user_text(sec: Section) -> str:
    return render(sec)


def valid(answer: Any, _attempt: int = 1) -> dict[str, Any] | None:
    """The answer when it has the index's shape (a ``pages`` list), else None."""
    return answer if isinstance(answer, dict) and isinstance(answer.get("pages"), list) else None


def date_of(answer: Any) -> str | None:
    """The first section date the answer states, pages in order, as ISO."""
    if valid(answer) is None:
        return None
    rows = [p for p in answer["pages"] if isinstance(p, dict)]

    def order(p: dict[str, Any]) -> int:
        n = p.get("page")
        return n if isinstance(n, int) else 1 << 30

    for page in sorted(rows, key=order):
        for sec in page.get("sections") or []:
            if isinstance(sec, dict):
                got = S.dates_in(str(sec.get("date") or ""))
                if got:
                    return got[0]
    return None


class Indexer:
    """``cut``'s ``index`` callback for one unit: asks (or reuses) the request
    for each section and remembers each answer by section id (``answers``), which
    ``visits.json`` keeps so the re-cut rebuilds the same cut at $0."""

    def __init__(self, sr: Any, run_dir: Path) -> None:
        self.sr = sr
        self.cache = Path(run_dir) / DIR
        self.system = prompts.raw(PROMPT)
        self.model = llm.model_for(sr.cfg, TIER)
        self.answers: dict[str, str | None] = {}
        self.asked = 0

    def __call__(self, sec: Section) -> str | None:
        self.asked += 1
        try:
            got = SA.ask(
                self.sr.doorway,
                self.system,
                self.model,
                user_text(sec),
                self.cache,
                stage=STAGE,
                kind=KIND,
                key=sec.sid,
                validate=valid,
                max_tokens=MAX_TOKENS,
                retry_max_tokens=RETRY_MAX_TOKENS,
                log=self.sr.log,
            )
        except SA.Invalid:
            got = None
        date = date_of(got)
        self.answers[sec.sid] = date
        return date


def replay(answers: dict[str, Any]) -> Callable[[Section], str | None]:
    """The callback that gives back the answers ``visit_cut`` recorded ($0)."""
    return lambda sec: (answers or {}).get(sec.sid) or None
