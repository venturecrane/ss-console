"""Attorney-notes lines written by the lane's code pass the review's own wording check.

Until 2026-12-01 four such lines said "by code" (the exhibit index's, a
rejected challenge item's, the opening demand's, a layout-only form revision's),
and the review refuses the system's own vocabulary ("by code",
``review._INTERNAL``) as a must-fix, so those jobs were held at review. Each
line here is produced by the lane's own function. Every value is invented.
"""

from __future__ import annotations

import json

from jobs.drafting import amended, challenge, exhibit_index, opening_demand, review, served as served_mod
from jobs.drafting.forms import revise_hook, revise_stage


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


def test_a_changed_form_responses_notes_pass():
    from test_forms_revise import _delivered, _record

    got = revise_stage.Revised(
        answers=_delivered()[:2],
        changed={"6.4": ["Example Clinic"]},
        calls=1,
        sections=("6.0",),
        per_attorney=(("6.4", "a"),),
        kept=(("6.4", "a"),),
    )
    lines = revise_hook.notes(_record(), got, newer=True)
    assert "Responses changed: 6.4." in lines and "Kept as your office left it in the file:" in lines, lines
    _clean(lines)
