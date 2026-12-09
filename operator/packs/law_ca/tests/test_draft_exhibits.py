"""A first draft's exhibits (discovery/exhibits.py): the agent names pages, code cuts, joins, names and indexes.

Each test drives the document job's draft step through the stand-in Ctx with invented PDFs
(exhibit_support.py) and an invented responses document that carries the firm's "INDEX OF EXHIBITS"
heading (revise_support.py).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca import wordxml
from packs.law_ca.discovery import companion
from packs.law_ca.discovery import exhibits as draft_exhibits
from packs.law_ca.documents import job
from packs.law_ca.documents.revise import units
from packs.law_ca.tests import revise_support
from packs.law_ca.tests.test_document_job import GENERAL, KINDS, MEMO, RESPONSES, Ctx, PdfCtx, _through

REQUESTS = {"file": "Set.docx", "requests": ["1", "2"], "exhibits": ["A", "B"]}
EXHIBITS = [
    {"exhibit": "A", "title": "MEDICAL RECORDS", "requests": ["1"],
     "documents": [{"file": "101 Mesa Clinic Records.pdf", "pages": [1, 2, "4-6"]},
                   {"file": "103 Ortho Notes.pdf", "pages": [3]}]},
    {"exhibit": "B", "title": "MEDICAL BILLS", "requests": ["1", "2"],
     "documents": [{"file": "102 Mesa Clinic Bill.pdf", "pages": [1, 2]}]},
]  # fmt: skip


def _draft(tmp: Path, made: dict[str, Any], again: dict[str, Any] | None = None) -> tuple[Any, PdfCtx]:
    runs = {"draft": made, **({"draft-exhibits": again} if again is not None else {})}
    ctx = PdfCtx(runs=runs, tmp=tmp)
    return job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx), ctx


def _result(exhibits: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    return {
        "Set.docx": revise_support.responses(),
        "result.json": {"documents": [REQUESTS], "exhibits": exhibits},
        **more,
    }


def test_each_exhibit_is_cut_from_the_pages_named_in_order_and_named_by_code(tmp_path: Path) -> None:
    drafted, ctx = _draft(tmp_path, _result(EXHIBITS))
    assert isinstance(drafted, job.Done)
    names = [d["name"] for d in drafted.result["documents"]]
    assert names == ["Set.docx", "Exhibit A - MEDICAL RECORDS.pdf", "Exhibit B - MEDICAL BILLS.pdf"]
    assert ctx.cuts[0]["pieces"] == [
        {"cover": "A"},  # the cover first, as the firm receives its exhibits
        {"file": "101 Mesa Clinic Records.pdf", "pages": [1, 2, 4, 5, 6]},
        {"file": "103 Ortho Notes.pdf", "pages": [3]},
    ]
    assert ctx.cuts[1]["pieces"] == [{"cover": "B"}, {"file": "102 Mesa Clinic Bill.pdf", "pages": [1, 2]}]
    assert drafted.result["exhibit_findings"] == []


def test_the_index_lines_are_written_by_code_from_what_was_cut_and_nothing_else_moves(tmp_path: Path) -> None:
    drafted, ctx = _draft(tmp_path, _result(EXHIBITS))
    ref = next(d for d in drafted.result["documents"] if d["name"] == "Set.docx")
    after = ctx.blobs[ref["sha256"]]
    index = units.read(after).unit("exhibit_index")
    assert index is not None and index.parts["whole"].split("\n") == [
        "INDEX OF EXHIBITS",
        "EXHIBIT A: MEDICAL RECORDS",
        "1. Mesa Clinic Records.pdf (5 pages; Request No. 1)",
        "2. Ortho Notes.pdf (1 page; Request No. 1)",
        "EXHIBIT B: MEDICAL BILLS",
        "1. Mesa Clinic Bill.pdf (2 pages; Request Nos. 1, 2)",
    ]
    before = revise_support.responses()
    keep_out = wordxml.read_xml(before).split("INDEX OF EXHIBITS")[0]
    assert wordxml.read_xml(after).startswith(keep_out)  # every response before the index, byte for byte


def test_an_exhibit_estimated_past_the_ceiling_is_split_before_any_cut_that_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1,000 bytes a page and a 500-byte cover: 6,500 in all, two parts of at most 4,000.
    monkeypatch.setattr(draft_exhibits, "MAX_KEPT_BYTES", 4_000)
    drafted, ctx = _draft(tmp_path, _result(EXHIBITS[:1]))
    assert isinstance(drafted, job.Done)
    made = [d["name"] for d in drafted.result["documents"] if d["name"].endswith(".pdf")]
    assert made == ["Exhibit A - MEDICAL RECORDS (part 1 of 2).pdf", "Exhibit A - MEDICAL RECORDS (part 2 of 2).pdf"]
    first, second = (q.get("pieces") or [q] for q in ctx.cuts)
    assert first[0] == {"cover": "A"} and {"cover": "A"} not in second  # the cover opens the first part only
    asked = [sum(len(p.get("pages", [1])) for p in pieces) for pieces in (first, second)]
    assert asked == [3, 4]  # no cut was ever asked for more than the ceiling's estimate


def test_a_single_page_past_the_ceiling_makes_no_exhibit_and_is_noted(tmp_path: Path) -> None:
    huge = [{"exhibit": "A", "title": "SCANS", "documents": [{"file": "104 Huge Scan.pdf", "pages": [1]}]}]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(draft_exhibits, "MAX_KEPT_BYTES", 5_000)  # one page of the scan weighs 10,000
        drafted, _ctx = _draft(tmp_path, _result(huge))
    assert isinstance(drafted, job.Done)
    assert [d["name"] for d in drafted.result["documents"]] == ["Set.docx"]
    assert [f["code"] for f in drafted.result["exhibit_findings"]] == [draft_exhibits.TOO_LARGE]
    assert [f["file"] for f in job._missing_exhibits(drafted.result)] == [
        "A",
        "B",
    ]  # held, never filed pointing at nothing


def test_pages_that_do_not_exist_or_a_file_outside_the_matter_are_sent_back_once(tmp_path: Path) -> None:
    wrong = [
        {"exhibit": "A", "title": "MEDICAL RECORDS", "documents": [{"file": "101 Mesa Clinic Records.pdf", "pages": [31]}]},
        {"exhibit": "B", "title": "MEDICAL BILLS", "documents": [{"file": "Their Bill.pdf", "pages": [1]}]},
    ]  # fmt: skip
    drafted, ctx = _draft(tmp_path, _result(wrong), again={"exhibits.json": {"exhibits": EXHIBITS}})
    assert isinstance(drafted, job.Done)
    assert [d["name"] for d in drafted.result["documents"]][1:] == [
        "Exhibit A - MEDICAL RECORDS.pdf",
        "Exhibit B - MEDICAL BILLS.pdf",
    ]


def test_the_second_agents_note_reaches_the_exhibit_lists_rewrite_too(tmp_path: Path) -> None:
    wrong = [{"exhibit": "A", "title": "MEDICAL RECORDS", "documents": [{"file": "Their Bill.pdf", "pages": [1]}]}]
    runs = {"draft": _result([*wrong, EXHIBITS[1]]), "draft-exhibits": {"exhibits.json": {"exhibits": EXHIBITS}}}
    ctx = PdfCtx(runs=runs, tmp=tmp_path, second={"note": "Name only pages that exist.", "held": []})
    assert isinstance(job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx), job.Done)
    assert "Name only pages that exist." in ctx.brief_of["draft"]
    assert "Name only pages that exist." in ctx.brief_of["draft-exhibits"]


def test_what_is_still_wrong_after_the_one_more_ask_is_not_made_and_the_response_naming_it_is_held(
    tmp_path: Path,
) -> None:
    wrong = [{"exhibit": "B", "title": "MEDICAL BILLS", "documents": [{"file": "Their Bill.pdf", "pages": [1]}]}]
    still = {"exhibits.json": {"exhibits": [EXHIBITS[0], *wrong]}}
    drafted, ctx = _draft(tmp_path, _result([EXHIBITS[0], *wrong]), again=still)
    assert isinstance(drafted, job.Done)
    assert [d["name"] for d in drafted.result["documents"]] == ["Set.docx", "Exhibit A - MEDICAL RECORDS.pdf"]
    assert [f["code"] for f in job._missing_exhibits(drafted.result)] == ["exhibit_not_made"]  # B: held
    assert [q for q in ctx.cuts if "Their Bill.pdf" in str(q)] == []


def test_a_pdf_the_drafter_left_is_never_filed_and_is_noted_even_one_too_large_to_keep(tmp_path: Path) -> None:
    made = _result(EXHIBITS, **{"Exhibit A.pdf": b"%PDF drafter's own"})
    ctx = PdfCtx(runs={"draft": made}, tmp=tmp_path)
    real = ctx.work

    def work(call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
        reply = real(call_key, brief, **kw)
        return {**reply, "files_refused": [{"name": "Exhibit C 362MB.pdf", "size": 362_000_000}]}

    ctx.work = work  # type: ignore[method-assign]
    drafted = job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx)
    assert isinstance(drafted, job.Done)
    assert "Exhibit A.pdf" not in [d["name"] for d in drafted.result["documents"]]
    noted = [(f["code"], f["file"]) for f in drafted.result["exhibit_notes"]]
    assert noted == [(draft_exhibits.NOT_FILED, "Exhibit A.pdf"), (draft_exhibits.NOT_FILED, "Exhibit C 362MB.pdf")]
    assert drafted.result["exhibit_findings"] == []  # noted only: never a reason to send the draft back


def test_a_stray_pdf_alone_never_causes_a_paid_redraft_and_the_note_names_it(tmp_path: Path) -> None:
    ok = {"documents": [{"file": "Set.docx", "requests": [{"request": "1", "verdict": "ok"},
                                                          {"request": "2", "verdict": "ok"}]}]}  # fmt: skip
    runs = {"draft": _result(EXHIBITS, **{"Exhibit A.pdf": b"%PDF"}), "check": {"check.json": ok}}  # no "redraft"
    ctx = PdfCtx(runs=runs, tmp=tmp_path)
    checked = _through(RESPONSES, ctx, "discovery_responses")
    assert isinstance(checked, job.Done) and checked.result["revised"] is False
    assert [f["code"] for f in checked.result["noted"]] == [draft_exhibits.NOT_FILED]
    assert "Exhibit A.pdf" not in [p["name"] for p in ctx.effects] and companion.NAME in [
        p["name"] for p in ctx.effects
    ]


def test_an_exhibit_with_no_cover_served_is_still_made_and_the_note_says_so(tmp_path: Path) -> None:
    ctx = PdfCtx(runs={"draft": _result(EXHIBITS[1:])}, tmp=tmp_path)
    ctx.covers = False
    drafted = job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx)
    assert isinstance(drafted, job.Done)
    assert ctx.cuts == [{"matter": "M-1", "file": "102 Mesa Clinic Bill.pdf", "pages": [1, 2]}]
    assert [f["code"] for f in drafted.result["exhibit_notes"]] == [draft_exhibits.COVER_MISSING]


def test_a_word_file_still_named_after_the_one_more_ask_is_listed_to_attach_and_noted(tmp_path: Path) -> None:
    wages = {"exhibit": "E", "title": "WAGE LOSS", "requests": ["2"],
             "documents": [{"file": "105 Wage Letter.docx", "pages": [1]},
                           {"file": "103 Ortho Notes.pdf", "pages": [1, 2]}]}  # fmt: skip
    named = {"file": "Set.docx", "requests": ["1", "2"], "exhibits": ["E"]}
    made = {"Set.docx": revise_support.responses(), "result.json": {"documents": [named], "exhibits": [wages]}}
    drafted, ctx = _draft(tmp_path, made, again={"exhibits.json": {"exhibits": [wages]}})
    assert isinstance(drafted, job.Done)
    assert [d["name"] for d in drafted.result["documents"]] == ["Set.docx", "Exhibit E - WAGE LOSS.pdf"]
    assert ctx.cuts[0]["pieces"] == [{"cover": "E"}, {"file": "103 Ortho Notes.pdf", "pages": [1, 2]}]
    ref = next(d for d in drafted.result["documents"] if d["name"] == "Set.docx")
    lines = units.read(ctx.blobs[ref["sha256"]]).unit("exhibit_index").parts["whole"].split("\n")  # type: ignore[union-attr]
    assert lines[1:] == [
        "EXHIBIT E: WAGE LOSS",
        "1. Wage Letter.docx (Word file: not included in this exhibit; attach from the matter)",
        "2. Ortho Notes.pdf (2 pages; Request No. 2)",
    ]
    assert [f["code"] for f in drafted.result["exhibit_notes"]] == [draft_exhibits.WORD_SOURCE]
    assert job._missing_exhibits(drafted.result) == []  # the exhibit was made: nothing holds


def test_a_kind_without_exhibits_is_drafted_as_before(tmp_path: Path) -> None:
    ctx = Ctx(runs={"draft": {**MEMO, "Chart.pdf": b"%PDF"}}, tmp=tmp_path)
    drafted = job.Job(GENERAL, KINDS / "legal_memo").run_step("draft", ctx)
    assert isinstance(drafted, job.Done)
    assert [d["name"] for d in drafted.result["documents"]] == ["Memo.docx"]
    assert "unfiled_pdfs" not in drafted.result and "exhibit_findings" not in drafted.result

    def refused(call_key: str, brief: str, **kw: Any) -> dict[str, Any]:
        return {"ok": True, "files": [], "files_refused": [{"name": "Chart.pdf"}], "usage_micros": 0}

    ctx.work = refused  # type: ignore[method-assign]
    held = job.Job(GENERAL, KINDS / "legal_memo").run_step("draft", ctx)
    assert isinstance(held, job.NeedHelp) and held.tried == "output_not_stored"  # unchanged for these kinds
