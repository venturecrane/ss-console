"""A quote missed on a page the lead's own read laid, passed to the checking agent only where it reads it (2026-12-22).

``row_tools read`` with no prepare lays a fetched page's raw text layer (fetched_pages ``lay``, marked
:data:`~workrunner_adapters.fetched_pages.BY_READ`). A quote the lead cites that is not on such a page is refused
(result_cites ``quote_not_on_page``), as it always was, unless something else will judge the statement: a layer over
a scan, a word broken at a line and a quote across two pages all miss there with the quote right. :func:`passed`
turns that refusal into the note ``quote_unchecked``, and passes the claim on as the checker's lead page, only when
the checking agent is this workspace's read (check_questions ``mode`` is ``agent``) AND the claim's value sits in a
sentence of a filed Word file the checker asks (facts_sections ``statements``, placed as the checker places them:
verify_statements ``place``). Else, an answer with no files, a fact only in a filed PDF or sheet, or a workspace
with the read off, the refusal stands: no result is weaker than before the page was laid.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: The refusal this module may pass on, and the note it becomes (result_cites ``UNCHECKED``).
MISS = "quote_not_on_page"


def _asked(ctx: Any, item: dict[str, Any]) -> bool:
    """Whether a sentence of a filed Word file the checker asks holds this claim's or bill's value."""
    from workrunner_adapters import facts_sections
    from workrunner_adapters import verify_statements as vs
    from workrunner_adapters.result_drafts import word

    return any(vs.place(st, [item]) for f in ctx.files if word(f.name) for st in facts_sections.statements(ctx, f))


def passed(home: Path, row: dict[str, Any], result: dict[str, Any], files: list[Any], saved: Any,
           findings: list[dict[str, Any]], good: dict[str, list[Any]], notes: list[dict[str, Any]],
           ) -> tuple[list[dict[str, Any]], dict[str, list[Any]], list[dict[str, Any]]]:  # fmt: skip
    """(findings, the cited items that passed by key, notes), with each lone :data:`MISS` on a page the lead's read
    laid passed to the checker as a note where it reads the statement (module doc)."""
    from workrunner_adapters import fetched_pages
    from workrunner_adapters.result_check import CITED
    from workrunner_adapters.result_cites import UNCHECKED

    by_item: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for f in findings:
        for _key, kind, _value in CITED:
            if type(f.get(kind)) is int:
                by_item.setdefault((kind, f[kind]), []).append(f)
    lone = [
        (kind, i, fs[0]) for (kind, i), fs in by_item.items()
        if len(fs) == 1 and fs[0]["code"] == MISS
        and saved.laid.get((fs[0].get("file"), fs[0].get("page"))) == fetched_pages.BY_READ
    ]  # fmt: skip
    if not lone or not _agent_reads():
        return findings, good, notes
    from workrunner_adapters import facts_question
    from workrunner_adapters.check_questions import Ctx

    ctx = Ctx(home, row, result, files, saved, good, {})
    try:
        for kind, i, f in lone:
            key = next(k for k, kd, _v in CITED if kd == kind)
            item = (result.get(key) or [])[i]
            if isinstance(item, dict) and _asked(ctx, item):
                findings = [x for x in findings if x is not f]
                notes = [*notes, {"code": UNCHECKED, kind: i, "file": f["file"], "page": f["page"]}]
                good = {**good, key: [*good.get(key, []), item]}
    finally:
        facts_question.close(ctx)
    return findings, good, notes


def _agent_reads() -> bool:
    try:
        from workrunner_adapters import check_questions

        return check_questions.mode() == check_questions.AGENT
    except Exception:  # noqa: BLE001 - a switch that cannot be read is off here: the refusal stands, as before
        return False


__all__ = ["MISS", "passed"]
