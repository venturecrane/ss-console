"""Attorney-notes lines written by the lane's code pass the review's own wording check.

Until 2026-12-01 four such lines said "by code" (the exhibit index's, a
rejected challenge item's, the opening demand's, a layout-only form revision's),
and the review refuses the system's own vocabulary ("by code",
``review._INTERNAL``) as a must-fix, so those jobs were held at review. Each
line here is produced by the lane's own function. Every value is invented.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jobs.drafting import amended, challenge, exhibit_index, opening_demand, review, served as served_mod
from jobs.drafting.forms import policy, revise_hook


def _clean(lines: list[str]) -> None:
    text = "\n".join(lines)
    assert lines, "the function wrote no notes line"
    found = review._artifact_findings("discovery_response", [], text)
    assert not [f for f in found if "vocabulary" in str(f)], found
    assert review._INTERNAL.search(text) is None, text


def test_the_exhibit_notes_pass_the_reviews_wording_check(tmp_path):
    rec = {
        "listed": [{"letter": "A", "title": "SAMPLE RECORDS", "requests": [1, 2], "files": ["Example Clinic.pdf"]}],
        "unproduced": [{"letter": "B", "title": "SAMPLE BILLS", "files": [{"name": "Example ledger.pdf"}]}],
        "unresolved": [[3, "it produces from Exhibit C, and there is no Exhibit C"]],
        "left_out": [{"name": "Example letter.pdf", "reason": "a letter"}],
        "walled": 1,
    }
    (tmp_path / exhibit_index.RECORD).write_text(json.dumps(rec), encoding="utf-8")
    lines = exhibit_index.notes(tmp_path)
    assert lines[0].startswith("Index of Exhibits: written from the exhibit each response produces from")
    _clean(lines)


def test_a_document_with_no_page_kept_leaves_its_exhibit_and_is_named_in_no_note(tmp_path):
    """Review r32 re-read (2026-12-02, its notes_probe.py shape): a document
    every page of which was read and left out was added to ``left_out`` with a
    reason built from the page map, so the notes could print "Sample chart.pdf
    (no page kept when its pages were read (12 another person's))". It now
    leaves its exhibit silently; the page map keeps why, for SMD.
    FALSIFIER: the notes carried a "Not placed in any exhibit" line naming it."""
    from jobs.drafting import exhibit_plan as xp

    (tmp_path / xp.FILE).write_text(json.dumps({"exhibits": [
        {"letter": "A", "title": "Sample Records", "files": [{"id": "1", "name": "Example clinic records.pdf"},
                                                             {"id": "2", "name": "Sample chart.pdf"}]}],
        "left_out": []}))  # fmt: skip
    (tmp_path / xp.PAGE_MAP).write_text(json.dumps({"files": {
        "1": {"sha256": "a", "letter": "A", "kept": [1, 2], "needs_read": [], "left": {}},
        "2": {"sha256": "b", "letter": "A", "kept": [], "needs_read": [], "left": {"other": 12}}}, "rows": []}))  # fmt: skip
    plan = xp.load(tmp_path)
    assert plan is not None and plan["left_out"] == [] and plan["unkept"] == ["2"]
    assert [f["id"] for f in plan["exhibits"][0]["files"]] == ["1"]
    md = "RESPONSE TO REQUEST FOR PRODUCTION NO. 1:\n\nResponding party will produce Exhibit A.\n"
    _doc, rec = exhibit_index.write(md, plan)
    exhibit_index.keep(tmp_path, rec)
    text = "\n".join(exhibit_index.notes(tmp_path))
    assert "Sample chart.pdf" not in text and "Not placed" not in text and "another person" not in text
    assert "Exhibit A (Sample Records), Request No. 1: Example clinic records.pdf" in text


def test_an_amended_units_rejected_item_line_passes(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"units": [{"key": "u1", "numbers": ["1"], "served": 0}]}))
    (tmp_path / served_mod.PLAN).write_text(
        json.dumps({"sets": [{"set_type": "special_interrogatories", "set_number": 1}]})
    )
    item = challenge.Item("special_interrogatories", 1, ("1",), "the answer is evasive", "Example letter.pdf", 2)
    challenge.save(tmp_path, challenge.Challenges([{"name": "Example letter.pdf"}], [item], ["an invented item"]))
    lines = amended.unit_notes(tmp_path, "u1")
    assert any(ln.startswith("Not confirmed, left out: an invented item") for ln in lines), lines
    _clean(lines)


def test_the_opening_demand_line_passes():
    from test_drafting_briefpage import CLS, DEMAND, _chart, _md

    md = _md(_chart([("Past medical expenses", "$1,000.00")], "$1,000.00"))
    _out, lines = opening_demand.fill(md, {"opening_demand": DEMAND}, CLS)
    _clean(lines)


def test_a_layout_only_form_revisions_notes_pass(tmp_path: Path):
    from test_forms_answer_stage import POLICY, Door
    from test_forms_revise import _delivered

    rec, _pol, _inp = _delivered()
    rec = {**rec, "paper_template": "Caption\n\n{{FORM RESPONSES}}\n"}
    written: dict[str, Any] = {}

    def atomic(name: str, text: str) -> None:
        written[name] = text

    run = SimpleNamespace(
        data=tmp_path,
        job=SimpleNamespace(request_text="Please put each subpart on its own line."),
        doorway=Door(),
        firm=SimpleNamespace(data={policy.KEY: copy.deepcopy(POLICY)}, model=lambda _k: "m"),
        log=lambda _m: None,
        revise={"prior_job_id": "01EXAMPLEJOB"},
        _atomic=atomic,
        _write=lambda _n, _d: None,
    )
    revise_hook._revise(run, rec)
    lines = written["notes-final.md"].splitlines()
    assert any(ln.startswith("Sections changed: none (the layout was set again)") for ln in lines), lines
    _clean(lines)
