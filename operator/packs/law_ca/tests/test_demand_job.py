"""The demand kind's steps end to end against a stand-in Ctx (packs/law_ca/demand/job.py, steps.py): the three
paths, the lay-out's stops, the library question, the wall on transcribed pages, code's fill, its holds and
the filing. Made-up names only."""

from __future__ import annotations

import io
import json
import tomllib
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca import wordxml
from packs.law_ca.demand import checks, fill, job, steps
from packs.law_ca.demand.job import DemandJob
from packs.law_ca.documents import code_checks
from packs.law_ca.tests import demand_support as ds
from workrunner.api import Ask, Done, NeedHelp

CLEAN = {"documents": [{"file": ds.NAMES["demand"], "document_findings": []}]}


def _job() -> DemandJob:
    return DemandJob(job.spec(), ds.KIND_DIR)


def _runs(letter: bytes | None = None, bills: dict[str, Any] | None = None, check: Any = CLEAN) -> dict[str, Any]:
    made = {
        ds.NAMES["demand"]: letter or ds.good_letter(),
        "result.json": {"documents": [{"file": ds.NAMES["demand"]}]},
    }
    read = bills or ds.bills_read()
    return {
        "transcribe": {"doc-scan.txt": b"[p.1]\nA transcribed page of a carrier letter.\n"},
        "bills:1:1": {"bills.json": read}, "bills:1:2": {"bills.json": read},
        "draft": made, "check": {"check.json": check}, "redraft": made, "recheck": {"check.json": check},
        "holdfix": made,
    }  # fmt: skip


def _filed(ctx: ds.Ctx) -> dict[str, str | None]:
    return {p["name"]: p.get("role") for p in ctx.effects}


