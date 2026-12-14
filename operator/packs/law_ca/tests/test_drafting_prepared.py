"""The drafting job's cost build (2026-12-11): every run reads the matter code prepared once, the check reads
only the pages the draft cites, and every run names its model.

Measured before: a workspace discovery-responses job cost a median $15.37, 4 agent sessions and 239 turns,
each session re-reading the raw matter folder. Every value here is invented; no model is called.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.documents import briefs, job, models, page_tool, prepared
from packs.law_ca.documents.revise import flow
from packs.law_ca.tests.test_document_job import Ctx, _through

#: An invented matter: a served set with numbered requests, a two-page letter, and a scanned report whose
#: second page has no text.
SERVED_TEXT = (
    "PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE\nSPECIAL INTERROGATORY NO. 1:\nState the date you first saw\n"
    "the blue awning.\nSPECIAL INTERROGATORY NO. 2:\nIdentify each witness to the\nawning collapse.\n"
)
MATTER = {
    "Served Rogs.pdf": [SERVED_TEXT],
    "Letter to Carrier.pdf": ["Dear adjuster, the awning fell on 3 March.", "Very truly yours, Ward Pell"],
    "Site Report.pdf": ["Inspector Quill Arno found the bolts sheared.", "   "],
}


class MatterCtx(Ctx):
    """The stand-in Ctx with a laid-out matter and the Doorway's reads of it: file_text and cut_pages."""

    def __init__(self, *, matter: dict[str, list[str]], levers: dict[str, str] | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        if levers is not None:  # the firm's switches, as the workspace laid them out (drafting_levers.py)
            (self.tmp / "levers").write_text(json.dumps(levers))
        self.folder = self.tmp / "matter_files"
        self.folder.mkdir()
        for name in matter:
            (self.folder / name).write_bytes(b"%PDF invented")
        self.texts = matter
        self.reads_of: dict[str, list[Any]] = {}
        self.model_of: dict[str, str | None] = {}
        self.cuts: list[tuple[str, list[int]]] = []

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "matter_files":
            return {"path": str(self.folder)}
        if target == "file_text":
            return {"text": "\f".join(self.texts[str(query["file"])])}
        if target == "cut_pages":
            self.cuts.append((str(query["file"]), list(query["pages"])))
            out = self.tmp / f"cut-{len(self.cuts)}.pdf"
            out.write_bytes(f"%PDF {query['file']} {query['pages']}".encode())
            return {"path": str(out)}
        return super().read(target, query)

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **kw: Any) -> dict[str, Any]:
        self.reads_of[call_key] = reads
        self.model_of[call_key] = kw.get("model")
        return super().work(call_key, brief, reads=reads, timeout_s=timeout_s)

    def text(self, ref: dict[str, Any]) -> str:
        return self.blobs[ref["sha256"]].decode()


CITED = {
    "documents": [
        {
            "file": "Memo.docx",
            "cites": [{"part": "Facts", "file": "Letter to Carrier.pdf", "pages": [1]}],
            "values": [{"value": "Quill Arno", "file": "Site Report.pdf", "page": 1, "quote": "Inspector Quill Arno"}],
        }
    ]
}
MEMO = {"Memo.docx": b"PK memo", "result.json": CITED}
GENERAL = job.general(briefs.Kind(words="memo", needs="the question", questions={}))
CLEAN = {"documents": [{"file": "Memo.docx", "document_findings": []}]}
FLAGGED = {"documents": [{"file": "Memo.docx", "document_findings": [{"code": "rule_broken", "rule": 1}]}]}


def _runs(check: Any) -> dict[str, dict[str, Any]]:
    return {"draft": MEMO, "check": {"check.json": check}, "redraft": MEMO, "recheck": {"check.json": CLEAN}}


def _names(reads: list[Any]) -> list[str]:
    return [str(r.get("name") or r.get("as")) for r in reads]


def _pages(ctx: MatterCtx, reads: list[Any]) -> list[tuple[str, int]]:
    """Every matter page a run is handed as text: the page heads in its text/ and cited/ files."""
    out = []
    for r in reads:
        name = str(r.get("name") or "")
        if name.endswith(".txt") and name.startswith((f"{prepared.TEXT}/", f"{prepared.CITED}/")):
            out += list(prepared.split_pages(ctx.text(r)))
    return out


