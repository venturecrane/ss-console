"""A first draft of each kind that takes revisions, through its real plug-in's draft, check and file steps.

Three kinds draft exactly as main does: every brief a run is given is compared byte for byte with the brief
main gave for the same inputs (fixtures/first_draft_briefs.json, written by main's plug-ins), on a clean draft
and on a draft the check finds fault with (drafted again and checked again), and what is filed is what main
filed. The fixture was written again from this tree on 2026-12-09 for one change on purpose, in every kind's
brief: the examples are named, and the drafter copies each paragraph's formatting from the example's paragraph
of the same kind (documents/format_check.py checks it); nothing else in those briefs moved. It was written again
on 2026-12-11 for one more change on purpose, in every kind's brief: the matter is handed as the text code
prepared once for the job, and the check that same prepared set (documents/prepared.py; the firm's switch
check_scope, default full, documents/levers.py). Two kinds changed
on purpose besides:

- discovery_responses: the drafter lists each exhibit's pages and makes no PDF; code cuts each exhibit from
  the matter's own pages (discovery/exhibits.py) with its cover, recorded with the role exhibit, and a PDF the
  drafter left anyway is never filed, only named in the attorney's note.
- discovery_set: code reads the request first (documents/propounded.py) and tells the drafter which sets and
  counts it decided, then confirms from the Word files the sets made and their counts.

The stand-in Ctx of test_document_job.py answers only the call keys a first draft makes; any other run (an
exhibit list rewritten, say) fails at once. To write the fixture from another tree's plug-ins, run this file
there with FIRST_DRAFT_BRIEFS_OUT=<path>."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import companion
from packs.law_ca.documents import job
from packs.law_ca.tests import exhibit_support
from packs.law_ca.tests.test_document_job import Ctx
from packs.law_ca.tests.test_propounded_set import _docx, _set
from workrunner.core.registry import load_plugin

KINDS = Path(__file__).resolve().parents[1] / "kinds"
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "first_draft_briefs.json"
#: Each kind whose first draft is main's, with the documents its first draft lists.
PARENTS = {
    "mediation_brief": [{"file": "Brief.docx"}],
    "legal_memo": [{"file": "Memo.docx"}],
    "depo_outline": [{"file": "Outline.docx"}],
}  # fmt: skip
PATHS = ("clean", "revised")


class Calls(Ctx):
    """The stand-in Ctx, keeping each run's call key and brief in order."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.calls: list[str] = []
        self.briefs: list[str] = []

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **_: Any) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs.append(brief)
        return super().work(call_key, brief, reads=reads, timeout_s=timeout_s)


def _verdicts(listed: list[dict[str, Any]], fault: str | None) -> dict[str, Any]:
    """The check's reply: every request ok, and on a fault one finding on the first document."""
    docs = []
    for n, d in enumerate(listed):
        found = [{"code": fault, "say": "The file gives another date."}] if fault and n == 0 else []
        requests = [{"request": r, "verdict": "ok"} for r in d.get("requests") or []]
        docs.append({"file": d["file"], "document_findings": found, "requests": requests})
    return {"documents": docs}


def _run(tmp: Path, kind: str, path: str) -> tuple[Calls, Any]:
    plugin = load_plugin(KINDS / kind / "plugin.py", f"_first_draft_{kind}_{path}")
    listed = PARENTS[kind]
    made: dict[str, Any] = {d["file"]: b"PK the agent's own document" for d in listed}
    made |= {x: b"%PDF the agent's own exhibit" for d in listed for x in d.get("exhibits") or []}
    made["result.json"] = {"documents": listed, "need": None}
    clean = {"check.json": _verdicts(listed, None)}
    runs = {"draft": made, "check": clean}
    if path == "revised":
        fault = plugin.JOB.spec.checker_codes[0]
        runs = {"draft": made, "check": {"check.json": _verdicts(listed, fault)}, "redraft": made, "recheck": clean}
    ctx = Calls(runs=runs, tmp=tmp)
    drafted = plugin.run_step("draft", ctx)
    assert isinstance(drafted, job.Done), drafted
    ctx.results["draft"] = drafted.result
    checked = plugin.run_step("check", ctx)
    assert isinstance(checked, job.Done), checked
    ctx.results["check"] = checked.result
    plugin.run_step("file", ctx)
    return ctx, checked


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("kind", sorted(PARENTS))
def test_a_first_draft_runs_and_files_as_before_revisions(tmp_path: Path, kind: str, path: str) -> None:
    ctx, checked = _run(tmp_path, kind, path)
    key = f"{kind}/{path}"
    out = os.environ.get("FIRST_DRAFT_BRIEFS_OUT")
    if out:  # writing the fixture from this tree's plug-ins (main's), never a comparison
        have = json.loads(Path(out).read_text()) if Path(out).exists() else {}
        Path(out).write_text(json.dumps({**have, key: dict(zip(ctx.calls, ctx.briefs))}, indent=1, sort_keys=True))
        return
    assert ctx.calls == (["draft", "check"] if path == "clean" else ["draft", "check", "redraft", "recheck"])
    main = json.loads(GOLDEN.read_text(encoding="utf-8"))[key]
    assert sorted(main) == sorted(ctx.calls)
    for call, brief in zip(ctx.calls, ctx.briefs):
        assert brief == main[call], f"{key}: the {call} brief is not main's"
    made = {d["file"] for d in PARENTS[kind]} | {x for d in PARENTS[kind] for x in d.get("exhibits") or []}
    filed = {p["name"]: p for p in ctx.effects}
    assert set(filed) - {companion.NAME} == made  # the agent's own files
    assert companion.NAME not in filed  # the recheck left nothing: no note for the attorney
    assert checked.result["revised"] is (path == "revised")
    for name, payload in filed.items():
        assert "revises" not in payload  # a first draft replaces nothing
        if name.endswith(".pdf"):
            assert "role" not in payload  # recorded as main records it (an older seat's recorder takes no other)


