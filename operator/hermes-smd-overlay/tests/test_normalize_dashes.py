"""The one dash fix: a comma where a comma says the same thing, else untouched."""

from __future__ import annotations

import pytest

from shared.report_render import normalize_dashes


@pytest.mark.parametrize(
    ("text", "fixed"),
    [
        ("The brief is filed — both exhibits too.", "The brief is filed, both exhibits too."),
        ("The adjuster called—she wants the bills.", "The adjuster called, she wants the bills."),
        ("Two are due – one at noon.", "Two are due, one at noon."),
        ("The hearing is at 9 a.m. — please confirm.", "The hearing is at 9 a.m., please confirm."),
        ("He agreed, — then he left.", "He agreed, then he left."),
        ("— call the clerk\n  — file it", "- call the clerk\n  - file it"),
        ('She wrote "yes" — and signed.', 'She wrote "yes", and signed.'),
        ("<p>Filed — see below.</p>", "<p>Filed, see below.</p>"),
    ],
)
def test_a_dash_in_our_own_prose_becomes_a_comma(text: str, fixed: str) -> None:
    assert normalize_dashes(text) == fixed
    assert normalize_dashes(fixed) == fixed


@pytest.mark.parametrize(
    "text",
    [
        "Pages 12–19 cover it.",
        "The range is $50,000—$75,000.",
        "The range is $5 million – $10 million.",
        "The office is open 9:00 a.m. – 5:00 p.m.",
        "It runs 9 a.m. – noon.",
        "Closed January 5 – January 9.",
        "Open Monday – Friday.",
        "The Alvarez–Whitfield file is open.",
        "The post–surgery visit is in it.",
        'The order says "the motion — as amended — is denied" in full.',
        "The order says “the motion — as amended — is denied” in full.",
        "> She wrote — last week — that she agrees.\nNoted.",
        "Filed as demand — signed copy.pdf on the matter.",
        '<a href="https://x.example/a—b">the file</a>',
        "| — | none |",
    ],
)
def test_a_name_a_range_or_a_quotation_is_left_exactly_as_written(text: str) -> None:
    """FALSIFIER: replace every dash, as the first version did."""
    assert normalize_dashes(text) == text
