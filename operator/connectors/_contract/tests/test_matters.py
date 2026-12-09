"""Which matter a request's own new words name (records_contract.matters). Made-up numbers only.

Critique 1: code reads the matter number from the new message text, as whole tokens, never from quoted
history and never from a number a model typed.
"""

from __future__ import annotations

import pytest

from records_contract import matters

OPEN = ["24-0417", "24-0500", "2026-PI-101"]


def test_a_known_number_in_the_new_words_is_named() -> None:
    assert matters.named("", "Please send the police report for 24-0417. Thanks", OPEN) == ["24-0417"]


def test_the_subject_counts() -> None:
    assert matters.named("Records for 2026-PI-101", "the police report please", OPEN) == ["2026-PI-101"]


def test_a_number_only_in_the_quoted_history_is_not_named() -> None:
    """FALSIFIER: read the whole body instead of ``new_text`` and the quoted 24-0500 is named."""
    body = "Send the police report please.\n\nOn Mon, Dec 7, 2026 at 9:00 AM Dana Example <d@example.com> wrote:\n> re 24-0500"
    assert matters.named("", body, OPEN) == []


@pytest.mark.parametrize(
    "body",
    [
        "Thanks\n-----Original Message-----\nFrom: x\nmatter 24-0500",
        "Thanks\n________________________________\nFrom: Dana Example\nSent: today\n24-0500",
        "Thanks\nFrom: Dana Example <d@example.com>\n24-0500",
        "Thanks\n> 24-0500",
        "Thanks\n---------- Forwarded message ---------\n24-0500",
    ],
)
def test_every_kind_of_quoted_history_is_cut_off(body: str) -> None:
    assert matters.named("", body, OPEN) == []


@pytest.mark.parametrize("body", ["see 124-04178", "see 24-0417-B", "see 24-04170", "file x/24-0417", "id 24-0417x"])
def test_a_number_inside_a_longer_token_is_not_named(body: str) -> None:
    assert matters.named("", body, OPEN) == []


def test_two_matters_named_are_both_returned_in_order() -> None:
    assert matters.named("", "the report for 24-0500 and the bills for 24-0417", OPEN) == ["24-0500", "24-0417"]


def test_a_number_after_the_word_matter_is_named_even_when_not_open() -> None:
    assert matters.named("", "please send the report on matter #99-0001.", OPEN) == ["99-0001"]
    assert matters.named("", "matter no. 24-0417 please", OPEN) == ["24-0417"]


def test_a_number_said_twice_is_one_matter_and_case_is_aside() -> None:
    assert matters.named("re 2026-pi-101", "matter 2026-PI-101, the report", OPEN) == ["2026-PI-101"]


def test_no_number_names_nothing() -> None:
    assert matters.named("Records", "please send the police report", OPEN) == []


@pytest.mark.parametrize("said", ["Matter: 23-0100", "Matter No: 23-0100", "matter#23-0100", "Matter number: 23-0100"])
def test_a_closed_number_after_matter_and_a_colon_is_named_never_no_number(said: str) -> None:
    """Bug review 8a. FALSIFIER: take ``[:#]`` and "No:" out of the after-matter pattern and this is []."""
    assert matters.named("", f"{said}, the police report please", OPEN) == ["23-0100"]


def test_a_year_after_the_word_matter_is_not_a_second_matter() -> None:
    """Bug review 8b. FALSIFIER: count a plain digit run beside a shaped number and this names two."""
    assert matters.named("", "the Vale matter 2024 bills for 24-0417", OPEN) == ["24-0417"]


def test_a_plain_digit_open_number_beside_a_shaped_one_is_not_a_second_matter() -> None:
    """Bug review 8c: a claim number equal to a plain-digit open number is not a second matter."""
    known = [*OPEN, "900417"]
    assert matters.named("", "police report for 24-0417, claim 900417", known) == ["24-0417"]


def test_a_plain_digit_number_alone_still_counts() -> None:
    assert matters.named("", "please send the police report on matter 900417", ["900417"]) == ["900417"]
    assert matters.named("", "police report for 900417 and 900500", ["900417", "900500"]) == ["900417", "900500"]


def test_dates_and_page_ranges_are_not_matters() -> None:
    assert matters.named("", "pages 12-14 of the 3/2/2024 visit, dated 2024-03-04", OPEN) == []
