"""Review 1 on the propounded set (2026-12-07): a limit kept read as waived, a set numbered twice from 1
counted by its distinct numbers, and a declaration's stated count never compared with the set's real one.

Each case is the reviewer's own (review1/t9_propounded.py), on made-up sets.
"""

from __future__ import annotations

import pytest

from packs.law_ca.documents import propounded


@pytest.mark.parametrize(
    "ask",
    [
        "Propound special interrogatories to Defendant. Do not exceed the 35 limit.",
        "Propound RFAs to the driver, but don't go over the limit.",
        "Propound special interrogatories; we waive nothing, stay within the cap and do not exceed the cap.",
        "Propound special interrogatories, never going beyond the limit.",
    ],
)
def test_a_request_that_keeps_the_limit_is_not_a_waiver(ask: str) -> None:
    assert propounded.read(ask).waived is False
    assert "waives the usual limit" not in propounded.told(ask, {})


@pytest.mark.parametrize(
    "ask",
    [
        "Propound 50 special interrogatories; exceed the 35 limit, the declaration is attached.",
        "Special interrogatories to Dana Roe, no limit.",
        "RFAs to the driver, go over the limit if the file supports it.",
        "Propound special interrogatories with a declaration for additional discovery.",
    ],
)
def test_a_request_that_waives_the_limit_still_reads_as_waived(ask: str) -> None:
    assert propounded.read(ask).waived is True


def _labels(numbers: list[int]) -> list[str]:
    return [f"SPECIAL INTERROGATORY NO. {n}: State all facts about {n}." for n in numbers]


def test_a_set_numbered_twice_from_1_counts_every_request_and_needs_the_declaration() -> None:
    made = propounded.made(_labels([*range(1, 31), *range(1, 11)]))
    assert made is not None and made.count == 40
    found = propounded.set_findings("SROG.docx", made, None)
    assert {f["code"] for f in found} == {"declaration_missing", "numbering_broken"}


@pytest.mark.parametrize("numbers", [[1, 2, 4, 5], [1, 2, 2, 3], [2, 1, 3]], ids=["a gap", "a repeat", "out of order"])
def test_numbering_that_does_not_run_in_order_is_noted(numbers: list[int]) -> None:
    made = propounded.made(_labels(numbers))
    assert made is not None
    assert [f["code"] for f in propounded.set_findings("SROG.docx", made, None)] == ["numbering_broken"]


def test_a_later_set_numbered_on_from_the_earlier_counts_its_running_total() -> None:
    # Set Two numbered 36 to 45: ten requests in the set, 45 in all, so the declaration is needed.
    made = propounded.made(_labels(list(range(36, 46))))
    assert made is not None and made.count == 10 and made.running == 45
    codes = [f["code"] for f in propounded.set_findings("SROG.docx", made, None)]
    assert codes == ["declaration_missing"]


def _declared(numbers: list[int], *lines: str) -> list[str]:
    head = "DECLARATION FOR ADDITIONAL DISCOVERY (CODE CIV. PROC. § 2030.050)"
    return [*_labels(numbers), head, *lines]


def test_a_declaration_stating_another_count_is_noted() -> None:
    made = propounded.made(
        _declared(list(range(1, 41)), "I am propounding a total of 36 specially prepared interrogatories.")
    )
    assert made is not None and made.declared
    assert [f["code"] for f in propounded.set_findings("SROG.docx", made, None)] == ["declaration_count_wrong"]


@pytest.mark.parametrize(
    "line",
    [
        "I am propounding a total of 40 specially prepared interrogatories.",
        "This set contains forty (40) interrogatories.",
        "Plaintiff propounds 40 interrogatories in this set.",
    ],
)
def test_a_declaration_stating_the_sets_count_passes(line: str) -> None:
    made = propounded.made(_declared(list(range(1, 41)), line))
    assert made is not None and propounded.set_findings("SROG.docx", made, None) == []


def test_a_declaration_stating_no_count_is_noted() -> None:
    made = propounded.made(_declared(list(range(1, 41)), "Attorney declares the set is warranted."))
    assert made is not None
    assert [f["code"] for f in propounded.set_findings("SROG.docx", made, None)] == ["declaration_count_wrong"]
