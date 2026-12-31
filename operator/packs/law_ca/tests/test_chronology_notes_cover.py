"""Coverage and unrendered pages (2026-12-16: a 363-page chronology filed with ten visits in nothing, and a
"could not be opened" with no reason). Every value here is invented."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import coverage, visit_steps
from packs.law_ca.tests import chron_support as cs
from packs.law_ca.tests import visit_support as vs
from packs.law_ca.tests.test_chronology_also_image import _mark
from document_deliverables.runs.api import Done, NeedHelp
from document_deliverables.support import chron_pages
from document_deliverables.support.chron_records import ReadRefused, ToolFailed

# -- coverage: every page read as the client's ends somewhere --------------------------------------------------


def _drop_visits_of(monkeypatch: pytest.MonkeyPatch, file: str) -> None:
    """The cut loses every visit of ``file`` and names none of its pages: the pages land nowhere."""
    real = visit_steps.CUT.cut_records

    def cut(*a: Any, **k: Any) -> Any:
        got = real(*a, **k)
        kept = [v for v in got.visits if all(f != file for f, _p in v.pages)]
        return dataclasses.replace(got, visits=kept)

    monkeypatch.setattr(visit_steps.CUT, "cut_records", cut)


def test_a_clinic_notes_file_whose_pages_land_nowhere_holds_the_task_and_files_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _drop_visits_of(monkeypatch, vs.PT)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, NeedHelp) and outcome.stop_code == coverage.STOP, (step, outcome)
    assert "2 pages of 1 files" in str(outcome.tried) and vs.PT not in str(outcome.tried), "counts only"
    assert ctx.saved_value == {"unaccounted": [{"file": vs.PT, "page": 1}, {"file": vs.PT, "page": 2}]}
    assert ctx.effects == [], "nothing filed"


def test_a_visits_result_saved_before_copies_were_recorded_does_not_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job in flight at release kept a visits result with no copies list: its lost-looking pages may be copies the
    cut set aside, so the hold waits for a result that records them, and the job files as before the hold."""
    _drop_visits_of(monkeypatch, vs.PT)
    real = visit_steps.visits_step

    def old_result(*a: Any, **k: Any) -> Any:
        got = real(*a, **k)
        return Done({k2: v for k2, v in got.result.items() if k2 != "copies"}) if isinstance(got, Done) else got

    monkeypatch.setattr(visit_steps, "visits_step", old_result)
    step, outcome = cs.run(vs.Ctx(tmp_path))
    assert not (isinstance(outcome, NeedHelp) and outcome.stop_code == coverage.STOP), (step, outcome)


def test_a_lost_page_read_by_its_layer_alone_still_holds_the_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the note that its image was not read counts as the page's place, and its lost visit files unseen."""
    _drop_visits_of(monkeypatch, vs.PT)
    ctx = vs.Ctx(tmp_path)
    _mark(ctx, {(vs.PT, 1): {"also_image": True}})
    ctx.over["transcribe:0"] = {}
    vs.measure_passes(ctx)
    _step, outcome = cs.run(ctx)
    assert ctx.results["labels"]["image_unread"] == [f"{vs.PT}#1"]
    assert isinstance(outcome, NeedHelp) and outcome.stop_code == coverage.STOP
    assert ctx.saved_value == {"unaccounted": [{"file": vs.PT, "page": 1}]}


def test_the_same_pages_read_as_another_persons_are_set_aside_and_the_task_files(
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


# -- a residual page set aside as a copy of another is where its cover is (review, 2026-12-16) -----------------

FAX = (
    "FACSIMILE TRANSMITTAL SHEET\n{banner}\nTo: Records Department at the requesting law office\n"
    "From: Health Information Management, Mesa Ridge Clinic\nPages including this cover sheet will follow by fax\n"
    "This message contains confidential health information intended only for the named recipient\n"
)
RELEASE = (
    "AUTHORIZATION FOR RELEASE OF PROTECTED HEALTH INFORMATION\n{banner}\n"
    "I authorize the release of my complete medical records to the attorney named below for my claim\n"
    "This authorization expires one year from the date it is signed unless I revoke it in writing\n"
    "A copy of this authorization is as valid as the original signed form\n"
)


@pytest.mark.parametrize(
    "extra",
    [
        {("Fax_Covers.pdf", 1): FAX, ("Fax_Covers.pdf", 2): FAX},  # a fax cover printed on two pages of one file
        {("Release_A.pdf", 1): RELEASE, ("Release_B.pdf", 1): RELEASE},  # the same release alone in two files
    ],
    ids=["one_file", "two_files"],
)
def test_a_residual_page_copied_in_a_file_no_visit_cites_is_accounted_where_its_cover_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: dict[tuple[str, int], str]
) -> None:
    pages = {k: v.format(banner=vs.BANNER) for k, v in extra.items()}
    monkeypatch.setattr(vs, "TEXTS", {**vs.TEXTS, **pages})
    ctx = vs.Ctx(tmp_path)
    vs.measure_passes(ctx)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    (first, _p1), (second, p2) = sorted(pages)
    assert [second, p2, first, 1] in ctx.results["visits"]["copies"]


def test_a_copy_whose_cover_lands_nowhere_is_unaccounted_with_it() -> None:
    results = _results(visits={"copies": [["statement.pdf", 1, "clinic.pdf", 2]]})
    results["exhibits"]["exhibits"] = [{"pages": [["clinic.pdf", 1]]}]
    assert coverage.unaccounted(results, []) == [
        {"file": "clinic.pdf", "page": 2},
        {"file": "statement.pdf", "page": 1},
    ]
    noted = [{"file": "clinic.pdf", "page": 2, "code": "nonrecord"}]
    assert coverage.unaccounted(results, noted) == []
