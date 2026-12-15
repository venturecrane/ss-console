"""The two document kinds the firm asked for on 2026-12-03, on the workspace route: a pleadings and parties
chart, and a response to an Order to Show Cause (packs/law_ca/kinds/pleadings_chart, osc_response).

Each is the general document job (documents/job.py) with every value it states listed beside it and found by
code on the page it cites (documents/cited.py). Every party, firm, case number and date here is invented; each
matter file is a text file whose pages are split at form feeds, as the Doorway's ``file_text`` serves a PDF.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import companion
from packs.law_ca.documents import cited, format_check, job
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_document_job import Ctx
from packs.law_ca.tests.test_format_check import _unwritable
from workrunner.core.registry import Registry, load_plugin

KINDS = Path(__file__).resolve().parents[1] / "kinds"
DOUBLE = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'
SINGLE = "<w:pPr/>"
YELLOW = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>'

COMPLAINT = (
    "SUPERIOR COURT OF CALIFORNIA, COUNTY OF ORLAND\nALEX MORROW, Plaintiff,\nv.\nBRIGHTLINE HAULING, INC.; "
    "TOBIAS VANCE; and DOES 1 through 20, Defendants.\nCase No. 26CV01873\nCOMPLAINT FOR DAMAGES\n"
    "\fFIRST CAUSE OF ACTION: Negligence\nFILED March 2, 2026 Clerk of the Court"
)
AMENDED = (
    "SUPERIOR COURT OF CALIFORNIA, COUNTY OF ORLAND\nALEX MORROW, Plaintiff,\nv.\nBRIGHTLINE HAULING, INC.; "
    "and DOES 1 through 20, Defendants.\nCase No. 26CV01873\nFIRST AMENDED COMPLAINT FOR DAMAGES\n"
    "FILED June 9, 2026 Clerk of the Court"
)
ORDER = (
    "SUPERIOR COURT OF CALIFORNIA, COUNTY OF ORLAND\nCase No. 26CV01873\nORDER TO SHOW CAUSE RE: FAILURE TO FILE "
    "PROOF OF SERVICE\nA hearing is set for January 14, 2027 at 8:30 a.m. in Department 12.\n"
    "\fA written response shall be filed no later than December 31, 2026.\nProof of service on each defendant "
    "shall be filed by January 5, 2027."
)
SCAN = "\f"  # a scanned paper: two pages, no text layer


def _value(value: str, file: str, page: int, quote: str) -> dict[str, Any]:
    return {"value": value, "file": file, "page": page, "quote": quote}


CHART_VALUES = [
    _value("COMPLAINT FOR DAMAGES", "Complaint.pdf", 1, "COMPLAINT FOR DAMAGES"),
    _value("03/02/2026", "Complaint.pdf", 2, "FILED March 2, 2026"),
    _value("TOBIAS VANCE", "Complaint.pdf", 1, "BRIGHTLINE HAULING, INC.; TOBIAS VANCE; and DOES 1 through 20"),
    _value("FIRST AMENDED COMPLAINT FOR DAMAGES", "FAC.pdf", 1, "FIRST AMENDED COMPLAINT FOR DAMAGES"),
    _value("06/09/2026", "FAC.pdf", 1, "FILED June 9, 2026"),
    _value("BRIGHTLINE HAULING, INC.", "FAC.pdf", 1, "BRIGHTLINE HAULING, INC.; and DOES 1 through 20"),
]


def _chart(*, spaced: str = DOUBLE, rows: list[tuple[str, ...]] | None = None) -> bytes:
    """A chart as the firm's example lays it out: a title, then one paragraph per pleading's row."""
    rows = rows or [
        ("Complaint for Damages", "03/02/2026", "Alex Morrow v. Brightline Hauling, Inc.; Tobias Vance"),
        ("First Amended Complaint for Damages", "06/09/2026", "Alex Morrow v. Brightline Hauling, Inc."),
        ("Tobias Vance", "", "no longer named by the First Amended Complaint"),
    ]
    body = rs.para(rs.run("PLEADINGS AND PARTIES CHART"), p_pr=SINGLE)
    for row in rows:
        body += rs.para(rs.run(" | ".join(part for part in row if part)), p_pr=spaced)
    return rs.docx(body)


def _osc(*, second_deadline: str = "January 5, 2027", signed: str = "December 20, 2026") -> bytes:
    body = rs.para(rs.run("Case No. 26CV01873"), p_pr=SINGLE)
    body += rs.para(rs.run("RESPONSE TO ORDER TO SHOW CAUSE"), p_pr=SINGLE)
    body += rs.para(rs.run("Hearing: January 14, 2027, 8:30 a.m., Department 12."), p_pr=DOUBLE)
    body += rs.para(rs.run("The written response is filed before December 31, 2026."), p_pr=DOUBLE)
    body += rs.para(rs.run(f"Proof of service on each defendant will be filed by {second_deadline}."), p_pr=DOUBLE)
    return rs.docx(body + rs.para(rs.run("Dated: "), rs.run(signed, YELLOW), p_pr=SINGLE))


OSC_VALUES = [
    _value("26CV01873", "OSC.pdf", 1, "Case No. 26CV01873"),
    _value("January 14, 2027", "OSC.pdf", 1, "January 14, 2027 at 8:30 a.m. in Department 12"),
    _value("Department 12", "OSC.pdf", 1, "in Department 12"),
    _value("December 31, 2026", "OSC.pdf", 2, "filed no later than December 31, 2026"),
    _value("January 5, 2027", "OSC.pdf", 2, "shall be filed by January 5, 2027"),
]


class _Seat(Ctx):
    """The stand-in Ctx with a Document Library's counts and the matter's files' text, as the Doorway serves."""

    def __init__(self, *, library: tuple[int, int] = (0, 1), files: dict[str, str] | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.library = library
        (self.tmp / "text").mkdir()
        self.files = files or {}
        for name, text in self.files.items():
            (self.tmp / "text" / f"{name}.txt").write_text(text, encoding="utf-8")

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library":
            return {"base": self.library[0], "examples": self.library[1]}
        if target == "file_text":
            if query.get("file") not in self.files or query.get("matter") != "M-1":
                raise KeyError("no one file of that name in the job's inputs")
            return {"path": str(self.tmp / "text" / f"{query['file']}.txt")}
        return super().read(target, query)


def _job(kind: str) -> job.Job:
    return load_plugin(KINDS / kind / "plugin.py", f"_kinds_{kind}").JOB


def _runs(
    name: str, first: bytes, values: list[dict[str, Any]], again: tuple[bytes, list[dict[str, Any]]] | None = None
) -> dict[str, Any]:
    listed = {"documents": [{"file": name, "values": values}]}
    fixed = {"documents": [{"file": name, "values": (again or (first, values))[1]}]}
    clean = {"check.json": {"documents": [{"file": name, "requests": [], "document_findings": []}]}}
    second = {name: (again or (first, values))[0], "result.json": fixed}
    return {
        "draft": {name: first, "result.json": listed},
        "check": clean,
        "redraft": second,
        "recheck": clean,
        "holdfix": second,
    }


def _through(kind: str, ctx: _Seat) -> Any:
    """The four steps of the kind: library, draft, check, file; the outcome of the last one taken."""
    j = _job(kind)
    got = j.run_step("library", ctx)
    if not isinstance(got, job.Done):
        return got
    drafted = j.run_step("draft", ctx)
    assert isinstance(drafted, job.Done), drafted
    ctx.results["draft"] = drafted.result
    checked = j.run_step("check", ctx)
    if isinstance(checked, job.Done):
        ctx.results["check"] = checked.result
        j.run_step("file", ctx)
    return checked


def _with_example(tmp: Path, name: str, data: bytes) -> None:
    (tmp / "examples").mkdir()
    (tmp / "examples" / name).write_bytes(data)


CHART_FILES = {"Complaint.pdf": COMPLAINT, "FAC.pdf": AMENDED}


# -- each kind is in the pack, under the class the seat names it by -------------------------------------------


def test_each_class_has_its_kind_in_the_pack_revision_included() -> None:
    from workrunner_adapters import seat_job

    assert seat_job.unbuilt(["pleadings_chart", "revise_pleadings_chart", "osc_response", "revise_osc_response"]) == []
    for kind in ("pleadings_chart", "osc_response"):
        found = Registry([KINDS]).get(kind)
        assert found is not None and found.decl.second_stops == ("work_failed",)
        assert {"value_not_on_page", "date_not_cited", "shorter_than_held"} <= set(found.decl.stops)


# -- the firm's Document Library first --------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["pleadings_chart", "osc_response"])
def test_no_base_and_no_example_asks_the_firm_once_before_any_paid_run(kind: str, tmp_path: Path) -> None:
    ctx = _Seat(library=(0, 0), runs={}, tmp=tmp_path)
    asked = _job(kind).run_step("library", ctx)
    assert isinstance(asked, job.Ask) and asked.question_code == "example_needed" and ctx.brief_of == {}


def test_a_chart_drafts_from_the_firms_example_with_every_value_found_on_its_page(tmp_path: Path) -> None:
    """Examples and no base: the newest example is the base (seat_calls op_library), so nobody is asked."""
    _with_example(tmp_path, "examples-1 Pleadings chart.docx", _chart())
    ctx = _Seat(files=CHART_FILES, runs=_runs("Chart.docx", _chart(), CHART_VALUES), tmp=tmp_path)
    checked = _through("pleadings_chart", ctx)
    assert isinstance(checked, job.Done) and checked.result["revised"] is False
    assert [p["name"] for p in ctx.effects] == ["Chart.docx"]
    assert "examples-1 Pleadings chart.docx" in ctx.brief_of["draft"]
    assert '"values"' in ctx.brief_of["draft"] and "amended pleading takes the place" in ctx.brief_of["draft"]


def test_an_osc_response_drafts_from_the_firms_example_with_both_deadlines_found_on_their_own_page(
    tmp_path: Path,
) -> None:
    """The order sets two deadlines on its second page, apart from the hearing on its first: both are found;
    the signing date the drafter left in yellow for the attorney is no date the document states."""
    _with_example(tmp_path, "examples-1 Response to OSC.docx", _osc())
    ctx = _Seat(files={"OSC.pdf": ORDER}, runs=_runs("Response.docx", _osc(), OSC_VALUES), tmp=tmp_path)
    checked = _through("osc_response", ctx)
    assert isinstance(checked, job.Done) and checked.result["revised"] is False
    assert [p["name"] for p in ctx.effects] == ["Response.docx"]
    assert "every deadline it sets" in ctx.brief_of["draft"]


# -- every value from the matter's papers, found by code on its cited page -----------------------------------


def test_a_chart_that_says_the_amended_complaint_still_names_a_dropped_defendant_is_held(tmp_path: Path) -> None:
    """The first amended complaint drops a defendant: a chart citing it for him is not filed, twice over."""
    _with_example(tmp_path, "examples-1 Pleadings chart.docx", _chart())
    wrong = [*CHART_VALUES, _value("TOBIAS VANCE", "FAC.pdf", 1, "BRIGHTLINE HAULING, INC.; TOBIAS VANCE")]
    ctx = _Seat(files=CHART_FILES, runs=_runs("Chart.docx", _chart(), wrong), tmp=tmp_path)
    held = _through("pleadings_chart", ctx)
    assert isinstance(held, job.NeedHelp) and held.stop_code == cited.NOT_ON_PAGE and ctx.effects == []
    assert "TOBIAS VANCE" in ctx.brief_of["holdfix"]  # the drafter was told, once, before it was held


def test_a_chart_fixed_in_its_one_revision_is_filed_once(tmp_path: Path) -> None:
    _with_example(tmp_path, "examples-1 Pleadings chart.docx", _chart())
    wrong = [*CHART_VALUES, _value("TOBIAS VANCE", "FAC.pdf", 1, "BRIGHTLINE HAULING, INC.; TOBIAS VANCE")]
    ctx = _Seat(files=CHART_FILES, runs=_runs("Chart.docx", _chart(), wrong, (_chart(), CHART_VALUES)), tmp=tmp_path)
    checked = _through("pleadings_chart", ctx)
    assert isinstance(checked, job.Done) and [p["name"] for p in ctx.effects] == ["Chart.docx"]


def test_an_osc_deadline_miscopied_from_its_page_is_held_and_nothing_filed(tmp_path: Path) -> None:
    _with_example(tmp_path, "examples-1 Response to OSC.docx", _osc())
    wrong = [*OSC_VALUES[:-1], _value("January 6, 2027", "OSC.pdf", 2, "shall be filed by January 5, 2027")]
    ctx = _Seat(
        files={"OSC.pdf": ORDER},
        runs=_runs("Response.docx", _osc(second_deadline="January 6, 2027"), wrong),
        tmp=tmp_path,
    )
    held = _through("osc_response", ctx)
    assert isinstance(held, job.NeedHelp) and held.stop_code == cited.NOT_ON_PAGE and ctx.effects == []


def test_a_date_the_document_shows_that_no_value_supports_is_held(tmp_path: Path) -> None:
    """A deadline with no listed value (copied from the firm's example, or read from nowhere) is never filed."""
    _with_example(tmp_path, "examples-1 Response to OSC.docx", _osc())
    unlisted = OSC_VALUES[:-1]
    ctx = _Seat(files={"OSC.pdf": ORDER}, runs=_runs("Response.docx", _osc(), unlisted), tmp=tmp_path)
    held = _through("osc_response", ctx)
    assert isinstance(held, job.NeedHelp) and held.stop_code == cited.DATE_NOT_CITED and ctx.effects == []
    assert "2027-01-05" in ctx.brief_of["holdfix"]


def test_a_value_cited_to_a_page_with_no_text_or_a_file_the_matter_lacks_is_held(tmp_path: Path) -> None:
    _with_example(tmp_path, "examples-1 Response to OSC.docx", _osc())
    scanned = [*OSC_VALUES[:-1], _value("January 5, 2027", "Scan.pdf", 2, "January 5, 2027")]
    ctx = _Seat(files={"OSC.pdf": ORDER, "Scan.pdf": SCAN}, runs=_runs("Response.docx", _osc(), scanned), tmp=tmp_path)
    assert _through("osc_response", ctx).stop_code == cited.NOT_ON_PAGE
    absent = [*OSC_VALUES[:-1], _value("January 5, 2027", "Other.pdf", 2, "January 5, 2027")]
    (tmp_path / "b").mkdir()
    _with_example(tmp_path / "b", "examples-1 Response to OSC.docx", _osc())
    ctx = _Seat(files={"OSC.pdf": ORDER}, runs=_runs("Response.docx", _osc(), absent), tmp=tmp_path / "b")
    assert _through("osc_response", ctx).stop_code == cited.NOT_ON_PAGE


def test_a_draft_that_lists_no_values_is_held() -> None:
    class _Bare:
        def inputs(self) -> dict[str, Any]:
            return {"matter": "M-1", "ask": "a chart please"}

        def read(self, target: str, query: dict[str, Any]) -> Any:
            raise KeyError(target)

    found = cited.findings(_Bare(), [{"file": "Chart.docx"}], [], lambda d: b"")
    assert [f["code"] for f in found] == [cited.NOT_ON_PAGE] and "lists no" in found[0]["say"]


def test_a_value_is_in_its_quote_however_the_page_spells_a_date() -> None:
    assert cited.holds("03/02/2026", "FILED March 2, 2026")
    assert cited.holds("Department 12", "in DEPARTMENT  12")
    assert not cited.holds("03/03/2026", "FILED March 2, 2026")
    assert not cited.holds("TOBIAS VANCE", "BRIGHTLINE HAULING, INC.")


# -- the firm's format, by the shared check, before anything is filed ------------------------------------------


def test_a_chart_laid_out_unlike_the_firms_example_is_held_by_the_format_check(tmp_path: Path) -> None:
    _with_example(tmp_path, "examples-1 Pleadings chart.docx", _chart())
    bad = _unwritable(_chart(spaced=SINGLE))
    assert format_check.findings("Chart.docx", bad, format_check.firm_uses([_chart()]))
    ctx = _Seat(files=CHART_FILES, runs=_runs("Chart.docx", bad, CHART_VALUES), tmp=tmp_path)
    held = _through("pleadings_chart", ctx)
    assert isinstance(held, job.NeedHelp) and held.stop_code == format_check.CODE and ctx.effects == []


def test_each_kinds_note_has_a_sentence_for_every_code_its_check_can_leave() -> None:
    for kind in ("pleadings_chart", "osc_response"):
        spec = _job(kind).spec
        assert set(spec.note_codes) <= set(job.notes_of(KINDS / kind)), kind
        assert set(cited.CODES) <= set(spec.held)
    assert companion.NAME not in job.filed_documents([companion.NAME])
