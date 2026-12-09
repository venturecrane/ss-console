"""The chronology written in the firm's short form by one agent run and checked by code (compose.py,
compose_check.py), on the fictional matter FX-0412 with a made-up short-form base. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import compose_check as CC, paper, short_form, table
from packs.law_ca.tests import chron_support as cs
from workrunner.api import Done, NeedHelp

COLUMNS = ["Date", "Provider", "Summary", "Source"]
ROWS = [["03/04/2025", "Clinic A", "BP 142/90. Neck pain.", "Exhibit 1 - p. 1"],
        ["04/02/2025", "Clinic B", "Neck pain 6/10.", "Exhibit 2 - p. 1"]]  # fmt: skip


def _doc(*, timeline=None, exhibits=("Exhibit 1 - Clinic_A", "Exhibit 2 - Clinic_B"), summary=("Client", "Neck pain"),
         past=("None", "None stated"), drop: str = "") -> bytes:  # fmt: skip
    blocks: list[Any] = [
        ("title", "Medical Chronology: Robin Example"),
        ("heading", "Records Reviewed and Limitations"), ("line", "Clinic_A.pdf, 2 pages"),
        ("heading", "Treatment Timeline"), ("table", [COLUMNS, *(timeline if timeline is not None else ROWS)]),
        ("heading", "Past Treatment History"), ("table", [["Provider", "Treatment"], list(past)]),
        ("heading", "Diagnostic Highlights"), ("table", [["Study", "Finding"], ["None", "None stated"]]),
        ("heading", "Medical Summary"), ("table", [["Item", "Summary"], list(summary)]),
        ("heading", "Exhibit List"), *(("line", e) for e in exhibits),
    ]  # fmt: skip
    return paper.docx([b for b in blocks if b != ("heading", drop)])


def _exp(**over: Any) -> CC.Expected:
    pool = CC.pool_of([json.dumps({"rows": ROWS, "records": "Clinic_A.pdf 2 pages"})])
    raw = {"columns": COLUMNS, "rows": ROWS, "exhibits": [(1, "Clinic_A"), (2, "Clinic_B")], "pool": pool,
           "filler": {"x"}}  # fmt: skip
    return CC.Expected(**{**raw, **over})


# -- code's check, part by part ----------------------------------------------------------------------------


def test_a_document_code_can_vouch_for_passes() -> None:
    assert CC.problems(_doc(), _exp()) == []


def test_every_section_of_the_short_form_is_required_in_order() -> None:
    assert any('"Diagnostic Highlights"' in p for p in CC.problems(_doc(drop="Diagnostic Highlights"), _exp()))


@pytest.mark.parametrize(
    ("timeline", "why"),
    [
        ([ROWS[0], [*ROWS[1][:2], "Neck pain 7/10.", ROWS[1][3]]], "row 2 differs"),
        ([ROWS[1], ROWS[0]], "row 1 differs"),
        ([ROWS[0]], "holds 1 rows; code wrote 2"),
        ([*ROWS, ["05/01/2025", "Clinic C", "Invented.", "Exhibit 3 - p. 1"]], "holds 3 rows"),
    ],
)
def test_the_timeline_holds_exactly_codes_rows(timeline: list, why: str) -> None:
    found = CC.problems(_doc(timeline=timeline), _exp())
    assert any(why in p for p in found), found


@pytest.mark.parametrize(
    ("exhibits", "why"),
    [(("Exhibit 1 - Clinic_A",), "names exhibits [1]"),
     (("Exhibit 1 - Clinic_A", "Exhibit 2 - Clinic_B", "Exhibit 2 - Clinic_B"), "names an exhibit number twice"), (("Exhibit 1 - Clinic_A", "Exhibit 2 - Clinic_B",
      "Exhibit 3 - Clinic_C"), "[1, 2, 3]"), (("Exhibit 1 - Clinic_A", "Exhibit 2 - Elsewhere"), "does not name Clinic_B")],
)  # fmt: skip
def test_the_exhibit_list_is_exactly_the_exhibits_code_cut(exhibits: tuple, why: str) -> None:
    found = CC.problems(_doc(exhibits=exhibits), _exp())
    assert any(why in p for p in found), found


def test_a_value_no_record_of_the_job_states_is_refused_and_a_spelled_date_is_read() -> None:
    found = CC.problems(_doc(summary=("Pain", "Pain 8/10 since 2019")), _exp())
    assert any('"Medical Summary" states' in p and "8/10" in p and "2019" in p for p in found), found
    assert CC.problems(_doc(summary=("Seen", "First seen March 4, 2025; BP 142/90")), _exp()) == []
    assert CC.problems(_doc(summary=("Seen", "First seen March 5, 2025")), _exp()) != []


@pytest.mark.parametrize("past", [("TBD", "None stated"), ("[insert provider]", "None"), ("x", "None stated")])
def test_no_placeholder_or_base_filler_is_left(past: tuple) -> None:
    found = CC.problems(_doc(past=past), _exp())
    assert any("placeholder" in p for p in found), found


def test_an_update_keeps_every_delivered_row_and_places_codes_new_rows_by_date() -> None:
    old = [(["01/10/2025", "Clinic Z", "Earlier visit.", "Exhibit 1 - p. 1"], "2025-01-10"),
           (["05/01/2025", "Clinic Z", "Later visit.", "Exhibit 1 - p. 2"], "2025-05-01")]  # fmt: skip
    new = [(ROWS[0], "2025-03-04")]
    exp = _exp(old_rows=old, new_dated=new, exhibits=[(1, "Clinic_A")])
    placed = [old[0][0], ROWS[0], old[1][0]]
    assert CC.problems(_doc(timeline=placed, exhibits=("Exhibit 1 - Clinic_A",)), exp) == []
    changed = [[*old[0][0][:2], "Earlier visit, edited.", old[0][0][3]], ROWS[0], old[1][0]]
    assert any(
        "row 1 differs" in p for p in CC.problems(_doc(timeline=changed, exhibits=("Exhibit 1 - Clinic_A",)), exp)
    )


# -- the step on the fictional matter ----------------------------------------------------------------------


def test_the_composed_chronology_is_what_is_filed_in_the_short_form(tmp_path: Path) -> None:
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    filed = cs.filed(ctx, cs.CHRONOLOGY)
    assert short_form.problems(filed) == []
    rows = [r["cells"] for r in sorted(ctx.results["cite"]["rows"], key=lambda r: (r["date"] is None, r["date"] or ""))]
    found = table.find(table.read_xml(filed), ctx.results["measure"]["columns"])
    assert [table.cells_of(r) for r in found.data()] == rows
    job = json.loads(ctx.given["compose"]["job.json"])
    assert job["timeline"]["rows"] == rows, "the composer is given code's rows exactly"
    assert [x["name"] for x in job["exhibits"]] == [x["name"] for x in ctx.results["exhibits"]["exhibits"]]
    assert ctx.results["compose"]["repaired"] is False


def test_a_refused_document_gets_one_repair_run_told_what_was_refused(tmp_path: Path, monkeypatch: Any) -> None:
    real = cs.compose_answer

    def first_wrong(kept: dict[str, bytes]) -> bytes:
        good = real(kept)
        if "problems.txt" in kept:  # the repair run: told what code refused, it fixes it
            assert b"Medical Summary" in kept["problems.txt"] and "written.docx" in kept
            return good
        xml = table.read_xml(good).replace("Medical Summary", "Summary of Care")
        return table.with_xml(good, xml)

    monkeypatch.setattr(cs, "compose_answer", first_wrong)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    assert ctx.results["compose"]["repaired"] is True and ctx.results["compose"]["refused_first"]


def test_a_document_refused_twice_holds_layout_refused_and_nothing_is_filed(tmp_path: Path, monkeypatch: Any) -> None:
    real = cs.compose_answer
    monkeypatch.setattr(cs, "compose_answer", lambda kept: table.with_xml(real(kept), table.read_xml(real(kept)).replace(
        "Exhibit List", "Exhibits")))  # fmt: skip
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "compose" and isinstance(outcome, NeedHelp) and outcome.stop_code == "layout_refused", outcome
    assert '"Exhibit List"' in outcome.tried and ctx.effects == []


def test_the_kind_declares_compose_before_file_and_its_stop() -> None:
    from workrunner.core import declaration

    decl = declaration.load(cs.KIND / "kind.toml")
    order = list(decl.order)
    assert order.index("exhibits") < order.index("compose") < order.index("file")
    assert "layout_refused" in decl.stops and "compose" in next(s.after for s in decl.steps if s.id == "file")


def test_an_update_into_a_delivered_short_form_keeps_its_rows_and_exhibit_list(tmp_path: Path) -> None:
    """The delivered chronology in the short form: its timeline rows unchanged and its exhibit list kept, the new
    rows placed by date and the new exhibits added after it."""
    rows = [r["cells"] for r in cs.KEY["update"]["must_stay_byte_identical"]]
    delivered = paper.docx([
        ("title", "Medical Chronology"),
        ("heading", "Records Reviewed and Limitations"), ("line", "Earlier records."),
        ("heading", "Treatment Timeline"), ("table", [cs.COLUMNS, *rows]),
        ("heading", "Past Treatment History"), ("table", [["Provider", "Treatment"], ["None", "None stated"]]),
        ("heading", "Diagnostic Highlights"), ("table", [["Study", "Finding"], ["None", "None stated"]]),
        ("heading", "Medical Summary"), ("table", [["Item", "Summary"], ["Client", "As delivered"]]),
        ("heading", "Exhibit List"), ("line", "Exhibit 3 - Palo_Verde_PT_Records"),
    ])  # fmt: skip
    ctx = cs.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / cs.CHRONOLOGY).write_bytes(delivered)
    # No exhibit file beside it: the delivered list alone keeps the new exhibits from reusing its number.
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    filed = cs.filed(ctx, cs.CHRONOLOGY)
    kept = [table.cells_of(r) for r in table.find(table.read_xml(filed), cs.COLUMNS).data()]
    assert [r for r in kept if r in rows] == rows, "every delivered row, unchanged and in order"
    listed = CC._text(CC.sections(table.read_xml(filed))[CC.EXHIBITS])
    assert listed.startswith("Exhibit 3 - Palo_Verde_PT_Records") and "Exhibit 4 - " in listed
