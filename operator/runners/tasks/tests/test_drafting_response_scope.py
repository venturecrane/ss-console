"""Files sort into the closed categories by deepest folder, then name, then
extension, then a provider's folder; a firm's patterns replace the default.
Every name invented."""

from __future__ import annotations

import pytest
from drafting_testkit import firm_data
from tasks.drafting import response_scope as rs


PATS = rs.patterns(None)


def _row(i, name, folder="/", ext=".pdf", **kw):
    return {"id": f"d{i}", "name": name, "folder": folder, "ext": ext, **kw}


@pytest.mark.parametrize(
    "row, want",
    [
        (_row(1, "ER bill 1-15-26.pdf", "/Medical"), "billing"),  # a bill in a medical folder is still a bill
        (_row(2, "visit.pdf", "/Medical/Bills"), "billing"),  # the deepest folder first
        (_row(3, "Medical records.pdf", "/Discovery"), "prior_discovery"),  # the deepest folder wins over the name
        (_row(15, "Records.pdf", "/Discovery/Medical"), "medical_records"),
        (_row(4, "Summons.pdf", "/Court"), "pleadings"),
        (_row(5, "CHP report.pdf"), "incident_report"),
        (_row(6, "Paystubs 2025.pdf", "/Wage loss"), "employment_wage"),
        (_row(7, "dec page.pdf", "/1st party"), "insurance"),
        (_row(8, "Medicare conditional payment.pdf"), "insurance"),
        (_row(9, "note.msg", "/Mail", ext=".msg"), "correspondence"),
        (_row(10, "IMG_0042.jpg", "/Scene", ext=".jpg"), "photographs"),
        (_row(11, "styles.css", "/Saved page_files", ext=".css"), "other"),
        (_row(12, "costs.pdf", "/Accounting"), "other"),  # a firm cost folder is never billing
        (_row(13, "visit 2-2-26.pdf", "/Exampletown Spine Center"), "medical_records"),  # a provider's folder
        (_row(14, "misc.pdf", "/Loose"), "other"),
    ],
)
def test_files_sort_into_one_category_each_by_the_default_patterns(row, want):
    assert rs.categorize(row, PATS, ["Exampletown Spine Center"]) == want


def test_a_firm_pattern_list_replaces_the_default_and_is_a_closed_shape():
    pats = rs.patterns({rs.KEY: {"patterns": {"billing": [r"\bCHARGES\b"]}}})
    assert rs.categorize(_row(1, "ER bill.pdf"), pats) == "other"  # BILL is no longer the firm's word
    assert rs.categorize(_row(2, "ER charges.pdf"), pats) == "billing"
    assert rs.validate({"patterns": {"billing": ["("]}})[0].startswith("response_scope.patterns.billing: invalid")
    assert rs.validate({"patterns": {"receipts": ["x"]}})
    assert rs.validate({"categories": {}})
    data = firm_data(inputs={}, **{rs.KEY: {"patterns": {"nonsense": ["x"]}}})
    from tasks.drafting import firm

    assert any(p.startswith("response_scope.patterns.nonsense") for p in firm.validate(data))
    assert not any(
        p.startswith("response_scope")
        for p in firm.validate(firm_data(inputs={}, **{rs.KEY: {"patterns": {"billing": ["BILL"]}}}))
    )