def test_every_run_reads_the_prepared_set_and_never_the_raw_matter(tmp_path: Path) -> None:
    ctx = MatterCtx(matter=MATTER, runs=_runs(FLAGGED), tmp=tmp_path)
    _through(GENERAL, ctx)
    assert set(ctx.reads_of) == {"draft", "check", "redraft", "recheck"}
    for key, reads in ctx.reads_of.items():
        assert not any(isinstance(r, dict) and r.get("source") == "matter_files" for r in reads), key
        assert "matter" not in _names(reads), key
    drafter = _names(ctx.reads_of["draft"])
    assert {"text/Served Rogs.pdf.txt", "text/Letter to Carrier.pdf.txt", "index.json", "served.txt"} <= set(drafter)
    assert prepared.TOOL in drafter  # the agent may still ask for a page it was not given
    # Read once: the revision is handed the same prepared files, by the same bytes.
    first = {r["name"]: r["sha256"] for r in ctx.reads_of["draft"] if "sha256" in r}
    again = {r["name"]: r["sha256"] for r in ctx.reads_of["redraft"] if "sha256" in r and r["name"] in first}
    assert again == {k: v for k, v in first.items() if k in again} and len(again) >= 4


#: A firm that opted into the narrowed check (documents/levers.py; the default is full).
CITED_ONLY = {"check_scope": "cited"}


def test_the_check_opens_only_the_pages_the_draft_cites(tmp_path: Path) -> None:
    ctx = MatterCtx(matter=MATTER, levers=CITED_ONLY, runs=_runs(CLEAN), tmp=tmp_path)
    _through(GENERAL, ctx)
    reads = ctx.reads_of["check"]
    assert not any(n.startswith(f"{prepared.TEXT}/") for n in _names(reads))
    assert sorted(_pages(ctx, reads)) == [("Letter to Carrier.pdf", 1), ("Site Report.pdf", 1)]
    assert "Very truly yours" not in "".join(ctx.text(r) for r in reads if str(r.get("name")).startswith("cited/"))


def test_a_cited_page_with_no_text_reaches_the_check_as_its_picture_only(tmp_path: Path) -> None:
    """A variation the build was not made from: the cite is to a scanned page, and to a page the matter lacks."""
    cites = [{"part": "Facts", "file": "Site Report.pdf", "pages": [2, 9]}]
    drafted = {"Memo.docx": b"PK memo", "result.json": {"documents": [{"file": "Memo.docx", "cites": cites}]}}
    runs = {"draft": drafted, "check": {"check.json": CLEAN}}
    ctx = MatterCtx(matter=MATTER, levers=CITED_ONLY, runs=runs, tmp=tmp_path)
    _through(GENERAL, ctx)
    cited = {r["name"]: r for r in ctx.reads_of["check"] if str(r.get("name", "")).startswith("cited/")}
    assert set(cited) == {"cited/Site Report.pdf.txt", "cited/scans/Site Report.pdf.pdf"}
    said = ctx.text(cited["cited/Site Report.pdf.txt"])
    assert "page 1 of cited/scans/Site Report.pdf.pdf" in said and "no such page" in said
    assert ("Site Report.pdf", [2]) in ctx.cuts  # the prepared set's own picture of the page, and the cited one


def test_every_run_names_its_model_and_every_call_key_has_one(tmp_path: Path) -> None:
    from packs.law_ca.documents.revise import format_reads

    ctx = MatterCtx(matter=MATTER, runs=_runs(FLAGGED), tmp=tmp_path)
    _through(GENERAL, ctx)
    assert ctx.model_of == {k: models.of(k) for k in ("draft", "check", "redraft", "recheck")}
    every = {*job.DRAFT_RUNS, *job.CHECK_RUNS, *flow.REVISE_DRAFT_RUNS, *flow.REVISE_CHECK_RUNS}
    assert every <= set(models.MODELS)  # no run of a drafting job starts without a named model
    assert {models.MODELS[k] for k in every} == {"claude-opus-5-5"}  # each set to what it ran on: no tier changed
    # A formatting request's two text reads (revise/format_reads.py), on the planner's second set read's tier.
    assert {models.MODELS[k] for k in (*format_reads.CEILINGS,)} == {"claude-sonnet-5-5"}


