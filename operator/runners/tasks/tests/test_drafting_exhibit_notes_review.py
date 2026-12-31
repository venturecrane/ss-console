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


def test_the_opening_demand_line_passes():
    from test_drafting_briefpage import CLS, DEMAND, _chart, _md

    md = _md(_chart([("Past medical expenses", "$1,000.00")], "$1,000.00"))
    _out, lines = opening_demand.fill(md, {"opening_demand": DEMAND}, CLS)
    _clean(lines)
