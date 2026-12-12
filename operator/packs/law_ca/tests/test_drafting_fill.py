"""Code types what is already written (documents/fill.py, 2026-12-11): a drafter writes a mark, code copies the
served request or the firm's own paragraph into it, verbatim, before any check reads the document. Every value
is invented; no model is called."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca import wordxml
from packs.law_ca.discovery import briefs as discovery_briefs
from packs.law_ca.documents import code_checks, fill, job, prepared
from packs.law_ca.tests.test_drafting_prepared import MatterCtx
from packs.law_ca.tests.test_document_job import KINDS, _through
from packs.law_ca.tests.test_propounded_set import _docx

#: A served set that continues an earlier set's numbering (Set Two from 26): a variation the fill was not
#: built from, with a request that wraps over lines and carries punctuation the drafter might "fix".
SERVED = (
    "SPECIAL INTERROGATORIES, SET TWO\nSPECIAL INTERROGATORY NO. 26:\nIdentify every person who repaired the\n"
    "awning's  frame (including subcontractors).\nSPECIAL INTERROGATORY NO. 27:\nState the date—if any—the frame\n"
    "was last inspected.\n"
)
MATTER = {"Rogs Set Two.pdf": [SERVED]}
RESPONSES = job.Spec(
    draft_brief=lambda **_: "draft",
    check_brief=lambda **_: "check",
    checker_codes=("rule_broken",),
    need_codes=("example_needed",),
    numbered=True,
    exhibits=False,
)
LISTED = {
    "file": "Responses.docx",
    "requests": ["26", "27"],
    "served": {"file": "Rogs Set Two.pdf", "pages": [1]},
    "cites": [{"part": "26", "file": "Rogs Set Two.pdf", "pages": [1]}],
}
OK = {
    "documents": [
        {"file": "Responses.docx", "requests": [{"request": "26", "verdict": "ok"}, {"request": "27", "verdict": "ok"}]}
    ]
}


def _paras(data: bytes) -> list[str]:
    return [p for p in code_checks.paragraphs(data) or [] if p]


def _drafted(
    tmp: Path,
    paras: list[str],
    examples: dict[str, list[str]] | None = None,
    levers: dict[str, str] | None = None,
    spec: job.Spec | None = None,
) -> tuple[MatterCtx, Any]:
    made = {"Responses.docx": _docx(paras), "result.json": {"documents": [LISTED]}}
    again = {"redraft": made, "recheck": {"check.json": OK}, "holdfix": made}  # the same draft each time
    runs = {"draft": made, "check": {"check.json": OK}, **again}
    ctx = MatterCtx(matter=MATTER, levers=levers, runs=runs, tmp=tmp)
    if examples:
        folder = tmp / "examples"
        folder.mkdir()
        for name, words in examples.items():
            (folder / name).write_bytes(_docx(words))
    checked = _through(spec or RESPONSES, ctx, "discovery_responses")
    return ctx, checked


def test_a_served_request_is_copied_byte_for_byte_from_the_served_paper(tmp_path: Path) -> None:
    paras = [
        "SPECIAL INTERROGATORY NO. 26:",
        "[[SERVED 26]]",
        "RESPONSE TO SPECIAL INTERROGATORY NO. 26:",
        "Responding party identifies Orrin Vale.",
        "SPECIAL INTERROGATORY NO. 27: [[SERVED 27]]",  # the label in the same paragraph
        "RESPONSE TO SPECIAL INTERROGATORY NO. 27:",
        "Unknown at this time.",
    ]
    ctx, checked = _drafted(tmp_path, paras)
    assert isinstance(checked, job.Done), checked
    filed = next(p for p in ctx.effects if p["name"] == "Responses.docx")
    shown = _paras(ctx.blobs[filed["sha256"]])
    served = dict(prepared.requests_in(SERVED))
    assert shown[1] == served["SPECIAL INTERROGATORY NO. 26"]  # the request's words exactly as code read them
    assert shown[1] == "Identify every person who repaired the awning's frame (including subcontractors)."
    assert shown[4] == "SPECIAL INTERROGATORY NO. 27: " + served["SPECIAL INTERROGATORY NO. 27"]
    assert shown[3] == "Responding party identifies Orrin Vale."  # the drafter's own sentence, untouched
    assert "[[" not in "".join(shown)


def test_the_firms_own_paragraph_is_copied_by_pointer(tmp_path: Path) -> None:
    objection = 'Responding party objects that this interrogatory is vague as to the term "frame."'
    examples = {"Prior Responses.docx": ["RESPONSES TO SPECIAL INTERROGATORIES", objection]}
    paras = ["SPECIAL INTERROGATORY NO. 26:", "[[SERVED 26]]", "RESPONSE TO SPECIAL INTERROGATORY NO. 26:",
             "[[COPY Prior Responses.docx | 2]]"]  # fmt: skip
    ctx, checked = _drafted(tmp_path, paras, examples)
    assert isinstance(checked, job.Done), checked
    filed = next(p for p in ctx.effects if p["name"] == "Responses.docx")
    assert _paras(ctx.blobs[filed["sha256"]])[3] == objection
    library = next(r for r in ctx.reads_of["draft"] if r.get("name") == fill.LIBRARY)
    assert f"Prior Responses.docx | 2: {objection}" in ctx.text(library)  # the drafter saw what it points at


def test_a_mark_code_cannot_fill_is_sent_back_once_then_holds_the_job_unfiled(tmp_path: Path) -> None:
    paras = ["SPECIAL INTERROGATORY NO. 30:", "[[SERVED 30]]"]  # the served set has no request 30
    ctx, checked = _drafted(tmp_path, paras)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "markup_in_text" and ctx.effects == []


def test_the_run_keeps_its_formatting_and_the_filled_words_are_escaped(tmp_path: Path) -> None:
    rpr = '<w:rPr><w:u w:val="single"/></w:rPr>'
    p = f'<w:p><w:pPr><w:spacing w:line="480"/></w:pPr><w:r>{rpr}<w:t>[[SERVED 1]]</w:t></w:r></w:p>'
    out = fill._paragraph(p, lambda kind, what: "Fees & costs <incurred>")
    assert '<w:spacing w:line="480"/>' in out and rpr in out
    assert wordxml.runs_text(out) == "Fees & costs <incurred>" and "&amp;" in out and "&lt;incurred&gt;" in out


def test_a_document_with_no_marks_is_the_same_file(tmp_path: Path) -> None:
    data = _docx(["SPECIAL INTERROGATORY NO. 1:", "Typed by the drafter."])
    assert fill.fill_docx(data, lambda kind, what: "x") is data
    assert (KINDS / "discovery_responses").is_dir()


#: The real responses brief, so what the drafter is told under each switch is what a firm's job tells it.
REAL = job.Spec(
    draft_brief=discovery_briefs.draft,
    check_brief=discovery_briefs.check,
    checker_codes=discovery_briefs.CHECKER_CODES,
    need_codes=discovery_briefs.NEED_CODES,
    numbered=True,
    exhibits=False,
)
TYPED = [
    "SPECIAL INTERROGATORY NO. 26:",
    "Identify every person who repaired the awning's frame (including subcontractors).",
]
MARKED = ["SPECIAL INTERROGATORY NO. 26:", "[[SERVED 26]]"]


def test_fill_marks_on_tells_the_drafter_to_mark_and_code_fills(tmp_path: Path) -> None:
    ctx, checked = _drafted(tmp_path, MARKED, levers={"fill_marks": "on"}, spec=REAL)
    assert isinstance(checked, job.Done), checked
    brief = ctx.brief_of["draft"]
    assert prepared.MARKS in brief and prepared.SERVED_MARKED in brief and prepared.LIBRARY_LINE in brief
    assert fill.LIBRARY in {r.get("name") for r in ctx.reads_of["draft"]}
    filed = next(p for p in ctx.effects if p["name"] == "Responses.docx")
    assert _paras(ctx.blobs[filed["sha256"]]) == TYPED


def test_fill_marks_off_has_the_drafter_type_them_as_before_and_code_fills_nothing(tmp_path: Path) -> None:
    ctx, checked = _drafted(tmp_path, TYPED, levers={"fill_marks": "off"}, spec=REAL)
    assert isinstance(checked, job.Done), checked
    brief = ctx.brief_of["draft"]
    assert "[[SERVED" not in brief and "[[COPY" not in brief and "library.txt" not in brief
    assert prepared.SERVED_TYPED in brief  # the served words copied by the drafter's own program, as before
    assert fill.LIBRARY not in {r.get("name") for r in ctx.reads_of["draft"]}
    filed = next(p for p in ctx.effects if p["name"] == "Responses.docx")
    assert _paras(ctx.blobs[filed["sha256"]]) == TYPED  # the drafter's words, untouched


def test_with_fill_marks_off_a_mark_is_never_filled(tmp_path: Path) -> None:
    """A variation: the switch is off and a drafter writes a mark anyway; code fills nothing and holds it."""
    ctx, checked = _drafted(tmp_path, MARKED, levers={"fill_marks": "off"})
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "markup_in_text" and ctx.effects == []


def test_the_off_brief_is_the_brief_before_marks() -> None:
    off = prepared.unmarked(discovery_briefs.draft(ask="answer them", answers={}, findings=[]))
    assert "[[" not in off and "library.txt" not in off
    words = "with its text COPIED from the served\n   paper by a program (extract it, never retype it); objections"
    assert words in off
