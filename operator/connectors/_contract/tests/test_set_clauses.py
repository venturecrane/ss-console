"""Where a set named in a firm's words sits (records_contract/set_clauses.py). Every phrasing is invented."""

from __future__ import annotations

import pytest

from records_contract import set_clauses, set_names


def _refused(text: str, words: str) -> bool:
    m = next(m for m in set_names.mentions(text) if text[m.start : m.end].lower() == words.lower())
    return set_clauses.refused(text, m.start, m.end)


@pytest.mark.parametrize(
    ("text", "mention"),
    [
        ("Send discovery to Jane Doe, but no RFAs this time.", "RFAs"),
        ("Usual discovery to Acme without the RFPs or RFAs", "RFAs"),
        ("Usual discovery to Acme without the RFPs or RFAs", "RFPs"),
        ("SROGs and RFPs to Doe, skip the RFAs", "RFAs"),
        ("We already served form interrogatories last month.", "form interrogatories"),
        ("Everything except requests for admission.", "requests for admission"),
        # Not built from: an inspection demand left out by "leave out".
        ("Send the usual to Lee, leave out the inspection demands.", "inspection demands"),
    ],
)
def test_a_negator_governing_a_set_refuses_it(text: str, mention: str) -> None:
    assert _refused(text, mention)


@pytest.mark.parametrize(
    ("text", "mention"),
    [
        ("Send discovery to Park, and don't skip the form rogs this time.", "form rogs"),
        ("Send discovery to Park, no need to hold off on the FROGs.", "FROGs"),
        ("Send everything to Park, we haven't already served RFAs.", "RFAs"),
        ("Please send discovery to Park. No RFAs? Please include them.", "RFAs"),
        ("Send discovery to Park. No FROGs were served last time, so include them.", "FROGs"),
        ("Send discovery to Park. Without RFAs we cannot prove the case, so make sure they go out.", "RFAs"),
        ("Send no more than 35 RFAs to Doe.", "RFAs"),
        # Not built from: a negator negated by "never", and a question with no other words.
        ("We would never skip the RFPs for Park.", "RFPs"),
        ("No SROGs?", "SROGs"),
    ],
)
def test_a_negated_or_questioned_negator_or_a_statement_refuses_nothing(text: str, mention: str) -> None:
    assert not _refused(text, mention)


@pytest.mark.parametrize(
    ("text", "types"),
    [
        ("No FROGs this time, thanks.", []),
        ("Please fix RFA 3; we already served form interrogatories.", ["requests_for_admission"]),
        ("Thanks. Please also do FROGs to both.", ["form_interrogatories"]),
        ("Looks good, but we also need the form interrogatories.", ["form_interrogatories"]),
        ("Send no more than 35 RFAs to Doe.", ["requests_for_admission"]),
    ],
)
def test_asserted_names_only_the_sets_outside_a_negated_clause(text: str, types: list[str]) -> None:
    assert [m.set_type for m in set_clauses.asserted(text)] == types
