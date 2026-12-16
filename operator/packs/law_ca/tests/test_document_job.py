"""The shared document job's own decisions, step by step, against a stand-in Ctx: what it files, what it
holds, what the note says. Each test is one reviewed fault (2026-12-07) with the input that showed it."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import companion
from packs.law_ca.documents import briefs, job
from packs.law_ca.tests import exhibit_support
from workrunner.api import MAX_KEPT_BYTES

KINDS = Path(__file__).resolve().parents[1] / "kinds"
RESPONSES = job.Spec(
    draft_brief=lambda **_: "draft",
    check_brief=lambda **_: "check",
    checker_codes=("rule_broken", "could_not_read", "exhibit_not_made"),
    need_codes=("example_needed",),
    numbered=True,
    exhibits=True,
)
GENERAL = job.general(briefs.Kind(words="memo", needs="the question", questions={}))
MEMO = {"Memo.docx": b"PK memo", "result.json": {"documents": [{"file": "Memo.docx"}]}}
FLAGGED = {"documents": [{"file": "Memo.docx", "document_findings": [{"code": "rule_broken", "rule": 1}]}]}


class Ctx:
    """The runner's Ctx as the job uses it: each work run answers with the files the test scripted."""

    def __init__(self, *, runs: dict[str, dict[str, Any]], tmp: Path, second: dict[str, Any] | None = None) -> None:
        self.runs, self.tmp, self.second = runs, tmp, second
        self.blobs: dict[str, bytes] = {}
        self.brief_of: dict[str, str] = {}
        self.effects: list[dict[str, Any]] = []
        self.results: dict[str, Any] = {}
        (tmp / "rules.txt").write_text("1. [layout] Use the caption.\n")

    def inputs(self) -> dict[str, Any]:
        return {"matter": "M-1", "ask": "draft it"}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        return {"path": str(self.tmp / ("rules.txt" if target == "rules" else target))}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        if ref["size"] > MAX_KEPT_BYTES:  # as the runner does (core/kept.py ctx_kept): never read whole
            raise RuntimeError("a step reads a kept file of at most MAX_KEPT_BYTES bytes")
        return self.blobs[ref["sha256"]]

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **_: Any) -> dict[str, Any]:
        self.brief_of[call_key] = brief
        made = self.runs[call_key]
        files = [self.keep(n, d if isinstance(d, bytes) else json.dumps(d).encode()) for n, d in made.items()]
        return {"ok": True, "files": files, "usage_micros": 0}

    def answer(self, code: str) -> None:
        return None

    def second_note(self) -> dict[str, Any] | None:
        return self.second

    def result_of(self, step_id: str) -> Any:
        return self.results[step_id]

    def save(self, value: Any) -> None:
        self.saved = value

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self.effects.append(payload)

    def should_pause(self) -> bool:
        return False


def _through(spec: job.Spec, ctx: Ctx, kind: str = "legal_memo") -> Any:
    """Draft, check and file; the check's outcome, with the filings in ctx.effects when it was Done."""
    j = job.Job(spec, KINDS / kind)
    drafted = j.run_step("draft", ctx)
    assert isinstance(drafted, job.Done)
    ctx.results["draft"] = drafted.result
    checked = j.run_step("check", ctx)
    if isinstance(checked, job.Done):
        ctx.results["check"] = checked.result
        j.run_step("file", ctx)
    return checked


def _runs(draft: dict[str, Any], check: Any, recheck: Any = None) -> dict[str, dict[str, Any]]:
    again = recheck if recheck is not None else check
    return {
        "draft": draft,
        "check": {"check.json": check},
        "redraft": draft,
        "recheck": {"check.json": again},
        "holdfix": draft,
    }


def _note(ctx: Ctx) -> str:
    ref = next(p for p in ctx.effects if p["name"] == companion.NAME)
    return zipfile.ZipFile(io.BytesIO(ctx.blobs[ref["sha256"]])).read("word/document.xml").decode()


def test_1_a_fresh_drafts_note_is_filed_as_the_attorneys_notes(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(MEMO, FLAGGED), tmp=tmp_path)
    _through(GENERAL, ctx)
    assert next(p for p in ctx.effects if p["name"] == companion.NAME)["role"] == "attorney_notes"


