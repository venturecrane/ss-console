"""The chronology composed in the firm's short form, as delivered (numbered sections, the visits in the Medical
Summary), by one agent run and checked by code (compose.py, compose_content.py, compose_check.py), on the
fictional matter FX-0412 and a made-up short-form base. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import (
    common,
    compose_check as CC,
    compose_content as CN,
    entry_parts as EP,
    paper,
    short_form,
    table,
)
from packs.law_ca.tests import chron_support as cs
from document_deliverables.runs.api import Done, NeedHelp

HEADINGS = ("Findings", "Diagnoses")
VISITS = [
    {"date": "2025-03-04", "left": ["03/04/2025", "Clinic A"], "exhibits": [[1, 1], [1, 2]], "marks": "",
     "paragraphs": [["Findings", "BP 142/90. Neck pain. (Exhibit 1 - p. 1-2)"]]},
    {"date": "2025-05-02", "left": ["05/02/2025", "Clinic B"], "exhibits": [[2, 1]], "marks": "[Read from the page image.]",
     "paragraphs": [["Findings", "Neck pain 6/10. (Exhibit 2 - p. 1)"]]},
]  # fmt: skip
GAPS = CN.gap_lines([v["date"] for v in VISITS], 45, "2025-03-01")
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
    return cs.styled_gaps(paper.docx([b for b in blocks if not (b[0] == "heading" and drop and drop in b[1])]))


def _exp(**over: Any) -> CC.Expected:
    raw = {"visits": VISITS, "gaps": GAPS, "history": HISTORY, "exhibit_rows": EXHIBITS,
           "record_pool": CC.pool_of(["2 files 3 pages"]), "pool": CC.pool_of([json.dumps(VISITS)]), "icd": set(),
           "headings": HEADINGS, "filler": {"x"}}  # fmt: skip
    return CC.Expected(**{**raw, **over})


# -- what code computes --------------------------------------------------------------------------------------


def test_gap_lines_are_computed_from_the_visit_dates() -> None:
    assert GAPS == ["Treatment Gap  Mar 4, 2025 - May 2, 2025  (59 days)"]


def test_a_gap_is_strictly_more_than_the_seats_days_and_after_the_incident() -> None:
    assert CN.gap_lines(["2025-03-04", "2025-04-18"], 45, "2025-03-01") == [], "45 days is no gap"
    assert CN.gap_lines(["2025-03-04", "2025-04-19"], 45, "2025-03-01") == [
        "Treatment Gap  Mar 4, 2025 - Apr 19, 2025  (46 days)"
    ]
    assert CN.gap_lines(["2024-11-01", "2025-01-15"], 45, "2025-03-01") == [], "a gap before the incident"
    assert CN.gap_lines(["2025-03-04", "2025-06-19"], None, "2025-03-01") == [], "no threshold set: no gap"


def test_past_treatment_history_is_one_row_per_provider() -> None:
    assert HISTORY == [["Clinic A", "03/04/2025 - 03/04/2025", "1", "Exhibit 1"],
                       ["Clinic B", "05/02/2025 - 05/02/2025", "1", "Exhibit 2"]]  # fmt: skip
    again = {**VISITS[0], "date": "2025-06-10", "left": ["06/10/2025", "Clinic A"], "exhibits": [[3, 1]]}
    assert CN.history([*VISITS, again])[0] == ["Clinic A", "03/04/2025 - 06/10/2025", "2", "Exhibit 1, Exhibit 3"]


def test_a_files_pages_are_cited_by_their_exhibit_and_place_in_it() -> None:
    made = [{"name": "Exhibit 3 - Ortho.pdf", "file": "Ortho.pdf", "pages": [2, 5]}]
    pages = CN.exhibit_pages(made)
    assert pages == {("Ortho.pdf", 2): (3, 1), ("Ortho.pdf", 5): (3, 2)}
    para = EP.Para(EP.segments("Pain 6/10. (FILE: Ortho.pdf, p. 5)", ["Ortho.pdf"]))
    assert CN.exhibit_cites(para, pages) == "Pain 6/10. (Exhibit 3 - p. 2)"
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


def test_a_gap_line_is_set_as_the_base_sets_its_own() -> None:
    plain = paper.docx([("heading", "1. Treatment Timeline"), ("line", GAPS[0])])
    assert any("otherwise than the base sets a gap line" in p for p in CC.problems(_plain_gaps(), _exp())), (
        "default look"
    )
    styled = table.read_xml(cs.styled_gaps(plain))
    assert {k: v for k, v in CC.gap_style_of(styled).items() if k in CC.GAP_STYLE} == CC.GAP_STYLE
    own = CC.gap_style_of(table.read_xml(plain))  # a base whose own gap line is a plain paragraph
    assert own["jc"] == "" and CC.problems(_plain_gaps(), _exp(gap_style=own)) == []


def _plain_gaps() -> bytes:
    doc = _doc()
    plain = f'<w:p><w:r><w:t xml:space="preserve">{GAPS[0]}</w:t></w:r></w:p>'
    return table.with_xml(doc, table.read_xml(doc).replace(cs.gap_paragraph(GAPS[0]), plain))


def test_diagnostic_codes_and_dates_come_from_the_tasks_rows() -> None:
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


def _v4(monkeypatch: Any) -> None:
    """A job planned on briefs before v5: its composer still writes the whole document (compose.py), and these
    tests hold that run to code's check. From v5 code builds the document (test_chronology_compose_build.py)."""
    monkeypatch.setattr(common, "BRIEFS", "v4")


