"""The billing read's
selection and provider spine (drafting/howell.py). Fictional fixtures."""

from __future__ import annotations

import pytest
from tasks.drafting import howell

# ---- billing selection --------------------------------------------------------


def _doc(name, folder="/MEDICAL", chars=3000):
    return {"name": name, "folder": folder, "chars": chars}


LEDGER_TEXT = "Date of Service  CPT  Charges  Payments  Adjustments\n" + "\n".join(
    f"02/0{i}/2026 9721{i} ${100 + i}.00 $0.00 $0.00" for i in range(1, 7)
)


@pytest.mark.parametrize(
    "row, text, want",
    [
        (_doc("Northfield PT bill.pdf"), "", True),  # named
        (_doc("pellman 10.5.23--", folder="/LIENS"), "", True),  # in a LIENS folder
        (_doc("records and billing packet"), "", True),  # 'billing' in the name
        (_doc("scan 0042"), LEDGER_TEXT, True),  # reads as a ledger
        (_doc("letter re treatment", chars=2000), "Please note our lien of $365.00 on this account.", True),
        (_doc("FULL DEMAND", folder="/DEMAND", chars=307_669), "a lien ... total charges $41,400.00", False),
        (_doc("Deposition of plaintiff", chars=90_000), "Q. Is there a lien? A. Yes, $5,000.00.", False),
        (_doc("RELEASE & SET SMT --", folder="/(root)"), "Total $38,970.00 lien", False),
        (_doc("Retainer agreement"), "balance due $500.00", False),
    ],
)
def test_billing_selection(row, text, want):
    assert howell.is_billing(row, text) is want


# ---- provider spine -----------------------------------------------------------

TAB = [
    {"provider": "Dr. Okonkwo", "charges": [{"amount": "87950.0"}]},
    {"provider": "Mara Halvorsen Massage Therapist", "charges": [{"amount": "640.0"}]},
    {"provider": "Northgate Orthopedic Consultants Inc", "charges": [{"amount": "3550.0"}]},
]


def _brow(provider, billed, name="bill"):
    return {
        "provider": provider,
        "kind": "bill",
        "row_type": "stated_total",
        "payer": None,
        "doc": {"id": name, "name": name},
        "date_of_service": None,
        "billed": billed,
        "paid": None,
        "outstanding": None,
    }


def test_billing_rows_join_their_medicals_tab_provider():
    rows = [
        _brow("Dana K. Okonkwo, M.D.", "$87,950.00", "a"),
        _brow("Mara Halverson", "$640.00", "b"),  # misspelled on the bill
        _brow("Northgate Orthopaedic Consultants, Inc. ($3,550.00 reduced/Staff)", "$3,550.00", "c"),
    ]
    table = howell.build(rows, TAB, [])
    assert sorted(t["provider"] for t in table) == sorted(m["provider"] for m in TAB)


def test_vendors_stay_out_and_off_tab_treaters_are_marked():
    out: list[str] = []
    rows = [
        _brow("Summit Litigation Solutions", "$563.75", "v1"),
        _brow("Lena Ortiz & Associates, LLC", "$4,387.50", "v2"),
        _brow("Ridgeview Interventional Pain", "$1,100.00", "t1"),
    ]
    table = howell.build(rows, TAB, out)
    names = [t["provider"] for t in table]
    assert not any("Summit" in n or "Ortiz" in n for n in names)
    assert len(out) == 2
    ridge = [n for n in names if n.startswith("Ridgeview")]
    assert ridge and howell.OFF_TAB in ridge[0]


def test_without_a_medicals_tab_every_provider_is_its_own_row():
    table = howell.build([_brow("Summit Litigation Solutions", "$563.75")], [], [])
    assert [t["provider"] for t in table] == ["Summit Litigation Solutions"]


# ---- review falsifiers (PR #3098) ------------------------------------------------


def test_a_truncated_answer_is_not_read_as_its_inner_array():
    assert howell._parse_json_array('[{"provider": "x", "lines": [{"a": 1}]') is None


def test_a_lien_agreement_is_a_billing_document():
    assert howell.is_billing({"name": "Medical Lien Agreement", "folder": "/MISC", "chars": 9000}, "") is True


def test_a_treater_named_associates_llc_is_not_a_vendor():
    rows = [_brow("Valley Pain Associates, LLC", "$900.00", "p1")]
    table = howell.build(rows, TAB, [])
    assert any(t["provider"].startswith("Valley Pain") for t in table)


def test_a_provider_listed_twice_on_the_tab_still_matches():
    tab = [*TAB, {"provider": "Dr. Okonkwo", "charges": [{"amount": "1.0"}]}]
    rows = [_brow("Dana K. Okonkwo, M.D.", "$87,950.00", "a")]
    out: list[str] = []
    howell.build(rows, tab, out)
    assert out == []