def test_2_a_drafters_file_named_as_codes_note_is_dropped_and_codes_note_is_filed_once(tmp_path: Path) -> None:
    """A first draft's note is code's to write: a file the drafter names after it is never filed. (A
    revision takes its own path, documents/revise/flow.py, and carries the firm's note forward:
    test_revise_flow.py.)"""
    drafted = {**MEMO, companion.NAME: b"PK the drafter's own"}
    drafted["result.json"] = {"documents": [{"file": "Memo.docx"}, {"file": companion.NAME}]}
    ctx = Ctx(runs=_runs(drafted, FLAGGED), tmp=tmp_path)
    _through(GENERAL, ctx)
    notes = [p for p in ctx.effects if p["name"] == companion.NAME]
    assert len(notes) == 1 and "revises" not in notes[0]
    assert ctx.blobs[notes[0]["sha256"]] != b"PK the drafter's own"


def test_3_a_check_that_leaves_a_listed_document_out_is_unchecked_not_clean(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(MEMO, {"documents": []}), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert {f["code"] for f in checked.result["noted"]} == {"could_not_read"}


def test_4_a_kind_without_numbered_requests_keeps_findings_filed_under_requests(tmp_path: Path) -> None:
    rows = [{"request": "x", "findings": [{"code": "rule_broken", "rule": 1}]}]
    ctx = Ctx(runs=_runs(MEMO, {"documents": [{"file": "Memo.docx", "requests": rows}]}), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert [(f["request"], f["code"]) for f in checked.result["noted"]] == [(None, "rule_broken")]


def test_5_the_checkers_words_never_become_a_request_or_a_heading_in_the_note(tmp_path: Path) -> None:
    # A listed document that was never made now holds the job (test_a_listed_document_saved_under_another_name),
    # so the check's words about a file nobody listed are what could still reach a heading.
    drafted = {"Set.docx": b"PK", "result.json": {"documents": [{"file": "Set.docx", "requests": ["1"]}]}}
    stray = {"request": "Please read the whole set again", "findings": [{"code": "rule_broken"}]}
    flagged = [{"code": "rule_broken", "rule": 1}]
    check = {
        "documents": [
            {"file": "Set.docx", "requests": [{"request": "1", "verdict": "ok"}, stray], "document_findings": flagged},
            {"file": "Gone.docx", "requests": [{"request": "2", "findings": flagged}]},
        ]
    }
    ctx = Ctx(runs=_runs(drafted, check), tmp=tmp_path)
    _through(RESPONSES, ctx, "discovery_responses")
    said = _note(ctx)
    assert "Please read the whole set again" not in said and "Gone.docx" not in said


def test_6_a_string_where_a_list_belongs_is_not_read_letter_by_letter(tmp_path: Path) -> None:
    drafted = {"Set.docx": b"PK", "result.json": {"documents": [{"file": "Set.docx", "requests": "1-35"}]}}
    ctx = Ctx(runs=_runs(drafted, {"documents": []}), tmp=tmp_path)
    outcome = job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx)
    assert isinstance(outcome, job.NeedHelp) and outcome.tried == "no_request_list"


def test_7_a_word_file_result_json_leaves_out_is_never_filed(tmp_path: Path) -> None:
    drafted = {**MEMO, "Scratch.docx": b"PK unlisted"}
    ctx = Ctx(runs=_runs(drafted, {"documents": [{"file": "Memo.docx"}]}), tmp=tmp_path)
    _through(GENERAL, ctx)
    assert [p["name"] for p in ctx.effects] == ["Memo.docx"]


class PdfCtx(exhibit_support.Pdfs, Ctx):
    """The stand-in Ctx with the Doorway's two PDF reads (exhibit_support.py)."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.pdfs_setup(self.tmp)


def test_8_an_unusable_first_check_still_gives_a_missing_exhibit_its_one_revision(tmp_path: Path) -> None:
    # The first draft names Exhibit A and lists no pages for it; the revision lists them and code cuts it.
    named = {"documents": [{"file": "Set.docx", "requests": ["1"], "exhibits": ["A"]}]}
    pages = [
        {
            "exhibit": "A",
            "title": "MEDICAL RECORDS",
            "documents": [{"file": "102 Mesa Clinic Bill.pdf", "pages": [1, 2]}],
        }
    ]
    ok = {"documents": [{"file": "Set.docx", "requests": [{"request": "1", "verdict": "ok"}]}]}
    runs = {
        "draft": {"Set.docx": b"PK", "result.json": named},
        "check": {},  # no check.json: unusable
        "redraft": {"Set.docx": b"PK", "result.json": {**named, "exhibits": pages}},
        "recheck": {"check.json": ok},
    }
    ctx = PdfCtx(runs=runs, tmp=tmp_path)
    checked = _through(RESPONSES, ctx, "discovery_responses")
    assert isinstance(checked, job.Done) and checked.result["revised"] is True
    filed = sorted(p["name"] for p in ctx.effects)
    assert filed == [companion.NAME, "Exhibit A - MEDICAL RECORDS.pdf", "Set.docx"]
    assert {f["code"] for f in checked.result["noted"]} == {"exhibit_index_missing"}  # Set.docx has no index


def test_9_rule_true_is_no_rule_number(tmp_path: Path) -> None:
    check = {"documents": [{"file": "Memo.docx", "document_findings": [{"code": "rule_broken", "rule": True}]}]}
    ctx = Ctx(runs=_runs(MEMO, check), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert checked.result["noted"][0]["rule"] is None and "Rule 1" not in _note(ctx)


def test_a_file_name_that_is_not_a_string_makes_the_check_unusable_and_never_crashes(tmp_path: Path) -> None:
    check = {"documents": [{"file": ["Memo.docx"], "document_findings": []}]}
    ctx = Ctx(runs=_runs(MEMO, check), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert {f["code"] for f in checked.result["noted"]} == {"could_not_read"}


def test_a_listed_document_saved_under_another_name_holds_the_job_and_files_nothing(tmp_path: Path) -> None:
    listed = [{"file": "Responses RFA 1.docx", "requests": ["1"]}]
    drafted = {"Responses to RFA Set One.docx": b"PK", "result.json": {"documents": listed}}
    ctx = Ctx(runs=_runs(drafted, {"documents": []}), tmp=tmp_path)
    outcome = job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx)
    assert isinstance(outcome, job.NeedHelp) and outcome.tried == "listed_not_made" and ctx.effects == []


COUNTED = job.general(briefs.Kind(words="set", needs="the parties", questions={}, counted=True))
MARKED = companion.docx([], {}, {}, lead='<w:t xml:space="preserve">Special Interrogatory No. 1</w:t>')
CLEAN_SET = {"documents": [{"file": "Set.docx", "document_findings": []}]}


def test_word_markup_shown_as_text_gets_its_revisions_then_holds_the_job_unfiled(tmp_path: Path) -> None:
    drafted = {"Set.docx": MARKED, "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "markup_in_text" and ctx.effects == []
    assert ctx.saved["findings"][0]["code"] == "markup_in_text"  # it was sent back before holding
    assert "markup_in_text" in ctx.brief_of["holdfix"]  # the code-written round, from code's own findings


def test_a_hold_code_still_finds_after_the_revision_gets_one_more_code_written_revision(tmp_path: Path) -> None:
    marked = {"Set.docx": MARKED, "result.json": {"documents": [{"file": "Set.docx"}]}}
    fixed = {"Set.docx": b"PK plain", "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs={**_runs(marked, CLEAN_SET), "holdfix": fixed}, tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and [p["name"] for p in ctx.effects] == ["Set.docx"]
    assert set(ctx.brief_of) == {"draft", "check", "redraft", "recheck", "holdfix"}  # no agent asked about it


NOTE = {"note": "Save each document with python-docx before writing result.json.", "held": []}


def test_the_second_agents_note_reaches_the_draft_and_revision_briefs_never_a_check(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(MEMO, FLAGGED), tmp=tmp_path, second=NOTE)
    _through(GENERAL, ctx)
    assert NOTE["note"] in ctx.brief_of["draft"] and NOTE["note"] in ctx.brief_of["redraft"]
    assert NOTE["note"] not in ctx.brief_of["check"] and NOTE["note"] not in ctx.brief_of["recheck"]


def test_with_no_second_note_the_brief_is_as_it_was(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(MEMO, FLAGGED), tmp=tmp_path)
    _through(GENERAL, ctx)
    want = GENERAL.draft_brief(ask="draft it", answers={}, findings=[])
    assert ctx.brief_of["draft"] == want


def _held(ctx: Ctx, result: dict[str, Any]) -> dict[str, Any]:
    """The second agent's note with the result.json of the run it set aside, kept as the runner keeps it."""
    return {**NOTE, "held": [ctx.keep("out/draft-7/result.json", json.dumps(result).encode())]}


def test_a_rerun_the_second_agent_cleared_that_names_fewer_documents_is_held(tmp_path: Path) -> None:
    two = {"documents": [{"file": "Memo.docx"}, {"file": "Memo 2.docx"}]}
    ctx = Ctx(runs=_runs(MEMO, FLAGGED), tmp=tmp_path)
    ctx.second = _held(ctx, two)
    outcome = job.Job(GENERAL, KINDS / "legal_memo").run_step("draft", ctx)
    assert isinstance(outcome, job.NeedHelp) and outcome.stop_code == "shorter_than_held"
    assert outcome.tried == "documents 1 < 2"


def test_a_rerun_that_lists_fewer_requests_or_exhibits_than_the_held_run_is_held(tmp_path: Path) -> None:
    held = {"documents": [{"file": "Set.docx", "requests": ["1", "2"], "exhibits": ["Ex 1.pdf", "Ex 2.pdf"]}]}
    now = {"documents": [{"file": "Set.docx", "requests": ["1"], "exhibits": ["Ex 1.pdf"]}]}
    ctx = Ctx(runs={"draft": {"Set.docx": b"PK", "Ex 1.pdf": b"%PDF", "result.json": now}}, tmp=tmp_path)
    ctx.second = _held(ctx, held)
    outcome = job.Job(RESPONSES, KINDS / "discovery_responses").run_step("draft", ctx)
    assert isinstance(outcome, job.NeedHelp) and outcome.stop_code == "shorter_than_held"
    assert outcome.tried == "requests 1 < 2; exhibits 1 < 2"


def test_a_rerun_naming_as_much_as_the_held_run_goes_on(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(MEMO, FLAGGED), tmp=tmp_path)
    ctx.second = _held(ctx, MEMO["result.json"])
    assert isinstance(job.Job(GENERAL, KINDS / "legal_memo").run_step("draft", ctx), job.Done)


def test_each_drafting_kind_lets_the_second_agent_attend_a_failed_run_and_nothing_else() -> None:
    """A failed run, and a planned kind's failed check of its order's read (documents/planned.py), which the
    second agent may send back to the read once, as the planner's own kind does (work_order kind.toml)."""
    from workrunner.core.registry import Registry

    planned = {"discovery_set": ("work_failed", "order_check_failed")}
    kinds = ("discovery_responses", "discovery_set", "mediation_brief", "legal_memo", "depo_outline")
    for name in (*kinds, "pleadings_chart", "osc_response"):
        found = Registry([KINDS]).get(name)
        assert found is not None, name
        assert found.decl.second_stops == planned.get(name, ("work_failed",)), name
        assert "shorter_than_held" in found.decl.stops, name


def test_a_set_short_of_the_count_asked_is_revised_once_then_filed_with_the_shortfall_noted(tmp_path: Path) -> None:
    short = {"documents": [{"file": "Set.docx", "count_asked": 125, "count_written": 75}]}
    ctx = Ctx(runs=_runs({"Set.docx": b"PK set", "result.json": short}, CLEAN_SET), tmp=tmp_path)
    checked = _through(COUNTED, ctx, "discovery_set")
    assert isinstance(checked, job.Done) and checked.result["revised"] is True
    assert [f["code"] for f in checked.result["noted"]] == ["count_short"]
    assert sorted(p["name"] for p in ctx.effects) == [companion.NAME, "Set.docx"]


def test_the_general_check_always_writes_its_verdict_and_confirms_what_the_kind_adds() -> None:
    kind = briefs.Kind(words="set", needs="x", questions={}, check_also="Confirm the numbering.")
    said = briefs.check(kind, documents=[])
    assert "Confirm the numbering." in said and "Never end without it." in said


def test_a_propounded_set_for_one_of_several_named_parties_asks_rather_than_chooses() -> None:
    from workrunner.core.registry import load_plugin

    plugin = load_plugin(KINDS / "discovery_set" / "plugin.py", "_set_unclear_probe")
    said = plugin.JOB.spec.draft_brief(ask="special interrogatories to both defendants", answers={}, findings=[])
    assert 'do not choose: stop with "set_unclear"' in said and '"set_unclear" (' in said


def test_a_word_file_over_the_steps_read_ceiling_is_not_checked_for_markup_and_is_filed(tmp_path: Path) -> None:
    big = b"PK" + bytes(17 * 1024 * 1024)  # a brief with its photographs embedded
    drafted = {"Brief.docx": big, "result.json": {"documents": [{"file": "Brief.docx"}]}}
    clean = {"documents": [{"file": "Brief.docx", "document_findings": []}]}
    ctx = Ctx(runs=_runs(drafted, clean), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and [p["name"] for p in ctx.effects] == ["Brief.docx"]


def _word(text: str, creator: str = "", shape: str = "Text Box 1") -> bytes:
    """A minimal Word file: one paragraph, one drawing, its core properties."""
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    wp = 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
    body = (
        f"<w:document {w} {wp}><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p>"
        f'<w:p><w:r><w:drawing><wp:anchor><wp:docPr id="1" name="{shape}"/></wp:anchor></w:drawing></w:r></w:p>'
        "</w:body></w:document>"
    )
    core = (
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>{creator}</dc:creator></cp:coreProperties>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", body)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()


def test_what_of_ours_code_can_fix_in_a_word_file_is_fixed_before_filing_never_sent_back(tmp_path: Path) -> None:
    """python-docx names itself the author, and a shape named after us: both fixed by code, the draft filed."""
    from records_contract import file_marks

    made = _word("Plaintiff responds as follows.", creator="python-docx", shape="SMD Pleading Line Numbers")
    drafted = {"Set.docx": made, "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and "holdfix" not in ctx.brief_of
    filed = next(p for p in ctx.effects if p["name"] == "Set.docx")
    blob = ctx.blobs[filed["sha256"]]
    assert blob != made and file_marks.marks_in(blob) == []
    assert b'name="Pleading Line Numbers"' in zipfile.ZipFile(io.BytesIO(blob)).read("word/document.xml")


def test_our_name_in_a_word_files_text_gets_its_revision_then_holds_unfiled(tmp_path: Path) -> None:
    made = _word("Prepared by SMD Services for the firm")
    drafted = {"Set.docx": made, "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "internal_mark_in_file" and ctx.effects == []
    assert "internal_mark_in_file" in ctx.brief_of["holdfix"]


def test_a_broken_clause_is_named_by_its_rules_number_and_the_note_gives_the_whole_rule() -> None:
    """rules.txt prints a rule of several clauses on sub-lines (3a, 3b). FALSIFIER: take whole numbers alone and the
    finding names no rule, or the note prints an empty one."""
    from packs.law_ca.documents import verdicts

    rules = companion.rules_of("Head.\n\n1. [wording] One text.\n2. [layout]\n   2a. First.\n   2b. Second.\n")
    assert rules == {1: "One text.", 2: "First. Second."}
    for named, number in (
        (2, 2), ("2b", 2), ("2", 2), ("2B", 2), ("Rule 2b", 2), ("rule 2", 2), ("2(b)", 2), (" 2(B). ", 2),
        (True, None), ("the second", None), (None, None), ("2 pages", None), ("2-3", None), ("Rule", None),
    ):  # fmt: skip
        found = verdicts.finding(("rule_broken",), "Memo.docx", None, {"code": "rule_broken", "rule": named})
        assert found is not None and found["rule"] == number
    said = companion.lines([{"file": "Memo.docx", "code": "rule_broken", "rule": 2}], {"rule_broken": "Broken."}, rules)
    assert said[0][1].endswith("Rule 2: First. Second.")
