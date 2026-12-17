"""Coverage, stated dates, diagnosis codes and unrendered pages (2026-12-16: a 363-page chronology filed with ten
visits in nothing, 89 false "not confirmed" marks, a "could not be opened" with no reason and 92 Diagnostic
Highlights rows that were not diagnoses). Every value here is invented."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import cites, compose, coverage, diagnoses, finish, visit_steps
from packs.law_ca.tests import chron_support as cs
from packs.law_ca.tests import visit_support as vs
from workrunner.api import Done, NeedHelp
from workrunner_adapters import chron_pages
from workrunner_adapters.chron_records import ReadRefused, ToolFailed

# -- coverage: every page read as the client's ends somewhere --------------------------------------------------


def _drop_visits_of(monkeypatch: pytest.MonkeyPatch, file: str) -> None:
    """The cut loses every visit of ``file`` and names none of its pages: the pages land nowhere."""
    real = visit_steps.CUT.cut_records

    def cut(*a: Any, **k: Any) -> Any:
        got = real(*a, **k)
        kept = [v for v in got.visits if all(f != file for f, _p in v.pages)]
        return dataclasses.replace(got, visits=kept)

    monkeypatch.setattr(visit_steps.CUT, "cut_records", cut)


def test_a_clinic_notes_file_whose_pages_land_nowhere_holds_the_job_and_files_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _drop_visits_of(monkeypatch, vs.PT)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, NeedHelp) and outcome.stop_code == coverage.STOP, (step, outcome)
    assert "2 pages of 1 files" in str(outcome.tried) and vs.PT not in str(outcome.tried), "counts only"
    assert ctx.saved_value == {"unaccounted": [{"file": vs.PT, "page": 1}, {"file": vs.PT, "page": 2}]}
    assert ctx.effects == [], "nothing filed"


def test_the_same_pages_read_as_another_persons_are_set_aside_and_the_job_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _drop_visits_of(monkeypatch, vs.PT)

    def reader(batch: dict[str, Any]) -> dict[str, Any]:
        got = vs.read_answer(batch)
        for p in got["pages"]:
            if p["file"] == vs.PT:
                p |= {"patient": "Morgan Elsewhere", "birth_date": "02/03/1961"}
        return got

    ctx = vs.Ctx(tmp_path)
    ctx.read_answer = reader
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)


def _results(**over: Any) -> dict[str, Any]:
    """The step results the check reads, of a made-up two-file matter: one visit on clinic.pdf p. 1."""
    base: dict[str, Any] = {
        "pages": {"files": [{"file": "clinic.pdf", "pages": [{"page": 1}, {"page": 2}]},
                            {"file": "statement.pdf", "pages": [{"page": 1}]}],
                  "bills": [], "unshown": []},
        "whose": {"verdicts": {"clinic.pdf#1": {"verdict": "client"}, "clinic.pdf#2": {"verdict": "client"},
                               "statement.pdf#1": {"verdict": "client"}}, "left_out": [], "unreported_kept": []},
        "visits": {"visits": [{"vid": "v001", "date": "2024-11-05", "facility": "Clinic", "pages": [["clinic.pdf", 1]],
                               "cited": [], "kept_pages": []}], "residual": []},
        "measure": {"entries": [{"id": "v001"}]},
        "cite": {"rows": [{"entries": ["v001"], "cites": [{"file": "clinic.pdf", "page": 1}]}], "not_written": [],
                 "billing": [], "unshown": []},
        "exhibits": {"exhibits": [{"pages": [["clinic.pdf", 1], ["clinic.pdf", 2]]}], "too_large": []},
    }  # fmt: skip
    for k, v in over.items():
        base[k] = {**base[k], **v}
    return base


def test_a_statement_page_with_its_billed_line_on_the_worksheet_is_accounted_and_one_without_is_not() -> None:
    assert coverage.unaccounted(_results(), []) == [{"file": "statement.pdf", "page": 1}]
    billed = _results(cite={"billing": [{"file": "statement.pdf", "page": 1, "amount_cents": 21000}]})
    assert coverage.unaccounted(billed, []) == []


def test_a_page_set_aside_as_a_duplicate_or_named_in_the_notes_is_never_counted() -> None:
    # A duplicate is a file not read: it has no verdict, so it is not the client's read page.
    dup = _results(pages={"files": [{"file": "clinic.pdf", "pages": [{"page": 1}, {"page": 2}]}]},
                   whose={"verdicts": {"clinic.pdf#1": {"verdict": "client"}, "clinic.pdf#2": {"verdict": "client"}}})  # fmt: skip
    assert coverage.unaccounted(dup, []) == []
    noted = [{"file": "statement.pdf", "page": 1, "code": "nonrecord"}]
    assert coverage.unaccounted(_results(), noted) == []


def test_a_visit_given_no_entry_is_accounted_only_when_the_notes_name_it() -> None:
    lost = _results(visits={"visits": [{"vid": "v009", "date": "2024-12-01", "facility": "Clinic",
                                        "pages": [["statement.pdf", 1]], "cited": [], "kept_pages": []}]})  # fmt: skip
    lost["cite"]["rows"] = []
    lost["exhibits"]["exhibits"] = []
    lost["measure"]["entries"] = []
    assert {x["file"] for x in coverage.unaccounted(lost, [])} == {"clinic.pdf", "statement.pdf"}
    lost["cite"]["not_written"] = [{"date": "2024-12-01", "provider": "Clinic"}]
    assert coverage.unaccounted(lost, []) == [{"file": "clinic.pdf", "page": 1}, {"file": "clinic.pdf", "page": 2}]


# -- a date the summary states is confirmed by the page printing it --------------------------------------------


class _Src:
    """finish.Pages as check_value reads it: one page, its text, and what its image read saw."""

    def __init__(self, text: str | None, seen: dict[str, Any] | None) -> None:
        self.pages = {"followup.pdf#3": type("P", (), {"has_text": text is not None})()}
        self._text, self.seen = text, ({"followup.pdf#3": seen} if seen is not None else {})

    def text(self, _k: str) -> str | None:
        return self._text

    def unshown_keys(self) -> set[str]:
        return set()


def _stated(value: str, summary: str) -> dict[str, Any]:
    got = finish._fact_field(value, summary)
    assert got is not None
    return {"field": got[0], "written": got[1], "file": "followup.pdf", "page": 3}


def test_an_mri_date_a_follow_up_note_states_stands_when_the_page_prints_it() -> None:
    planned = _stated("02/14/2025", "Reviewed the MRI of 02/14/2025 per referral; neck pain improving.")
    assert planned["field"] == cites.STATED_DATE
    text = "Follow-up visit 03/22/2025. MRI 02/14/2025 per referral: no herniation."
    assert finish.check_value(_Src(text, None), planned)["outcome"] == "stands"  # type: ignore[arg-type]
    # A scanned page: the image read labels the date as another kind (not the date of service); it still stands.
    seen = {"service_dates": [{"date": "03/22/2025"}], "other_dates": [{"date": "02/14/2025", "kind": "other"}]}
    assert finish.check_value(_Src(None, seen), planned)["outcome"] == "stands"  # type: ignore[arg-type]
    # A date the page does not print is still marked.
    missing = _stated("01/30/2025", "An MRI on 01/30/2025.")
    assert finish.check_value(_Src(text, None), missing)["outcome"] == "unconfirmed"  # type: ignore[arg-type]


def test_the_rows_visit_date_is_still_held_to_the_pages_date_of_service() -> None:
    seen = {"service_dates": [{"date": "03/22/2025"}], "other_dates": [{"date": "02/14/2025", "kind": "other"}]}
    assert cites.judge_seen("date", "2025-02-14", True, set(), seen)["outcome"] == "unconfirmed"
    assert cites.judge_seen("date", "2025-03-22", True, set(), seen)["outcome"] == "stands"


# -- the Diagnostic Highlights takes only codes stated as diagnoses --------------------------------------------


@pytest.mark.parametrize(
    "text", ["Vitamin B12 deficiency noted on labs.", "T12 compression deformity on imaging.", "Tramadol Q12h prn.",
             "Assessment: B12 deficiency", "Impression: mild T11-T12 wedging"],
)  # fmt: skip
def test_a_codes_shape_that_is_a_vitamin_a_vertebra_or_a_dosing_interval_gives_no_row(text: str) -> None:
    assert diagnoses.from_paragraphs([("Findings", text)]) == set()
    assert diagnoses.from_rows({"v1": [{"cat": "impression", "fact": text}]}) == set()


def test_a_labelled_code_gives_one_row_each() -> None:
    said = [("Findings", "Dx: M54.2"), ("Recommendations", "Assessment: S13.4XXA, follow up as needed.")]
    assert diagnoses.from_paragraphs(said) == {"M54.2", "S13.4XXA"}
    rows = [{"cat": "impression", "fact": "Cervicalgia (M54.2)"}, {"cat": "plan", "fact": "Recheck B12 in 3 months"}]
    assert diagnoses.from_rows({"v1": rows}) == {"M54.2"}


@pytest.mark.parametrize(
    ("text", "codes"),
    [("Dx: I10 Essential hypertension", {"I10"}), ("Impression: M54.5 Low back pain; S13.4XXA", {"M54.5", "S13.4XXA"}),
     ("Assessment: E11.9 Type 2 diabetes, I10 Hypertension", {"E11.9", "I10"})],
)  # fmt: skip
def test_a_code_written_with_its_description_is_taken(text: str, codes: set[str]) -> None:
    assert diagnoses.from_paragraphs([("Findings", text)]) == codes
    assert diagnoses.from_rows({"v1": [{"cat": "impression", "fact": text}]}) == codes


def test_a_composed_chronology_states_codes_only_from_diagnoses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    impression = {"cat": "impression", "fact": "cervicalgia, Dx: M54.2"}
    other = {"cat": "plan", "fact": "check B12 level and recheck in 2 weeks"}
    monkeypatch.setattr(vs, "FACTS", {**vs.FACTS, (vs.ED, 2): [*vs.FACTS[(vs.ED, 2)], impression, other]})
    ctx = vs.Ctx(tmp_path)
    vs.measure_passes(ctx)  # the stand-in readers judge the made-up matter; the measure is not this test's subject
    assert cs.run(ctx, until="exhibits")[0] == "exhibits"
    ctx.step, ctx.allowed_inputs = "compose", ("matter", "client_name", "client_birth_date")
    ctx.allowed_after = ("library", "pages", "whose", "visits", "merge", "revise", "check", "measure", "cite",
                         "exhibits")  # fmt: skip
    got = compose.content(ctx, cs.SHORT_FORM_BASE, None)  # type: ignore[arg-type]
    assert got["icd_codes"] == ["M54.2"]
    assert "B12" in got["icd_stated"], "a code's shape is still known, for a description to name"


# -- a page that fails to render ------------------------------------------------------------------------------


class _Tools:
    def __init__(self, fails: int) -> None:
        self.fails, self.calls = fails, 0

    def render(self, _pdf: Path, _page: int, dest: Path) -> None:
        self.calls += 1
        if self.calls <= self.fails:
            raise ToolFailed(f"pdftoppm exit {self.calls}")
        dest.write_bytes(b"\xff\xd8 a page")


def _records(tmp: Path) -> Path:
    records = tmp / "records"
    records.mkdir()
    (records / "scan.pdf").write_bytes(b"%PDF-1.4 a scan")
    row = {"file": "scan.pdf", "file_id": "f-77", "page_count": 2, "pages": [{"page": 1}, {"page": 2}]}
    (records / "manifest.json").write_text(json.dumps({"files": [row]}))
    (records / ".index.json").write_text(json.dumps({"f-77": str(records / "scan.pdf")}))
    return records


def test_a_page_that_fails_to_render_once_is_rendered_on_the_second_try(tmp_path: Path) -> None:
    tools = _Tools(fails=1)
    got = chron_pages.page_image(_records(tmp_path), tmp_path / "pics", "scan.pdf", 2, tools)  # type: ignore[arg-type]
    assert got.read_bytes() == b"\xff\xd8 a page" and tools.calls == 2


def test_a_page_that_fails_twice_is_refused_with_both_reasons_and_the_step_keeps_them(tmp_path: Path) -> None:
    tools = _Tools(fails=2)
    with pytest.raises(ReadRefused) as err:
        chron_pages.page_image(_records(tmp_path), tmp_path / "pics", "scan.pdf", 2, tools)  # type: ignore[arg-type]
    refused = str(err.value)
    assert "page_unrenderable" in refused and "exit 1" in refused and "exit 2" in refused and tools.calls == 2

    class Refusing(vs.Ctx):
        def read(self, target: str, query: dict[str, Any]) -> Any:
            if target == "page_image" and (query["file"], query["page"]) == (vs.ED, 1):
                raise ValueError(refused)
            return super().read(target, query)

    (tmp_path / "job").mkdir()
    ctx = Refusing(tmp_path / "job")
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    unshown = ctx.results["cite"]["unshown"]
    assert [(u["file"], u["page"], u["text_checked"]) for u in unshown] == [(vs.ED, 1, True)]
    assert "exit 1" in unshown[0]["reason"] and "exit 2" in unshown[0]["reason"]
    # Its text layer was read instead: the row's date printed there stands, never marked for want of a picture.
    ed_date = [c for c in ctx.results["cite"]["checks"] if (c["file"], c["page"], c["field"]) == (vs.ED, 1, "date")]
    assert ed_date and all(c["outcome"] == "stands" for c in ed_date)


# -- billing material never holds the job (review 2026-12-16) -------------------------------------------------


def _no_billed_lines(ctx: cs.Ctx, unread: bool) -> None:
    """The records run reads no charge from the bill file: none at all, or every amount unreadable."""
    base = cs.reader("new")

    def reader(batch: dict[str, Any]) -> dict[str, Any]:
        got = base(batch)
        lines, got["billing"] = got["billing"], []
        if unread:
            got["billing"] = [{**b, "amount": "illegible"} for b in lines]
        return got

    ctx.read_answer = reader


@pytest.mark.parametrize("unread", [False, True], ids=["payments_only", "amounts_unreadable"])
def test_a_bill_file_with_no_charge_read_is_named_not_held(tmp_path: Path, unread: bool) -> None:
    ctx = cs.Ctx(tmp_path)
    _no_billed_lines(ctx, unread)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    notes = cs.text_of(cs.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Saguaro_Valley_Billing.pdf" in notes, "the bill's pages are named in the notes"


def test_a_billing_page_the_cut_found_in_a_clinic_file_is_left_out_as_billing() -> None:
    results = _results(visits={"residual": [["statement.pdf", 1, "billing"]]})
    assert coverage.unaccounted(results, []) == []
    assert coverage.billing_left_out(results) == [{"file": "statement.pdf", "page": 1, "code": "billing"}]
    unread = _results(whose={"unread_billing": [{"file": "statement.pdf", "page": 1, "unread": "21O.OO"}]})
    assert coverage.unaccounted(unread, []) == [] and coverage.billing_left_out(unread) == []


def test_a_care_page_that_lands_nowhere_still_holds_beside_billing() -> None:
    results = _results(visits={"residual": [["statement.pdf", 1, "billing"]]})
    results["exhibits"]["exhibits"] = [{"pages": [["clinic.pdf", 1]]}]
    assert coverage.unaccounted(results, []) == [{"file": "clinic.pdf", "page": 2}]


# -- diagnosis codes in any case, after an explicit label ------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "codes"),
    [("ICD-10: R51 headache", {"R51"}), ("Assessment: s13.4xxa", {"S13.4XXA"}), ("ICD-10: M5412", {"M54.12"}),
     ("Diagnosis: cervicalgia (m54.2)", {"M54.2"}), ("ICD-10-CM: S134XXA, M5412 Cervicalgia", {"S13.4XXA", "M54.12"})],
)  # fmt: skip
def test_a_code_after_an_explicit_label_is_taken_in_any_case(text: str, codes: set[str]) -> None:
    assert diagnoses.from_paragraphs([("Findings", text)]) == codes
    assert diagnoses.from_rows({"v1": [{"cat": "impression", "fact": text}]}) == codes


@pytest.mark.parametrize("text", ["L4-L5 disc bulge", "C5-C6 narrowing", "T2 signal change", "q12h", "Dx: M5412"])
def test_spinal_levels_sequences_intervals_and_an_undotted_code_without_an_icd_label_give_none(text: str) -> None:
    assert diagnoses.from_paragraphs([("Diagnoses", text)]) == set()
    assert diagnoses.from_rows({"v1": [{"cat": "impression", "fact": text}]}) == set()


# -- second review: never more aggressive than before when a rule is unsure ------------------------------------


def test_a_bill_file_the_cut_never_took_is_billing_and_one_it_took_is_judged_by_the_cut() -> None:
    # Main's cut never cuts a bill-sorted file: every page of it is the worksheet's, named in the notes as billing.
    uncut = _results(pages={"bills": ["statement.pdf"]})
    assert coverage.unaccounted(uncut, []) == []
    assert coverage.billing_left_out(uncut) == [{"file": "statement.pdf", "page": 1, "code": "billing"}]
    # A cut that took the page into a visit judges it as care: a visit with no entry and no note line still holds.
    taken = _results(pages={"bills": ["statement.pdf"]})
    taken["visits"]["visits"].append({"vid": "v002", "date": "2024-12-02", "facility": "Clinic",
                                      "pages": [["statement.pdf", 1]], "cited": [], "kept_pages": []})  # fmt: skip
    assert coverage.unaccounted(taken, []) == [{"file": "statement.pdf", "page": 1}]
    assert coverage.billing_left_out(taken) == []


def test_an_undated_row_or_a_visit_not_written_is_counted_for_the_hold() -> None:
    cite = {"rows": [{"date": "2024-11-05"}, {"date": None}, {"date": None}], "not_written": [{"date": None}]}
    assert coverage.undated(cite) == (2, 1)
    assert coverage.undated({"rows": [{"date": "2024-11-05"}], "not_written": []}) == (0, 0)
    assert coverage.undated_reason(2, 1) == "2 entries have no visit date and 1 visits were not written"


def test_a_chronology_with_an_entry_under_no_date_holds_for_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two pages of care printing no date, standing alone: the cut makes an undated visit of them.
    alone = vs.PICTURE_TEXT.replace("Daily Treatment Notes (continued)", "HOME CARE INSTRUCTIONS")
    monkeypatch.setattr(vs, "PICTURE_TEXT", alone)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, NeedHelp) and outcome.stop_code == coverage.UNDATED
    assert ctx.effects == [] and vs.PT not in outcome.tried


@pytest.mark.parametrize(
    "text",
    ["Dx: B12 deficiency", "Dx: T12 compression fracture", "Diagnoses: cervical strain, T12 fracture",
     "Dx: H12 Hospital 12", "Dx: R51 headache", "Dx: T11 Vertebral Body Fracture", "Diagnosis: L4 radiculopathy"],
)  # fmt: skip
def test_a_dotless_shape_after_dx_with_no_icd_label_is_not_taken_unless_it_reads_as_a_code(text: str) -> None:
    assert diagnoses.from_paragraphs([("Findings", text)]) == set()
    assert diagnoses.from_rows({"v1": [{"cat": "impression", "fact": text}]}) == set()


def test_a_dotted_code_beside_a_shape_keeps_only_the_code() -> None:
    assert diagnoses.from_paragraphs([("Findings", "Dx: Cervicalgia (M54.2), C56 disc")]) == {"M54.2"}
