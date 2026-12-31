"""From briefs v5 code builds the short-form chronology and the compose run writes only the narrative code cannot;
an update writes only what changed (compose_build.py, compose_narrative.py). On the fictional matter FX-0412 and
made-up bases; every name, date and value is invented."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common, compose_build as CB, compose_check as CC, compose_content as CN
from packs.law_ca.chronology import compose_narrative as NA, paper, table
from packs.law_ca.tests import chron_support as cs
from document_deliverables.runs.api import Done, NeedHelp


def _region(doc: bytes, name: str) -> str:
    xml = table.read_xml(doc)
    span = CB.regions(xml)[name]
    return xml[span.start : span.end]


def _row_bytes(doc: bytes) -> list[str]:
    region = _region(doc, CC.SUMMARY)
    return [region[r.start : r.end] for r in table.spans(region, "w:tr")]


# -- the step on the fictional matter ---------------------------------------------------------------------------


def test_the_compose_run_is_never_given_a_row_and_its_reply_cannot_change_one(tmp_path: Path, monkeypatch: Any) -> None:
    honest = tmp_path / "honest"
    honest.mkdir()
    ctx = cs.Ctx(honest)
    assert cs.run(ctx)[0] == "file"
    task = json.loads(ctx.given["compose"]["job.json"])
    assert not {"content", "visits", "medical_summary", "exhibit_list"} & set(task), "no row is sent to be typed"
    assert task["write"] == ["title", "records", "diagnostic_note"]

    real = cs.narrative_answer

    def meddling(kept: dict[str, bytes]) -> dict[str, Any]:
        said = real(kept)
        said["title"] = ["Chronology of Treatment", "Prepared for counsel"]
        said["medical_summary"] = [["01/01/2020", "Nowhere Clinic"], ["Findings: invented."]]  # not asked: ignored
        said["exhibit_list"] = [["9", "Invented"]]
        return said

    monkeypatch.setattr(cs, "narrative_answer", meddling)
    other = tmp_path / "other"
    other.mkdir()
    ctx2 = cs.Ctx(other)
    step, outcome = cs.run(ctx2)
    assert step == "file" and isinstance(outcome, Done), outcome
    a, b = cs.filed(ctx, cs.CHRONOLOGY), cs.filed(ctx2, cs.CHRONOLOGY)
    for name in (CC.SUMMARY, CC.TIMELINE, CC.HISTORY, CC.EXHIBITS):
        assert _region(a, name) == _region(b, name), f"{name}: code's, byte for byte, whatever the run said"
    assert _region(a, "") != _region(b, ""), "the title is the run's"
    rows = CC.summary_rows(b)
    assert len(rows) == len(ctx2.results["cite"]["rows"]) and not any("Nowhere Clinic" in r[0] for r in rows)
    assert "<w:b/>" in _row_bytes(b)[0], "each paragraph's heading is a bold label, as the firm's examples set it"


def test_an_update_writes_only_what_its_new_records_change(tmp_path: Path) -> None:
    rows = [r["cells"] for r in cs.KEY["update"]["must_stay_byte_identical"]]
    delivered = cs.short_form_docx(rows)
    ctx = cs.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / cs.CHRONOLOGY).write_bytes(delivered)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    task = json.loads(ctx.given["compose"]["job.json"])
    assert task["write"] == ["records"] and task["delivered"]["records"] == ["Earlier records."]
    assert "delivered.docx" not in ctx.given["compose"], "the delivered document is not sent to be retyped"
    filed = cs.filed(ctx, cs.CHRONOLOGY)
    assert _region(filed, "") == _region(delivered, ""), "the title, byte for byte"
    assert _region(filed, CC.DIAGNOSTIC) == _region(delivered, CC.DIAGNOSTIC), "no new code: untouched"
    old = _row_bytes(delivered)
    assert [r for r in _row_bytes(filed) if r in old] == old, "every delivered row, byte for byte, in order"
    assert len(_row_bytes(filed)) > len(old)
    assert _region(filed, CC.RECORDS) != _region(delivered, CC.RECORDS)
    listed = _region(delivered, CC.EXHIBITS)
    kept = [listed[r.start : r.end] for r in table.spans(listed, "w:tr")]
    assert all(r in _region(filed, CC.EXHIBITS) for r in kept), "the delivered exhibit rows, byte for byte"
    assert ctx.results["compose"]["wrote"] == ["records"]


def test_a_refused_narrative_gets_one_repair_and_a_second_refusal_holds(tmp_path: Path, monkeypatch: Any) -> None:
    real = cs.narrative_answer

    def first_wrong(kept: dict[str, bytes]) -> dict[str, Any]:
        said = real(kept)
        if "problems.txt" not in kept:
            said["records"] = ["9 files were reviewed, 99 pages in all."]
        else:
            assert b"Records Reviewed" in kept["problems.txt"] and b"99" in kept["written.json"]
        return said

    monkeypatch.setattr(cs, "narrative_answer", first_wrong)
    (tmp_path / "a").mkdir()
    ctx = cs.Ctx(tmp_path / "a")
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    assert ctx.results["compose"]["repaired"] is True

    monkeypatch.setattr(cs, "narrative_answer", lambda kept: {**real(kept), "title": "not a list"})
    (tmp_path / "b").mkdir()
    ctx = cs.Ctx(tmp_path / "b")
    step, outcome = cs.run(ctx)
    assert step == "compose" and isinstance(outcome, NeedHelp) and outcome.stop_code == "layout_refused", outcome
    assert '"title"' in outcome.tried and ctx.effects == []
    assert [k for k, _ in ctx.calls if k.startswith("compose")] == ["compose", "compose:repair"]


def test_a_repair_that_writes_nothing_says_why(tmp_path: Path, monkeypatch: Any) -> None:
    real = cs.visit_answer

    def answer(call_key: str, kept: dict[str, bytes]) -> Any:
        if call_key == "compose":
            return {"narrative.json": {"title": []}}
        if call_key == "compose:repair":
            return {"reason.txt": b"the examples could not be opened"}
        return real(call_key, kept)

    monkeypatch.setattr(cs, "visit_answer", answer)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "compose" and isinstance(outcome, NeedHelp), outcome
    assert "the repair wrote no narrative.json: the examples could not be opened" in outcome.tried


# -- the form ----------------------------------------------------------------------------------------------------


def test_the_form_no_longer_asks_for_a_word_file_and_a_form_json_alone_is_enough(tmp_path: Path) -> None:
    assert "chronology.docx" not in common.brief("form", "v5") and "form.json" in common.brief("form", "v5")
    ctx = cs.Ctx(tmp_path)
    real = ctx._made

    def form_only(call_key: str, kept: dict[str, bytes]) -> dict[str, Any]:
        made = real(call_key, kept)
        return {"form.json": made["form.json"]} if call_key.startswith("form") else made

    ctx._made = form_only  # type: ignore[method-assign]
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), outcome
    assert ctx.briefs["form"] == common.brief("form", "v5")
    assert "document" not in ctx.results["write"] and "document" not in ctx.results["check"]


# -- a firm base the fix was not built from -----------------------------------------------------------------------

VISITS = [
    {"date": "2024-02-11", "left": ["02/11/2024", "Mesa Ridge Clinic"], "exhibits": [[1, 1]], "marks": "",
     "paragraphs": [["Assessment", "Low back pain, M54.5. (Exhibit 1 - p. 1)"]]},
    {"date": "2024-05-20", "left": ["05/20/2024", "Copper Hill Imaging"], "exhibits": [[2, 1], [2, 2]], "marks": "",
     "paragraphs": [["Impression", "Disc bulge at L4-5. (Exhibit 2 - p. 1-2)"]]},
]  # fmt: skip
GAPS = CN.gap_lines([v["date"] for v in VISITS], 60, "2024-01-15")
EXHIBITS = [["1", "Mesa Ridge Clinic"], ["2", "Copper Hill Imaging"]]
_BULLET = '<w:pPr><w:pStyle w:val="ListBullet"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="7"/></w:numPr></w:pPr>'
_OWN_GAP = ('<w:p><w:pPr><w:pStyle w:val="GapLine"/><w:jc w:val="left"/></w:pPr><w:r><w:rPr><w:i/></w:rPr>'
            '<w:t xml:space="preserve">Treatment Gap  Jan 2, 2020 - Apr 2, 2020  (91 days)</w:t></w:r></w:p>')  # fmt: skip


def _variant_base() -> bytes:
    """Another firm's base: a letterhead table above the title, a subtitle, an intro line and bullets under Records
    Reviewed, its own gap line, an own line after a three-column Diagnostic Highlights table, an Exhibit List whose
    header reads otherwise."""
    doc = paper.docx([
        ("table", [["Lawson Pike LLP | 100 Example Way"]]),
        ("title", "MEDICAL CHRONOLOGY"), ("line", "Client: [client]"),
        ("heading", "Records Reviewed and Limitations"), ("line", "We reviewed the following."), ("line", "BULLET x"),
        ("heading", "1. Treatment Timeline"), ("line", "OWN GAP"), ("line", ""),
        ("heading", "2. Past Treatment History"), ("table", [cs.SUMMARY_HEADS, ["x", "x", "x", "x"]]),
        ("heading", "3. Diagnostic Highlights"), ("table", [["Code", "Diagnosis", "Source"], ["x", "x", "x"]]),
        ("line", "Key diagnoses as the records state them."),
        ("heading", "4. Medical Summary"), ("table", [["x", "x"]]),
        ("heading", "5. Exhibit List"), ("table", [["Exhibit", "Records"], ["x", "x"]]),
    ])  # fmt: skip
    xml = table.read_xml(doc)
    xml = xml.replace('<w:p><w:r><w:t xml:space="preserve">BULLET x</w:t></w:r></w:p>',
                      f'<w:p>{_BULLET}<w:r><w:t xml:space="preserve">BULLET x</w:t></w:r></w:p>')  # fmt: skip
    xml = xml.replace('<w:p><w:r><w:t xml:space="preserve">OWN GAP</w:t></w:r></w:p>', _OWN_GAP)
    return table.with_xml(doc, xml)


def _exp(base: bytes, **over: Any) -> CC.Expected:
    raw = {"visits": VISITS, "gaps": GAPS, "history": CN.history(VISITS), "exhibit_rows": EXHIBITS,
           "record_pool": CC.pool_of(["2 files 3 pages"]), "pool": CC.pool_of([json.dumps(VISITS), table.text_of(table.read_xml(base))]),
           "icd": {"M54.5"}, "headings": ("Assessment", "Impression"), "filler": CC.filler_of(base),
           "gap_style": CC.gap_style_of(table.read_xml(base))}  # fmt: skip
    return CC.Expected(**{**raw, **over})


def test_a_firm_base_laid_out_otherwise_is_built_in_its_own_shape_and_passes_codes_check() -> None:
    base = _variant_base()
    exp = _exp(base)
    plan = NA.plan_of(exp, None)
    assert plan.keys() == ["title", "records", "diagnostic"] and plan.codes == ["M54.5"]
    columns = CB.header_of(table.read_xml(base), CC.DIAGNOSTIC)
    assert columns == ["Code", "Diagnosis", "Source"]
    said, why = NA.shape({"title": ["MEDICAL CHRONOLOGY", "Client: Robin Example"],
                          "records": ["We reviewed the following.", "2 files, 3 pages."],
                          "diagnostic": [["M54.5", "Low back pain", "Exhibit 1"]]}, plan, len(columns))  # fmt: skip
    assert why == [] and said is not None
    doc = CB.build(base, table.read_xml(base), exp, said, plan, 0)
    assert CC.problems(doc, exp) == []
    assert "Lawson Pike LLP" in _region(doc, ""), "the letterhead table stays"
    assert _region(doc, CC.RECORDS).count(_BULLET) == 1, "the bullet line set as the base's bullet"
    assert "Key diagnoses as the records state them." in table.text_of(_region(doc, CC.DIAGNOSTIC)), "its line stays"
    gaps = [p for p in re.findall(r"<w:p>.*?</w:p>", _region(doc, CC.TIMELINE)) if "Treatment Gap" in p]
    assert len(gaps) == 1 and 'w:val="GapLine"' in gaps[0] and "Jan 2, 2020" not in gaps[0]
    assert [[str(n), d] for n, d in CC.listed_exhibits(doc)] == EXHIBITS


def test_the_shape_reads_only_what_was_asked() -> None:
    plan = CB.Plan(update=False, title=True, records=True, diagnostic="rows", codes=["M54.5", "S13.4"])
    _said, why = NA.shape({"title": ["T"], "records": ["R"], "diagnostic": [["M54.5", "x", ""]]}, plan, 3)
    assert any("S13.4" in w for w in why), "a code given with no row"
    _said, why = NA.shape({"title": ["T"], "records": ["R"], "diagnostic": [["M54.5", "S13.4"]]}, plan, 3)
    assert why and "rows of 3 cells" in why[0]
    said, why = NA.shape({"title": ["T"], "records": ["R"], "extra": 1,
                          "diagnostic": [["M54.5", "x", ""], ["S13.4", "y", ""]]}, plan, 3)  # fmt: skip
    assert why == [] and said is not None and "extra" not in said
    assert NA.shape([], plan, 3)[0] is None


@pytest.mark.parametrize(("had", "mode"), [(True, "append"), (False, "replace")])
def test_an_update_adds_rows_only_for_codes_the_delivered_list_lacks(had: bool, mode: str) -> None:
    base = _variant_base()
    rows = [["M54.5", "Low back pain", "Exhibit 1"]] if had else [["x", "x", "x"]]
    delivered = paper.docx([
        ("title", "MEDICAL CHRONOLOGY"),
        ("heading", "Records Reviewed and Limitations"), ("line", "2 files, 3 pages."),
        ("heading", "1. Treatment Timeline"),
        ("heading", "2. Past Treatment History"), ("table", [cs.SUMMARY_HEADS, *CN.history(VISITS[:1])]),
        ("heading", "3. Diagnostic Highlights"), ("table", [["Code", "Diagnosis", "Source"], *rows]),
        *([] if had else [("line", "The records state no ICD codes.")]),
        ("heading", "4. Medical Summary"), ("table", [["02/11/2024\nMesa Ridge Clinic", "Earlier visit. (Exhibit 1 - p. 1)"]]),
        ("heading", "5. Exhibit List"), ("table", [["Exhibit", "Records"], ["1", "Mesa Ridge Clinic"]]),
    ])  # fmt: skip
    dxml = table.read_xml(delivered)
    old = CC.old_dated(CC.summary_rows(delivered))
    exp = _exp(base, visits=VISITS[1:], icd={"M54.5", "S13.4"}, old_rows=old,
               gaps=CN.gap_lines(["2024-02-11", "2024-05-20"], 60, "2024-01-15"),
               history=CN.history([{"left": ["02/11/2024", "Mesa Ridge Clinic"], "date": "2024-02-11",
                                    "exhibits": [(1, 1)]}, VISITS[1]]))  # fmt: skip
    plan = NA.plan_of(exp, dxml)
    assert plan.diagnostic == mode and plan.codes == (["S13.4"] if had else ["M54.5", "S13.4"])
    NA.widen(exp, dxml)
    new = [[c, "Stated", ""] for c in plan.codes]
    said, why = NA.shape({"records": ["2 files, 3 pages."], "diagnostic": new}, plan, 3)
    assert why == [] and said is not None
    doc = CB.build(delivered, table.read_xml(base), exp, said, plan, len(CC.listed_exhibits(delivered)))
    assert CC.problems(doc, exp) == []
    text = table.text_of(_region(doc, CC.DIAGNOSTIC))
    assert "no ICD codes" not in text and all(c in text for c in ("M54.5", "S13.4"))
    if had:
        was = _region(delivered, CC.DIAGNOSTIC)
        assert all(was[r.start : r.end] in _region(doc, CC.DIAGNOSTIC) for r in table.spans(was, "w:tr"))
    assert _region(doc, "") == _region(delivered, "")


def test_a_section_code_has_no_place_to_write_is_a_build_error_not_a_repair() -> None:
    base = paper.docx([
        ("title", "Medical Chronology"),
        ("heading", "Records Reviewed and Limitations"), ("heading", "1. Treatment Timeline"),
        ("heading", "2. Past Treatment History"), ("table", [cs.SUMMARY_HEADS]),
        ("heading", "3. Diagnostic Highlights"), ("table", [cs.DIAGNOSTIC_HEADS]),
        ("heading", "4. Medical Summary"), ("table", [["x", "x"]]),
        ("heading", "5. Exhibit List"), ("line", "No table here."),
    ])  # fmt: skip
    exp = _exp(base, icd=set())
    with pytest.raises(CB.BuildError):
        CB.build(base, table.read_xml(base), exp, {"title": ["T"], "records": ["R"], "diagnostic_note": "N"},
                 NA.plan_of(exp, None), 0)  # fmt: skip