def test_the_page_tool_serves_a_page_by_its_file_and_number(tmp_path: Path) -> None:
    ctx = MatterCtx(matter=MATTER, runs={}, tmp=tmp_path)
    built = prepared.build(ctx)
    inputs = tmp_path / "inputs"
    for ref in built["refs"]:
        (inputs / ref["name"]).parent.mkdir(parents=True, exist_ok=True)
        (inputs / ref["name"]).write_bytes(ctx.blobs[ref["sha256"]])
    assert "Very truly yours" in page_tool.page(inputs, "Letter to Carrier.pdf", 2)
    assert "page 1 of scans/Site Report.pdf" in page_tool.page(inputs, "Site Report.pdf", 2)
    assert "no page 7" in page_tool.page(inputs, "Site Report.pdf", 7)
    assert "No file named" in page_tool.page(inputs, "Elsewhere.pdf", 1)
    served = ctx.blobs[next(r for r in built["refs"] if r["name"] == prepared.SERVED)["sha256"]].decode()
    assert "SPECIAL INTERROGATORY NO. 2: Identify each witness to the awning collapse." in served


def test_a_matter_code_cannot_read_is_an_empty_set_never_a_crash(tmp_path: Path) -> None:
    ctx = Ctx(runs={}, tmp=tmp_path)  # its matter_files read points at nothing
    built = prepared.build(ctx)
    assert json.loads(ctx.blobs[next(r for r in built["refs"] if r["name"] == prepared.INDEX)["sha256"]]) == {
        "files": []
    }


def test_sessions_and_pages_per_job_before_and_after_are_bounded(tmp_path: Path) -> None:
    """The call-count check on a sample job (draft, check, revision, recheck). Before: each session was handed
    the raw matter, every page of every file. After: every session reads each text page as prepared, never a
    raw page; by default (check_scope full) a checker reads the prepared set, and a firm that opts into cited
    has its checkers read only the cited pages."""
    total = sum(len(pages) for pages in MATTER.values())
    text_pages = sum(1 for pages in MATTER.values() for p in pages if prepared.has_text(p))
    for scope, check_pages in ((None, text_pages), (CITED_ONLY, 2)):
        here = tmp_path / str(bool(scope))
        here.mkdir()
        ctx = MatterCtx(matter=MATTER, levers=scope, runs=_runs(FLAGGED), tmp=here)
        _through(GENERAL, ctx)
        before = {key: total for key in ctx.reads_of}  # the raw folder, laid out for every session
        after = {key: len(_pages(ctx, reads)) for key, reads in ctx.reads_of.items()}
        assert len(after) == len(before) == 4  # no session added
        assert after["draft"] == after["redraft"] == text_pages
        assert after["check"] == after["recheck"] == check_pages
        assert sum(after.values()) == 2 * text_pages + 2 * check_pages < sum(before.values())


def test_check_scope_full_absent_or_unknown_hands_the_check_the_whole_prepared_set(tmp_path: Path) -> None:
    """The firm's switch (documents/levers.py): full is the default, so full, no switch laid out, an empty
    one or an unknown value all hand the check the whole prepared set, and tell it so."""
    for n, said in enumerate(({"check_scope": "full"}, None, {}, {"check_scope": "everything"})):
        here = tmp_path / str(n)
        here.mkdir()
        ctx = MatterCtx(matter=MATTER, levers=said, runs=_runs(CLEAN), tmp=here)
        _through(GENERAL, ctx)
        names = _names(ctx.reads_of["check"])
        assert {"text/Served Rogs.pdf.txt", "text/Letter to Carrier.pdf.txt", prepared.INDEX, prepared.TOOL} <= set(
            names
        )
        assert not any(nm.startswith(f"{prepared.CITED}/") for nm in names), said
        brief = ctx.brief_of["check"]
        assert prepared.CHECK_FULL_INPUTS in brief and prepared.CHECK_INPUTS not in brief
        assert not any(isinstance(r, dict) and r.get("source") == "matter_files" for r in ctx.reads_of["check"])


def test_check_scope_cited_reads_only_the_cited_pages(tmp_path: Path) -> None:
    ctx = MatterCtx(matter=MATTER, levers=CITED_ONLY, runs=_runs(CLEAN), tmp=tmp_path)
    _through(GENERAL, ctx)
    assert sorted(_pages(ctx, ctx.reads_of["check"])) == [("Letter to Carrier.pdf", 1), ("Site Report.pdf", 1)]
    assert prepared.CHECK_INPUTS in ctx.brief_of["check"]
