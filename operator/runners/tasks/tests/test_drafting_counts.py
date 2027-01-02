"""One decision says whether a set over the statutory limit needs its declaration,
and the format check holds the document to it. Every name and number is invented."""

from __future__ import annotations


import pytest

from tasks.drafting import counts


# ---- the one declaration decision -----------------------------------------------------------


@pytest.mark.parametrize(
    "variant, count, prior, want",
    [
        ("special_interrogatories", 36, 0, "decl_2030_050"),
        ("special_interrogatories", 35, 0, None),
        ("special_interrogatories", 20, 16, "decl_2030_050"),
        ("requests_for_admission", 36, 0, "decl_2033_050"),
        ("requests_for_admission", 30, 6, "decl_2033_050"),
        ("requests_for_admission", 35, 0, None),
        ("requests_for_admission", 0, 40, None),
        ("requests_for_production", 90, 0, None),
    ],
)
def test_one_decision_for_both_declarations(variant, count, prior, want):
    assert counts.declaration(variant, count, prior) == want
