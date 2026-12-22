"""records_contract.page_reading: the one rule for reading a records page from its text layer or its image.

The ink is measured by the PDF tools (workrunner_adapters/tests/test_page_reading_ink.py, real PDFs); here, the
decision over it. Every value is invented.
"""

from __future__ import annotations

from records_contract import page_reading as PR


def test_a_page_with_few_letters_is_read_from_its_image_whatever_its_ink() -> None:
    assert PR.from_image("Page 7 of 9", None) and PR.from_image("Page 7 of 9", 1.0)
    assert not PR.from_image("x" * PR.TEXT_FLOOR, None)


def test_a_page_whose_ink_lies_outside_its_text_is_read_from_its_image() -> None:
    long = "The patient reports a dull ache in the shoulder. " * 20
    assert PR.from_image(long, PR.INK_IN_TEXT_FLOOR - 0.01)
    assert not PR.from_image(long, PR.INK_IN_TEXT_FLOOR)
    assert not PR.from_image(long, None)  # no ink measured, or none on the page: the letters alone decide


def test_a_papers_own_short_page_is_short_of_it_only_when_empty_or_its_ink_is_elsewhere() -> None:
    assert not PR.layer_short_of_page("EXHIBIT 4", 1.0)
    assert PR.layer_short_of_page("   ", None) and PR.layer_short_of_page("EXHIBIT 4", 0.1)
