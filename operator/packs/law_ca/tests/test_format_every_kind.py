"""The formatting check is every drafting kind's, with roles read from each kind's own examples (2026-12-09).

Responses were the first returned for spacing and underlining; every kind builds its Word files the same way,
so a propounded set, a memo, an outline and a brief are checked the same way: each paragraph's role from its
own pattern and style (a numbered request heading and its text, a heading by level, a heading in capitals,
the body), never a kind's own list. Every Word file here is invented, built from its parts with the
standard library.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.documents import format_check, job
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_document_job import Ctx
from packs.law_ca.tests.test_format_check import _unwritable
from workrunner.core.registry import load_plugin

KINDS = Path(__file__).resolve().parents[1] / "kinds"
UNDER = '<w:rPr><w:u w:val="single"/></w:rPr>'
DOUBLE = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'
SINGLE = "<w:pPr/>"
H1 = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
GUID = "1f2e3d4c-5b6a-4789-a0b1-c2d3e4f5a6b7"


def _set(*, spaced: str, heading: str, head: str = "SPECIAL INTERROGATORY", n: int = 4) -> bytes:
    """A propounded set: title, definitions, numbered requests and their text, the dated line."""
    body = rs.para(rs.run("PLAINTIFF'S SPECIAL INTERROGATORIES TO DEFENDANT, SET ONE", heading), p_pr=SINGLE)
    body += rs.para(rs.run("DEFINITIONS", heading), p_pr=spaced)
    body += rs.para(rs.run('"INCIDENT" means the collision described in the complaint.'), p_pr=spaced)
    body += rs.para(rs.run('"YOU" means the responding party.'), p_pr=spaced)
    for i in range(1, n + 1):
        body += rs.para(rs.run(f"{head} NO. {i}:", heading), p_pr=spaced)
        body += rs.para(rs.run(f"State every fact about item {i} of the INCIDENT."), p_pr=spaced)
    return rs.docx(body + rs.para(rs.run("DATED: December 1, 2026"), p_pr=SINGLE))


def _memo(*, spaced: str, heading: str, quote: bool = False) -> bytes:
    """A memo: its address lines, headings in the Heading 1 style, the body (and a single spaced quote)."""
    body = rs.para(rs.run("TO: Jane Roe"), p_pr=SINGLE) + rs.para(rs.run("FROM: Lee Park"), p_pr=SINGLE)
    for title in ("Question Presented", "Short Answer", "Discussion"):
        body += rs.para(rs.run(title, heading), p_pr=H1)
        for k in range(3):
            body += rs.para(rs.run(f"{title} body sentence {k}, as the file shows it."), p_pr=spaced)
    if quote:
        body += rs.para(rs.run("A quoted passage from the record, set apart."), p_pr=SINGLE)
    return rs.docx(body)


SET_EXAMPLE = _set(spaced=DOUBLE, heading=UNDER)
SET_FRAME_DRAFT = _set(spaced=SINGLE, heading="", n=6)  # as a draft on the frame base, in the default style
SET_KEPT = _set(spaced=DOUBLE, heading=UNDER, n=6)
MEMO_EXAMPLE = _memo(spaced=DOUBLE, heading=UNDER)
MEMO_FRAME_DRAFT = _memo(spaced=SINGLE, heading="")
MEMO_KEPT = _memo(spaced=DOUBLE, heading=UNDER, quote=True)


def _roles(found: list[dict[str, Any]]) -> set[str]:
    return {f["say"].split(" at " if " at " in f["say"] else " under ")[0].removeprefix("The ") for f in found}


def test_a_propounded_set_formatted_as_the_frame_base_fails_and_one_like_its_example_passes() -> None:
    firm = format_check.firm_uses([SET_EXAMPLE])
    found = format_check.findings("SROG Set One.docx", SET_FRAME_DRAFT, firm)
    assert _roles(found) >= {"request headings", "request text", "headings in capitals", "body paragraphs"}
    assert all(f["code"] == format_check.CODE for f in found)
    assert format_check.findings("SROG Set One.docx", SET_KEPT, firm) == []


def test_a_numbered_heading_of_any_set_is_a_request_heading() -> None:
    example = _set(spaced=DOUBLE, heading=UNDER, head="DEMAND FOR IDENTIFICATION")
    draft = _set(spaced=DOUBLE, heading="", head="DEMAND FOR IDENTIFICATION")
    found = format_check.findings("D.docx", draft, format_check.firm_uses([example]))
    assert "request headings" in _roles(found)
    assert "DEMAND FOR IDENTIFICATION NO. 1" in " ".join(f["say"] for f in found)


def test_a_memo_formatted_as_the_frame_base_fails_by_heading_level_and_body() -> None:
    found = format_check.findings("Memo.docx", MEMO_FRAME_DRAFT, format_check.firm_uses([MEMO_EXAMPLE]))
    assert _roles(found) == {"level 1 headings", "body paragraphs"}


def test_a_memo_like_its_example_passes_with_a_single_spaced_quote_among_its_body() -> None:
    assert format_check.findings("Memo.docx", MEMO_KEPT, format_check.firm_uses([MEMO_EXAMPLE])) == []


def test_memo_examples_split_evenly_on_their_body_are_settled_by_the_rule_for_every_kind(tmp_path: Path) -> None:
    """No role is left unchecked and none is held: an even split is settled by format_tie's rule in every kind."""
    split = format_check.firm_uses([MEMO_EXAMPLE, _memo(spaced=SINGLE, heading=UNDER)])
    assert not split.unsettled and (format_check.BODY, format_check.SPACING) in split.settled
    ctx = _Library(runs={}, tmp=tmp_path)
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "a.docx").write_bytes(MEMO_EXAMPLE)
    (tmp_path / "examples" / "b.docx").write_bytes(_memo(spaced=SINGLE, heading=UNDER))
    done = _memo_job().run_step("library", ctx)
    assert isinstance(done, job.Done) and ctx.brief_of == {}
    assert any(d[0] == format_check.BODY for d in done.result["format_decided"])