def test_the_composed_chronology_is_what_is_filed_in_the_short_form(tmp_path: Path) -> None:
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    filed = cs.filed(ctx, cs.CHRONOLOGY)
    assert short_form.problems(filed) == []
    assert len(CC.summary_rows(filed)) == len(ctx.results["cite"]["rows"])
    listed = [[str(n), d] for n, d in CC.listed_exhibits(filed)]
    assert listed == CN.exhibit_rows(ctx.results["exhibits"]["exhibits"])
    assert ctx.results["compose"]["repaired"] is False


@pytest.mark.parametrize(
    ("days", "incident", "gaps"),
    [(45, "2025-03-01", []), (None, "2025-03-01", []), (20, None, []), (20, "2025-04-20", []),
     (20, "2025-03-01", ["Treatment Gap  Mar 18, 2025 - Apr 16, 2025  (29 days)"])],
)  # fmt: skip
def test_the_task_states_the_gaps_its_seat_threshold_and_incident_decide(
    tmp_path: Path, days: int | None, incident: str | None, gaps: list[str]
) -> None:
    ctx = cs.Ctx(tmp_path, inputs={"treatment_gap_days": days, "incident_date": incident})
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    timeline = CC.sections(table.read_xml(cs.filed(ctx, cs.CHRONOLOGY)))[CC.TIMELINE]
    assert [" ".join(v.split()) for k, v in timeline if k == "p" and v.strip()] == [" ".join(g.split()) for g in gaps]


def test_a_refused_document_gets_one_repair_run_told_what_was_refused(tmp_path: Path, monkeypatch: Any) -> None:
    _v4(monkeypatch)
    real = cs.compose_answer

    def first_wrong(kept: dict[str, bytes]) -> bytes:
        good = real(kept)
        if "problems.txt" in kept:
            assert b"Exhibit List" in kept["problems.txt"] and "written.docx" in kept
            return good
        listed = ">Palo Verde Physical Therapy - 03-18-2025 - 05-06-2025 (Medical Records)<"
        return table.with_xml(good, table.read_xml(good).replace(listed, ">Elsewhere<"))

    monkeypatch.setattr(cs, "compose_answer", first_wrong)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    assert ctx.results["compose"]["repaired"] is True and ctx.results["compose"]["refused_first"]


def test_a_document_refused_twice_holds_layout_refused_and_nothing_is_filed(tmp_path: Path, monkeypatch: Any) -> None:
    _v4(monkeypatch)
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
    from document_deliverables.runs.core import declaration

    decl = declaration.load(cs.KIND / "kind.toml")
    order = list(decl.order)
    assert order.index("exhibits") < order.index("compose") < order.index("file")
    assert "layout_refused" in decl.stops and "compose" in next(s.after for s in decl.steps if s.id == "file")


