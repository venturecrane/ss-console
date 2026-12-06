"""The margin rule takes off both shapes an extractor gives the pleading line numbers, and the footer.

Interleaved at line starts (the fictional cases' shape), and a block of the
numbers alone before or after the text (a real extractor's shape when the
number column is its own block). Every shape must make the same text.
"""

from __future__ import annotations

from packs.law_ca.discovery import margins

TEXT = ["SPECIAL INTERROGATORY NO. 1:", "State the name of each person who saw the", "INCIDENT."]
FOOTER = "DEFENDANT'S SPECIAL INTERROGATORIES, SET ONE - 2"
WANTED = "SPECIAL INTERROGATORY NO. 1: State the name of each person who saw the INCIDENT."


def _numbers() -> list[str]:
    return [str(n) for n in range(1, 29)]


def test_numbers_interleaved_at_line_starts() -> None:
    raw = "\n".join(f"{n:>2}  {t}" for n, t in zip(range(1, 4), TEXT, strict=True)) + "\n" + FOOTER + "\n"
    assert margins.page_text(raw) == WANTED
    assert margins.footer(raw) == FOOTER


def test_numbers_as_a_block_before_the_text() -> None:
    raw = "\n".join([*_numbers(), *TEXT, FOOTER])
    assert margins.page_text(raw) == WANTED


def test_numbers_as_a_block_after_the_footer_do_not_hide_it() -> None:
    raw = "\n".join([*TEXT, FOOTER, *_numbers()])
    assert margins.page_text(raw) == WANTED
    assert margins.footer(raw) == FOOTER


def test_a_last_line_that_is_no_footer_is_kept() -> None:
    raw = "\n".join([*_numbers(), *TEXT])
    assert margins.page_text(raw) == WANTED
    assert margins.footer(raw) == ""


def test_a_number_with_words_after_one_space_is_text_not_a_margin() -> None:
    raw = "\n".join(["3 days after service, answer.", FOOTER])
    assert margins.page_text(raw) == "3 days after service, answer."
