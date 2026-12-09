"""The chronology composed in the firm's short form, as delivered (numbered sections, the visits in the Medical
Summary), by one agent run and checked by code (compose.py, compose_content.py, compose_check.py), on the
fictional matter FX-0412 and a made-up short-form base. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import compose_check as CC, compose_content as CN, paper, short_form, table
from packs.law_ca.tests import chron_support as cs
from workrunner.api import Done, NeedHelp

HEADINGS = ("Findings", "Diagnoses")
VISITS = [
    {"date": "2025-03-04", "left": ["03/04/2025", "Clinic A"], "exhibits": [[1, 1], [1, 2]], "marks": "",
     "paragraphs": [["Findings", "BP 142/90. Neck pain. (Exhibit 1 - p. 1-2)"]]},
    {"date": "2025-05-02", "left": ["05/02/2025", "Clinic B"], "exhibits": [[2, 1]], "marks": "[Read from the page image.]",
     "paragraphs": [["Findings", "Neck pain 6/10. (Exhibit 2 - p. 1)"]]},
]  # fmt: skip
GAPS = CN.gap_lines([v["date"] for v in VISITS], 30)
HISTORY = CN.history(VISITS)
EXHIBITS = [["1", "Clinic_A"], ["2", "Clinic_B"]]


def _row(v: dict[str, Any]) -> list[str]:
    right = [f"{h}: {t}" for h, t in v["paragraphs"]] + ([v["marks"]] if v["marks"] else [])
    return ["\n".join(v["left"]), "\n".join(right)]


def _doc(*, summary=None, gaps=None, history=None, exhibits=None, diagnostic=None, records="2 files, 3 pages.",
         drop: str = "") -> bytes:  # fmt: skip
    blocks: list[Any] = [
        ("title", "Medical Chronology: Robin Example"),
        ("heading", "Records Reviewed and Limitations"), ("line", records),
        ("heading", "1. Treatment Timeline"), *(("line", g) for g in (GAPS if gaps is None else gaps)),
        ("heading", "2. Past Treatment History"), ("table", [cs.SUMMARY_HEADS, *(HISTORY if history is None else history)]),
        ("heading", "3. Diagnostic Highlights"), ("table", [cs.DIAGNOSTIC_HEADS, *(diagnostic or [["x", "x", "x", "x"]])]),
        ("heading", "4. Medical Summary"), ("table", summary if summary is not None else [_row(v) for v in VISITS]),
        ("heading", "5. Exhibit List"), ("table", [cs.EXHIBIT_HEADS, *(EXHIBITS if exhibits is None else exhibits)]),
    ]  # fmt: skip
    return paper.docx([b for b in blocks if not (b[0] == "heading" and drop and drop in b[1])])


def _exp(**over: Any) -> CC.Expected:
    raw = {"visits": VISITS, "gaps": GAPS, "history": HISTORY, "exhibit_rows": EXHIBITS,
           "record_pool": CC.pool_of(["2 files 3 pages"]), "pool": CC.pool_of([json.dumps(VISITS)]), "icd": set(),
           "headings": HEADINGS, "filler": {"x"}}  # fmt: skip
    return CC.Expected(**{**raw, **over})


# -- what code computes --------------------------------------------------------------------------------------


def test_gap_lines_are_computed_from_the_visit_dates() -> None:
    assert GAPS == ["Treatment Gap  Mar 4, 2025 - May 2, 2025  (59 days)"]
    assert CN.gap_lines(["2025-03-04", "2025-03-20"], 30) == [], "16 days is no gap"
    assert CN.gap_days(["Gaps in treatment of more than 45 days are listed."]) == 45
    assert CN.gap_days(["no threshold here"]) == CN.GAP_DAYS


def test_past_treatment_history_is_one_row_per_provider() -> None:
    assert HISTORY == [["Clinic A", "03/04/2025 - 03/04/2025", "1", "Exhibit 1"],
                       ["Clinic B", "05/02/2025 - 05/02/2025", "1", "Exhibit 2"]]  # fmt: skip
    again = {**VISITS[0], "date": "2025-06-10", "left": ["06/10/2025", "Clinic A"], "exhibits": [[3, 1]]}
    assert CN.history([*VISITS, again])[0] == ["Clinic A", "03/04/2025 - 06/10/2025", "2", "Exhibit 1, Exhibit 3"]


def test_a_files_pages_are_cited_by_their_exhibit_and_place_in_it() -> None:
    made = [{"name": "Exhibit 3 - Ortho.pdf", "file": "Ortho.pdf", "pages": [2, 5]}]
    pages = CN.exhibit_pages(made)
    assert pages == {("Ortho.pdf", 2): (3, 1), ("Ortho.pdf", 5): (3, 2)}
    assert CN.exhibit_cites("Pain 6/10. (FILE: Ortho.pdf, p. 5)", pages) == "Pain 6/10. (Exhibit 3 - p. 2)"
    assert CN.exhibit_rows(made) == [["3", "Ortho"]]


# -- code's check ----------------------------------------------------------------------------------------------


def test_a_document_code_can_vouch_for_passes_and_numbered_headings_are_the_short_form() -> None:
    assert short_form.problems(_doc()) == []
    assert CC.problems(_doc(), _exp()) == []


@pytest.mark.parametrize(
    ("summary", "why"),
    [
        ([_row(VISITS[1]), _row(VISITS[0])], "row 1 does not hold code's date and provider"),
        ([_row(VISITS[0])], "holds 1 rows; code has 2 visits"),
        ([_row(VISITS[0]), [_row(VISITS[1])[0], "Findings: Neck pain 7/10. (Exhibit 2 - p. 1)\n[Read from the page image.]"]],
         "row 2 does not hold the visit's entry word for word"),
        ([_row(VISITS[0]), [_row(VISITS[1])[0], "Findings: Neck pain 6/10. (Exhibit 3 - p. 1)\n[Read from the page image.]"]],
         "row 2 has a paragraph that cites no exhibit page"),
        ([_row(VISITS[0]), [_row(VISITS[1])[0], "Findings: Neck pain 6/10. (Exhibit 2 - p. 1)"]],
         "row 2 does not end with the marks"),
    ],
)  # fmt: skip
def test_the_medical_summary_is_codes_visits_word_for_word(summary: list, why: str) -> None:
    found = CC.problems(_doc(summary=summary), _exp())
    assert any(why in p for p in found), found


@pytest.mark.parametrize(
    ("over", "section"),
    [({"gaps": []}, "Treatment Timeline"), ({"gaps": ["Treatment Gap  Mar 4, 2025 - May 3, 2025  (60 days)"]}, "Treatment Timeline"),
     ({"history": [HISTORY[0]]}, "Past Treatment History"), ({"exhibits": [["1", "Clinic_A"]]}, "Exhibit List")],
)  # fmt: skip
def test_the_computed_sections_are_exactly_codes(over: dict, section: str) -> None:
    found = CC.problems(_doc(**over), _exp())
    assert f'"{section}" is not what code computed' in found, found


def test_diagnostic_codes_and_dates_come_from_the_jobs_rows() -> None:
    coded = [["M54.2", "Cervicalgia", "03/04/2025", "Exhibit 1"]]
    assert CC.problems(_doc(diagnostic=coded), _exp(icd={"M54.2"})) == []
    assert any(
        "S13.4" in p
        for p in CC.problems(_doc(diagnostic=[["S13.4", "Sprain", "03/04/2025", "Exhibit 1"]]), _exp(icd={"M54.2"}))
    )
    assert any("records state no ICD code" in p for p in CC.problems(_doc(diagnostic=coded), _exp()))


def test_records_reviewed_states_only_codes_counts() -> None:
    assert any(
        '"Records Reviewed and Limitations" states' in p for p in CC.problems(_doc(records="4 files, 9 pages."), _exp())
    )


@pytest.mark.parametrize("history", [[["TBD", "03/04/2025 - 03/04/2025", "1", "Exhibit 1"]], [["x", "x", "x", "x"]]])
def test_no_placeholder_or_base_filler_is_left(history: list) -> None:
    found = CC.problems(_doc(history=history), _exp(history=history))
    assert any("placeholder" in p for p in found), found


def test_an_update_keeps_every_delivered_visit_and_places_the_new_by_date() -> None:
    old = [(["01/10/2025\nClinic Z", "Earlier visit.\nExhibit 9"], "2025-01-10"), (["06/01/2025\nClinic Z", "Later visit.\nExhibit 9"], "2025-06-01")]  # fmt: skip
    exp = _exp(old_rows=old)
    placed = [old[0][0], _row(VISITS[0]), _row(VISITS[1]), old[1][0]]
    assert CC.problems(_doc(summary=placed), exp) == []
    moved = [_row(VISITS[0]), old[0][0], _row(VISITS[1]), old[1][0]]
    assert any("delivered visit and was changed or moved" in p for p in CC.problems(_doc(summary=moved), exp))


# -- the step on the fictional matter ---------------------------------------------------------------------------


def test_the_composed_chronology_is_what_is_filed_in_the_short_form(tmp_path: Path) -> None:
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    filed = cs.filed(ctx, cs.CHRONOLOGY)
    assert short_form.problems(filed) == []
    job = json.loads(ctx.given["compose"]["job.json"])["content"]
    assert len(CC.summary_rows(filed)) == len(ctx.results["cite"]["rows"]) == len(job["medical_summary"])
    assert job["exhibit_list"] == CN.exhibit_rows(ctx.results["exhibits"]["exhibits"])
    assert ctx.results["compose"]["repaired"] is False


def test_a_refused_document_gets_one_repair_run_told_what_was_refused(tmp_path: Path, monkeypatch: Any) -> None:
    real = cs.compose_answer

    def first_wrong(kept: dict[str, bytes]) -> bytes:
        good = real(kept)
        if "problems.txt" in kept:
            assert b"Exhibit List" in kept["problems.txt"] and "written.docx" in kept
            return good
        return table.with_xml(good, table.read_xml(good).replace(">Palo_Verde_PT_Records<", ">Elsewhere<"))

    monkeypatch.setattr(cs, "compose_answer", first_wrong)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    assert ctx.results["compose"]["repaired"] is True and ctx.results["compose"]["refused_first"]


def test_a_document_refused_twice_holds_layout_refused_and_nothing_is_filed(tmp_path: Path, monkeypatch: Any) -> None:
    real = cs.compose_answer
    monkeypatch.setattr(cs, "compose_answer", lambda kept: table.with_xml(real(kept), table.read_xml(real(kept)).replace(
        "5. Exhibit List", "5. Exhibits")))  # fmt: skip
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "compose" and isinstance(outcome, NeedHelp) and outcome.stop_code == "layout_refused", outcome
    assert '"Exhibit List"' in outcome.tried and ctx.effects == []


def test_an_update_into_a_delivered_short_form_keeps_its_visits_and_numbers_exhibits_after_its_list(
    tmp_path: Path,
) -> None:
    rows = [r["cells"] for r in cs.KEY["update"]["must_stay_byte_identical"]]
    ctx = cs.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / cs.CHRONOLOGY).write_bytes(cs.short_form_docx(rows))  # its list names Exhibit 3
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    filed = cs.filed(ctx, cs.CHRONOLOGY)
    assert [r for r in cs.docx_rows(filed) if r in rows] == rows, "every delivered visit, unchanged and in order"
    assert [n for n, _ in CC.listed_exhibits(filed)] == [3, 4]


def test_the_kind_declares_compose_before_file_and_its_stop() -> None:
    from workrunner.core import declaration

    decl = declaration.load(cs.KIND / "kind.toml")
    order = list(decl.order)
    assert order.index("exhibits") < order.index("compose") < order.index("file")
    assert "layout_refused" in decl.stops and "compose" in next(s.after for s in decl.steps if s.id == "file")