def test_a_visit_whose_provider_is_not_an_exhibit_name_keeps_its_provider_line(
    tmp_path: Path, monkeypatch: Any
) -> None:
    _v4(monkeypatch)
    # One matter was held layout_refused: 66 of 245 Medical Summary rows came back with the date alone, each a
    # visit's provider that is not one of the exhibits' names. The left cell is code's to write.
    real = cs.compose_answer

    def dropped(kept: dict[str, bytes]) -> bytes:
        task = json.loads(kept["job.json"])
        for v in task["content"]["medical_summary"]:
            v["left"] = v["left"][:1]  # the composer leaves the provider line out of the left cell
        return real({**kept, "job.json": json.dumps(task).encode()})

    monkeypatch.setattr(cs, "compose_answer", dropped)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    rows = CC.summary_rows(cs.filed(ctx, cs.CHRONOLOGY))
    assert all(len([x for x in left.splitlines() if x.strip()]) == 2 for left, _right in rows)


def test_a_visit_with_no_provider_takes_its_exhibits_provider_in_its_left_cell(
    tmp_path: Path, monkeypatch: Any
) -> None:
    _v4(monkeypatch)  # the v4 run is given code's visits in job.json; v5 builds them (the same content)
    # One matter: 66 visits had an empty provider in code's visit data, so their left cell was the date alone.
    ctx = cs.Ctx(tmp_path)
    assert cs.run(ctx, until="exhibits")[0] == "exhibits"
    entry = ctx.results["measure"]["entries"][0]
    entry["provider"] = ""
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    row = next(v for v in json.loads(ctx.given["compose"]["job.json"])["content"]["visits"] if v["vid"] == entry["id"])
    exhibit = next(x for x in ctx.results["exhibits"]["exhibits"] if entry["cites"][0]["file"] in x["files"])
    assert row["left"][1] == exhibit["provider"]


def test_a_paragraph_citing_a_page_of_its_visits_cut_keeps_its_citation(tmp_path: Path, monkeypatch: Any) -> None:
    _v4(monkeypatch)  # the v4 run is given code's visits in job.json; v5 builds them (the same content)
    # One matter's row 184 cited "no exhibit page, or one code did not cut for the visit": a page of the visit's own cut
    # its row did not cite was dropped, leaving the paragraph with no citation.
    ctx = cs.Ctx(tmp_path)
    assert cs.run(ctx, until="exhibits")[0] == "exhibits"
    m = ctx.results["measure"]
    vid = m["entries"][0]["id"]
    visit = next(v for v in ctx.results["visits"]["visits"] if v["vid"] == vid)
    visit["pages"].append(["Saguaro_Valley_Ortho_Notes.pdf", 4])  # in the visit's cut, not in its row's citations
    m["entry_texts"][vid] = m["entry_texts"][vid].replace(
        "(FILE: Saguaro_Valley_Imaging.pdf, p. 1-2)", "(FILE: Saguaro_Valley_Ortho_Notes.pdf, p. 4)", 1
    )
    (m.get("entry_parts") or {}).pop(vid, None)  # the entry read from its text, as edited
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    task = json.loads(ctx.given["compose"]["job.json"])["content"]["visits"]
    assert any("(Exhibit 1 - p. 4)" in t for v in task if v["vid"] == vid for _h, t in v["paragraphs"])


def test_a_repair_that_writes_no_document_says_why(tmp_path: Path, monkeypatch: Any) -> None:
    _v4(monkeypatch)
    # One matter: the repair ran 10 turns and 44 seconds and left nothing; the hold said only that no file was written.
    real = cs.visit_answer

    def answer(call_key: str, kept: dict[str, bytes]) -> Any:
        if call_key == "compose:repair":
            assert b"reason.txt" in kept["problems.txt"]
            return {"reason.txt": b"python-docx is not installed here"}
        if call_key == "compose":
            good = real(call_key, kept)["chronology.docx"]
            return {
                "chronology.docx": table.with_xml(good, table.read_xml(good).replace("5. Exhibit List", "5. Exhibits"))
            }
        return real(call_key, kept)

    monkeypatch.setattr(cs, "visit_answer", answer)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "compose" and isinstance(outcome, NeedHelp), outcome
    assert "the repair wrote no chronology.docx: python-docx is not installed here" in outcome.tried
    assert '"Exhibit List"' in outcome.tried  # what was refused first, too
