"""The one grammar for set names (records_contract.set_names): every spelling a firm uses reads as its set.

A grammar of the legal vocabulary, never a list of client values: the variant table below is the legal
shorthand for each set, and the must-not-read list holds the words that look like a set and are not one.
Party names come from the order (``skip``). Invented names throughout.

The readers that use this grammar (the order's mention reader, a revision's stop, the broker's revision and
new-ask readers) each run this same table through themselves in their own tests.
"""

from __future__ import annotations


from records_contract import set_names as S
from records_contract.set_names import FROGS, RFAS, SROGS


def test_mentions_give_each_set_its_span_in_the_words_as_given() -> None:
    words = "FROG\u2019s to John Smith,\u00a0RFAs to both."
    got = [(m.set_type, m.text, words[m.start : m.end]) for m in S.mentions(words)]
    assert got == [(FROGS, "FROG\u2019s", "FROG\u2019s"), (RFAS, "RFAs", "RFAs")]
    pair = S.mentions("form and special interrogatories")
    assert {m.set_type for m in pair} == {SROGS, FROGS} and len({(m.start, m.end) for m in pair}) == 1


def test_norm_compares_quotes_whatever_their_spacing_quotes_dashes_and_case() -> None:
    assert S.norm("Send FROG\u2019s\nto  BOTH\u00a0defendants \u2014 now") == "send frog's to both defendants - now"
    assert S.norm("\uff26\uff32\uff2f\uff27s") == "frogs"  # full-width letters, NFKC
    assert S.norm(None) == ""  # type: ignore[arg-type]