DECIDED = "Code read the request and decided"
NO_PDFS = "Do NOT make exhibit PDFs"


class PdfCalls(exhibit_support.Pdfs, Ctx):
    """The stand-in Ctx with the Doorway's PDF reads, keeping each run's call key and brief in order."""

    def __init__(self, ask: str = "", **kw: Any) -> None:
        super().__init__(**kw)
        self.pdfs_setup(self.tmp)
        self.ask = ask
        self.calls: list[str] = []
        self.briefs: list[str] = []

    def inputs(self) -> dict[str, Any]:
        return {**super().inputs(), **({"ask": self.ask} if self.ask else {})}

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **_: Any) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs.append(" ".join(brief.split()))  # one line, as the drafter reads the words
        return super().work(call_key, brief, reads=reads, timeout_s=timeout_s)


def _clean(listed: list[dict[str, Any]]) -> dict[str, Any]:
    return {"documents": [{"file": d["file"], "document_findings": [],
                           "requests": [{"request": r, "verdict": "ok"} for r in d.get("requests") or []]}
                          for d in listed if d["file"].endswith(".docx")]}  # fmt: skip


def _first_draft(kind: str, ctx: PdfCalls) -> job.Done:
    """The kind's draft, check and file steps, each settled before the next; the check step's result."""
    plugin = load_plugin(KINDS / kind / "plugin.py", f"_first_draft_{kind}")
    drafted = plugin.run_step("draft", ctx)
    assert isinstance(drafted, job.Done), drafted
    ctx.results["draft"] = drafted.result
    checked = plugin.run_step("check", ctx)
    assert isinstance(checked, job.Done), checked
    ctx.results["check"] = checked.result
    plugin.run_step("file", ctx)
    return checked


def test_a_first_draft_of_responses_files_exhibits_code_cut_and_never_the_drafters_pdf(tmp_path: Path) -> None:
    listed = [{"file": "Responses.docx", "set_type": "requests_for_production", "requests": ["1"], "exhibits": ["A"]}]
    pages = [{"exhibit": "A", "title": "BILLS", "requests": ["1"],
              "documents": [{"file": "102 Mesa Clinic Bill.pdf", "pages": [1, 2]}]}]  # fmt: skip
    made: dict[str, Any] = {
        "Responses.docx": _docx(["RESPONSE TO REQUEST FOR PRODUCTION NO. 1:", "See Exhibit A.", "INDEX OF EXHIBITS"]),
        "Exhibit A.pdf": b"%PDF the drafter made it anyway",
        "result.json": {"documents": listed, "exhibits": pages, "need": None},
    }
    ctx = PdfCalls(runs={"draft": made, "check": {"check.json": _clean(listed)}}, tmp=tmp_path)
    checked = _first_draft("discovery_responses", ctx)
    assert ctx.calls == ["draft", "check"]  # the list was usable: no run to rewrite it
    assert NO_PDFS in ctx.briefs[0] and DECIDED not in ctx.briefs[0]
    assert [c.get("pieces") or [{"file": c["file"], "pages": c["pages"]}] for c in ctx.cuts] == [
        [{"cover": "A"}, {"file": "102 Mesa Clinic Bill.pdf", "pages": [1, 2]}]
    ]
    filed = {p["name"]: p for p in ctx.effects}
    assert set(filed) == {"Responses.docx", "Exhibit A - BILLS.pdf", companion.NAME}
    assert filed["Exhibit A - BILLS.pdf"]["role"] == "exhibit" and "Exhibit A.pdf" not in filed
    noted = {f["code"] for f in checked.result["noted"]}
    assert "exhibit_pdf_not_filed" in noted  # the drafter's own PDF, named for the attorney


def test_a_first_draft_of_a_set_is_told_what_code_decided_and_its_count_is_checked(tmp_path: Path) -> None:
    ask = "Propound 20 special interrogatories to the defendant Dana Roe."
    listed = [{"file": "SROG.docx", "count_asked": 20}]
    made: dict[str, Any] = {"SROG.docx": _set("SPECIAL INTERROGATORY", 20), "result.json": {"documents": listed}}
    ctx = PdfCalls(ask, runs={"draft": made, "check": {"check.json": _clean(listed)}}, tmp=tmp_path)
    checked = _first_draft("discovery_set", ctx)
    assert ctx.calls == ["draft", "check"] and DECIDED in ctx.briefs[0] and NO_PDFS not in ctx.briefs[0]
    assert checked.result["noted"] == [] and [p["name"] for p in ctx.effects] == ["SROG.docx"]

    # Twelve of the twenty asked, read from the Word file: one revision, then the note for the attorney.
    (tmp_path / "short").mkdir()
    short = {**made, "SROG.docx": _set("SPECIAL INTERROGATORY", 12)}
    runs = {"draft": short, "check": {"check.json": _clean(listed)}, "redraft": short,
            "recheck": {"check.json": _clean(listed)}}  # fmt: skip
    again = PdfCalls(ask, runs=runs, tmp=tmp_path / "short")
    noted = [f["code"] for f in _first_draft("discovery_set", again).result["noted"]]
    assert again.calls == ["draft", "check", "redraft", "recheck"] and noted == ["count_short"]
