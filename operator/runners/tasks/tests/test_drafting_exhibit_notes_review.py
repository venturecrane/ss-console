"""Attorney-notes lines written by the kind's code pass the review's own wording check.

Until 2026-12-01 four such lines said "by code" (the exhibit index's, a
rejected challenge item's, the opening demand's, a layout-only form revision's),
and the review refuses the system's own vocabulary ("by code",
``review._INTERNAL``) as a must-fix, so those tasks were held at review. Each
line here is produced by the kind's own function. Every value is invented.
"""

from __future__ import annotations


from tasks.drafting import opening_demand, review


def _clean(lines: list[str]) -> None:
    text = "\n".join(lines)
    assert lines, "the function wrote no notes line"
    found = review._artifact_findings("discovery_response", [], text)
    assert not [f for f in found if "vocabulary" in str(f)], found
    assert review._INTERNAL.search(text) is None, text


def _said(line: str) -> list[review.Finding]:
    return [f for f in review._artifact_findings("discovery_response", [], line) if f.check == "9 notes wording"]


def test_a_note_that_names_our_work_by_todays_word_is_found():
    """FALSIFIER: leave today's words out of ``both_names.PHRASES``."""
    for line in ("Left out by a task rule.", "Both were made under the task.", "Per the task's budget, two were cut."):
        assert [f.grade for f in _said(line)] == [review.MUST], line


def test_a_note_about_a_persons_tasks_passes():
    for line in (
        "Request 9 asks for each task he performed; the task's physical demands are not in the record.",
        "The county's task force worked under the task order.",
    ):
        assert _said(line) == [], line


def test_the_opening_demand_line_passes():
    from test_drafting_briefpage import CLS, DEMAND, _chart, _md

    md = _md(_chart([("Past medical expenses", "$1,000.00")], "$1,000.00"))
    _out, lines = opening_demand.fill(md, {"opening_demand": DEMAND}, CLS)
    _clean(lines)
