"""The hand-over's two quote checks read typography the same way (packs/general/handover/plain.py).

A change's quote must be in the email (words.quote_in) and an answer's quote on its page (answer.findings).
Each kept its own copy of the comparison, and both left out the left single quote: an email that wrote a
heading in curly single quotes failed against the agent's straight-quoted quote of it, and the revision was
refused as not asked.
"""

from __future__ import annotations

import pytest

from packs.general.handover import answer, plain, words
from packs.general.handover.result import Sentence

#: The same words with each typographic character, against the plain quote an agent writes of them.
TYPOGRAPHIC = [
    ("Change the heading to ‘Example Responses’ please.", "the heading to 'Example Responses'"),
    ("Change the heading to “Example Responses” please.", 'the heading to "Example Responses"'),
    ("Use the client’s name in the caption.", "Use the client's name"),
    ("Strike ‘the second paragraph.", "Strike 'the second"),
    ("Set the date range 2026–2027 in the heading.", "2026-2027 in the heading"),
    ("Keep it short — one page.", "short - one page"),
]


@pytest.mark.parametrize(("email", "quote"), TYPOGRAPHIC)
def test_a_change_quoted_with_plain_characters_is_found_in_a_typographic_email(email: str, quote: str) -> None:
    assert words.quote_in(email, quote)


@pytest.mark.parametrize(("email", "quote"), TYPOGRAPHIC)
def test_an_answer_quoted_with_plain_characters_is_found_on_a_typographic_page(email: str, quote: str) -> None:
    said = Sentence(sentence="It is so.", quote=quote, file="a.pdf", page=1)
    assert "quote_not_on_page" not in answer.findings(said, "", lambda _f, _p: email)


def test_a_typographic_quote_is_found_in_a_plain_email() -> None:
    assert words.quote_in("Change the heading to 'Example Responses' please.", "to ‘Example Responses’")


def test_the_words_still_count() -> None:
    """Typography aside, nothing else is: another word, or another case, is not the email's."""
    assert not words.quote_in("Change the heading to ‘Example Responses’.", "to 'Example Replies'")
    assert not words.quote_in("Change the heading to ‘Example Responses’.", "to 'example responses'")
    assert not words.quote_in("anything", "")


def test_both_checks_read_through_the_one_normalizer() -> None:
    assert words._norm is plain.norm and answer._norm is plain.norm