def test_a_demand_is_filed_with_its_gap_audit_each_under_codes_name_and_role(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    out = ds.run_all(ctx, _job())
    assert isinstance(out, Done), out
    filed = _filed(ctx)
    assert filed[ds.NAMES["demand"]] == "demand" and filed[ds.NAMES["gap_audit"]] == "gap_audit"
    assert filed[ds.NAMES["attorney_notes"]] == "attorney_notes"  # the blank claim number is noted
    assert ctx.calls == ["transcribe", "bills:1:1", "bills:1:2", "draft", "check"]


def test_codes_fill_writes_the_record_and_leaves_a_blank_for_a_field_it_lacks(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    ds.run_all(ctx, _job())
    letter = next(p for p in ctx.effects if p.get("role") == "demand")
    text = wordxml.text_of(wordxml.read_xml(ctx.blobs[letter["sha256"]]))
    assert "Re: Example Client; Claim number " + fill.BLANK in text and "FULL AVAILABLE POLICY LIMITS" in text
    assert ctx.results["draft"]["fill"]["blank"] == ["claim_number"]


def test_no_run_ever_reads_a_walled_documents_text(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    ds.run_all(ctx, _job())
    for key, reads in ctx.reads_of.items():
        for r in reads:
            if "sha256" in r:
                assert b"kept her awake" not in ctx.blobs[r["sha256"]], key
            else:
                # The firm's base, examples and rules, and the scanned pages alone: never the matter's own files.
                scan = r["source"] == steps.LAYOUT and r["query"].get("part") == "scan"
                assert scan or r["source"] in ("firm_base", "examples", "rules"), (key, r["source"])


def test_a_transcribed_printed_email_between_firm_and_client_is_walled(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    runs = _runs()
    head = "[p.1]\nFrom: atty@firm.example\nSent: Monday\nTo: client@mail.example\nSubject: Your case\n\nWords."
    runs["transcribe"] = {"doc-scan.txt": head.encode()}
    ctx = ds.Ctx(tmp_path, runs)
    ds.run_all(ctx, _job(), until="wall")
    walled = ctx.results["wall"]["walled"]
    assert [w["name"] for w in walled] == ["Email to client.msg", "Scanned page.pdf"]
    assert walled[1]["reason"].startswith("printed email: between the firm")
    assert "Scanned page.pdf" not in [d["name"] for d in ctx.results["wall"]["docs"]]


def test_a_document_with_no_text_after_transcription_is_held_out_not_read(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    (tmp_path / "layout" / "text" / "doc-scan.txt").write_text("[p.1]\n\n[p.2]\n\n")
    runs = _runs()
    runs["transcribe"] = {"doc-scan.txt": b"[p.1]\n"}
    ctx = ds.Ctx(tmp_path, runs)
    ds.run_all(ctx, _job())
    assert ctx.results["wall"]["not_read"] == ["Scanned page.pdf"]
    gap = next(p for p in ctx.effects if p.get("role") == "gap_audit")
    xml = zipfile.ZipFile(io.BytesIO(ctx.blobs[gap["sha256"]])).read("word/document.xml").decode()
    assert "Held out, not read" in xml and "Scanned page.pdf: no readable text" in xml
    assert "1 files have no readable text" in xml


def test_the_gap_audit_names_a_referred_provider_with_no_records(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    ds.run_all(ctx, _job())
    assert [r["provider"] for r in ctx.results["gap"]["rows"]] == ["Example Spine Group"]


def test_the_gap_audit_alone_drafts_nothing_and_asks_for_no_example(tmp_path: Path) -> None:
    ds.lay_out(tmp_path, signer=None, variant=None)
    ctx = ds.Ctx(tmp_path, _runs(), wants=["gap_audit"], library=0)
    assert isinstance(ds.run_all(ctx, _job()), Done)
    assert _filed(ctx) == {ds.NAMES["gap_audit"]: "gap_audit"}
    assert "draft" not in ctx.calls and "check" not in ctx.calls


def test_a_demand_with_no_example_in_its_variants_slot_is_held_for_smd_before_any_paid_run(tmp_path: Path) -> None:
    """A litigation demand whose slot is empty: held for SMD (library_empty), never a question to the firm."""
    ds.lay_out(tmp_path, variant="litigation")
    ctx = ds.Ctx(tmp_path, _runs(), library=0)
    out = ds.run_all(ctx, _job())
    assert isinstance(out, NeedHelp) and out.stop_code == "library_empty" and ctx.calls == []
    assert "demand_letter.litigation" in out.tried and not isinstance(out, Ask)


@pytest.mark.parametrize("code", steps.LAYOUT_STOPS)
def test_each_layout_stop_is_the_jobs_stop_before_anything_is_paid(tmp_path: Path, code: str) -> None:
    ds.lay_out(tmp_path, stop={"code": code, "said": f"{code}: made up"})
    ctx = ds.Ctx(tmp_path, {})
    out = ds.run_all(ctx, _job())
    assert isinstance(out, NeedHelp) and out.stop_code == code and ctx.calls == []


def test_a_layout_of_another_version_is_unusable(tmp_path: Path) -> None:
    ds.lay_out(tmp_path, version=2)
    out = ds.run_all(ds.Ctx(tmp_path, {}), _job())
    assert isinstance(out, NeedHelp) and out.stop_code == steps.LAYOUT_UNUSABLE


COVERAGE = "# Coverage Posture Report: matter 100001\n\n| Need | Shown? | What |\n|---|---|---|\n| A | No | x |\n"


def test_a_file_that_cannot_carry_a_demand_files_codes_report_after_one_check(tmp_path: Path) -> None:
    ds.lay_out(tmp_path, coverage_md=COVERAGE)
    ctx = ds.Ctx(tmp_path, {"coverage-check": {"check.json": {"disputed": False, "lines": []}}})
    assert isinstance(ds.run_all(ctx, _job()), Done)
    assert _filed(ctx) == {ds.NAMES["coverage_report"]: "coverage_report"} and ctx.calls == ["coverage-check"]


def test_a_coverage_report_the_check_disputes_is_never_filed(tmp_path: Path) -> None:
    ds.lay_out(tmp_path, coverage_md=COVERAGE)
    lines = [{"line": "| A | No | x |", "why": "the letter reserves rights; it denies nothing"}]
    ctx = ds.Ctx(tmp_path, {"coverage-check": {"check.json": {"disputed": True, "lines": lines}}})
    out = ds.run_all(ctx, _job())
    assert isinstance(out, NeedHelp) and out.stop_code == job.COVERAGE_DISPUTED and ctx.effects == []


def test_a_letter_codes_checks_refuse_twice_is_held_on_its_own_code(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    bad = ds.letter("[CLIENT] [DATE OF LOSS] [CLAIM NUMBER] [CARRIER] [ADDRESSEE] [SIGNER] [DEMAND FIGURE]",
                    "Example Imaging $1,200.00, total $1,200.00 and a further $9,999.00.")  # fmt: skip
    ctx = ds.Ctx(tmp_path, _runs(letter=bad))
    out = ds.run_all(ctx, _job())
    assert isinstance(out, NeedHelp) and out.stop_code == checks.AMOUNT_NOT_ADMITTED and ctx.effects == []
    assert ctx.calls[-2:] == ["recheck", "holdfix"]


def test_a_disputed_bill_amount_is_a_note_line_and_not_in_the_bills_table_handed_over(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    runs = _runs()
    runs["bills:1:2"] = {"bills.json": ds.bills_read("$1,250.00")}
    no_bill = ds.letter("[CLIENT] [DATE OF LOSS] [CLAIM NUMBER] [CARRIER] [ADDRESSEE] [SIGNER] [DEMAND FIGURE]")
    runs["draft"][ds.NAMES["demand"]] = no_bill
    ctx = ds.Ctx(tmp_path, runs)
    assert isinstance(ds.run_all(ctx, _job()), Done)
    assert [n["code"] for n in ctx.results["draft"]["code_notes"]] == ["record_field_blank", "bill_amount_disputed"]
    matter = next(r for r in ctx.reads_of["draft"] if r.get("name") == "matter.json")
    table = json.loads(ctx.blobs[matter["sha256"]])["bills_table"]
    assert "(no admitted amount: leave a highlighted blank)" in table[1] and table[-1] == "TOTAL | | $0.00 |"


# -- the declaration covers every code the code can give -------------------------------------------------


def _declared() -> dict[str, Any]:
    return tomllib.loads((ds.KIND_DIR / "kind.toml").read_text())


def test_every_stop_the_kind_can_give_is_declared() -> None:
    stops = set(_declared()["stops"])
    can = {*steps.LAYOUT_STOPS, steps.LAYOUT_UNUSABLE, steps.WORK_FAILED, job.COVERAGE_DISPUTED,
           job.FILL_UNREADABLE, *checks.HOLD, "markup_in_text", "placeholder_in_paper", "draft_check_failed",
           "shorter_than_held"}  # fmt: skip
    assert can <= stops, sorted(can - stops)


def test_every_note_code_has_its_sentence() -> None:
    notes = set(tomllib.loads((ds.KIND_DIR / "notes.toml").read_text())["notes"])
    assert set(job.spec().note_codes) <= notes, sorted(set(job.spec().note_codes) - notes)


def test_the_draft_and_check_steps_cover_their_most_runs() -> None:
    from packs.law_ca.documents import job as documents

    limits = {s["id"]: s["timeout_s"] for s in _declared()["step"]}
    assert limits["draft"] >= documents.RUN_TIMEOUT_S + documents.STEP_MARGIN_S
    assert limits["check"] >= len(documents.CHECK_RUNS) * documents.RUN_TIMEOUT_S + documents.STEP_MARGIN_S


def test_a_document_the_drafter_makes_beyond_the_letter_is_never_checked_or_filed(tmp_path: Path) -> None:
    """Only the letter, under the name code gave it, goes on: an extra Word file the drafter lists has had none of
    code's checks (the wall, the amounts, the fields), so it is neither handed to the check nor filed."""
    ds.lay_out(tmp_path)
    runs = _runs()
    extra = ds.letter("A summary quoting the client: the pain kept her awake every single night for weeks.")
    for key in ("draft", "redraft", "holdfix"):
        runs[key] = {
            ds.NAMES["demand"]: ds.good_letter(), "Summary.docx": extra,
            "result.json": {"documents": [{"file": ds.NAMES["demand"]}, {"file": "Summary.docx"}]},
        }  # fmt: skip
    ctx = ds.Ctx(tmp_path, runs)
    assert isinstance(ds.run_all(ctx, _job()), Done)
    assert "Summary.docx" not in _filed(ctx)
    assert "Summary.docx" not in ctx.briefs["check"]
    assert all(r.get("name") != "draft/Summary.docx" for r in ctx.reads_of["check"])


def test_a_transcription_that_leaves_out_a_file_stops_before_any_page_goes_unread(tmp_path: Path) -> None:
    """A page with no text layer that the run did not transcribe would be read as blank: the bills and the gap
    audit would pass over it with nothing said. So a file missing from the run stops the job for SMD."""
    ds.lay_out(tmp_path)
    runs = _runs()
    runs["transcribe"] = {"other.txt": b"[p.1]\nsomething\n"}
    ctx = ds.Ctx(tmp_path, runs)
    out = ds.run_all(ctx, _job())
    assert isinstance(out, NeedHelp) and out.stop_code == steps.WORK_FAILED and ctx.calls == ["transcribe"]
    assert ctx.effects == []


# -- the letter in the firm's own format, by the one writer and strict.py's rule every kind has (#4523) -------


def _old_template_letter() -> bytes:
    """The demand the drafter makes, as our old template formatted it: 11 pt, no spacing or indents."""
    from packs.law_ca.tests.test_format_check import _docx

    rpr = '<w:rPr><w:sz w:val="22"/></w:rPr>'
    paras = code_checks.paragraphs(ds.good_letter()) or []
    return _docx("".join(f'<w:p><w:pPr/><w:r>{rpr}<w:t xml:space="preserve">{p}</w:t></w:r></w:p>' for p in paras))


def test_a_demand_comes_out_in_the_firms_own_demand_format_words_unchanged(tmp_path: Path) -> None:
    """A demand drafted in our old template's format, from an invented firm demand of its variant: the filed
    letter keeps every word code filled in, and every paragraph's formatting is the firm example's (strict.py's
    rule finds no offender). The example comes from the variant's own slot (format.toml names them per variant)."""
    from packs.law_ca.documents import format_strict
    from packs.law_ca.tests.test_format_kinds import FIXTURES, _texts, _word

    example = _word(FIXTURES / "demand_letter", "pre_suit/example.xml")
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "1-example.docx").write_bytes(example)
    drafted = _old_template_letter()
    ctx = ds.Ctx(tmp_path, _runs(letter=drafted))
    ds.lay_out(tmp_path)
    assert isinstance(ds.run_all(ctx, _job()), Done)
    filed = ctx.blobs[next(p for p in ctx.effects if p["name"] == ds.NAMES["demand"])["sha256"]]
    lib = format_strict.library([example])
    assert format_strict.offenders(drafted, lib.ref)[0] != {}  # the rule can fail: the draft is not the firm's
    assert format_strict.offenders(filed, lib.ref)[0] == {}
    filled, _report = fill.fill(drafted, dict(ds.RECORD))
    assert _texts(filed) == _texts(filled)
    assert ("examples", {"matter": "100001", "slot": "demand_letter.pre_suit"}) in ctx.asked