class _Library(Ctx):
    def read(self, target: str, query: dict[str, Any]) -> Any:
        return {"base": 1, "examples": 2} if target == "library" else super().read(target, query)


# -- every kind's job: the check, the brief and the id check are the general job's ----------------------------


def _memo_job() -> job.Job:
    return load_plugin(KINDS / "legal_memo" / "plugin.py", "_format_every_kind_memo").JOB


def _memo_ctx(tmp: Path, first: bytes, again: bytes) -> Ctx:
    (tmp / "examples").mkdir()
    (tmp / "examples" / "examples-1 Memo on coverage.docx").write_bytes(MEMO_EXAMPLE)
    listed = {"documents": [{"file": "Memo.docx"}]}
    clean = {"check.json": {"documents": [{"file": "Memo.docx", "requests": [], "document_findings": []}]}}
    runs = {
        "draft": {"Memo.docx": first, "result.json": listed},
        "check": clean,
        "redraft": {"Memo.docx": again, "result.json": listed},
        "recheck": clean,
        "holdfix": {"Memo.docx": again, "result.json": listed},
    }
    return Ctx(runs=runs, tmp=tmp)


def _through(ctx: Ctx) -> Any:
    j = _memo_job()
    ctx.results["draft"] = j.run_step("draft", ctx).result
    return j.run_step("check", ctx)


def test_a_memo_draft_unlike_its_example_is_given_the_firms_formatting_by_code_and_filed(tmp_path: Path) -> None:
    ctx = _memo_ctx(tmp_path, MEMO_FRAME_DRAFT, MEMO_KEPT)
    checked = _through(ctx)
    assert isinstance(checked, job.Done) and "redraft" not in ctx.brief_of
    (filed,) = checked.result["documents"]
    firm = format_check.firm_uses([MEMO_EXAMPLE])
    assert format_check.findings("Memo.docx", ctx.kept(filed), firm) == []
    assert "examples-1 Memo on coverage.docx" in ctx.brief_of["draft"]
    assert "examples-1 Memo on coverage.docx" in ctx.brief_of["check"]
    assert "pPr" in ctx.brief_of["draft"]


def test_a_memo_draft_code_cannot_format_goes_back_and_is_filed_once_like_it(tmp_path: Path) -> None:
    ctx = _memo_ctx(tmp_path, _unwritable(MEMO_FRAME_DRAFT), MEMO_KEPT)
    assert isinstance(_through(ctx), job.Done)
    assert "level 1 headings" in ctx.brief_of["redraft"]


def test_a_memo_draft_still_unlike_its_example_is_held_with_nothing_filed(tmp_path: Path) -> None:
    ctx = _memo_ctx(tmp_path, _unwritable(MEMO_FRAME_DRAFT), _unwritable(MEMO_FRAME_DRAFT))
    checked = _through(ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == format_check.CODE and ctx.effects == []


def test_the_internal_id_check_is_every_kinds(tmp_path: Path) -> None:
    with_id = rs.docx(rs.para(rs.run(f"See {GUID} Police Report.pdf."), p_pr=DOUBLE))
    ctx = _memo_ctx(tmp_path, with_id, with_id)
    checked = _through(ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "internal_id_in_text" and ctx.effects == []
