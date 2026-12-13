"""The one grammar for set names (records_contract.set_names): every spelling a firm uses reads as its set.

A grammar of the legal vocabulary, never a list of client values: the variant table below is the legal
shorthand for each set, and the must-not-read list holds the words that look like a set and are not one.
Party names come from the order (``skip``). Invented names throughout.

The readers that use this grammar (the order's mention reader, a revision's stop, the broker's revision and
new-ask readers) each run this same table through themselves in their own tests.
"""

from __future__ import annotations

import pytest

from records_contract import set_names as S
from records_contract.set_names import FROGS, RFAS, RFPS, SROGS

#: Every spelling, and the set types it names.
VARIANTS: list[tuple[str, tuple[str, ...]]] = [
    *[(w, (FROGS,)) for w in ("form interrogatories", "Form Interrogatories", "form rogs", "form interrogs",
                              "form int's", "FROGs", "FROG's", "F-ROGS", "f. rogs", "frogs", "FI", "FIs",
                              "DISC-001", "disc 001", "Judicial Council interrogatories", "form interrogatory")],
    *[(w, (SROGS, FROGS)) for w in ("Form/Special", "Form/Special Interrogatories", "form and special interrogatories",
                                    "special & form rogs", "special or form interrogatories")],
    *[(w, (SROGS,)) for w in ("special interrogatories", "specially prepared interrogatories",
                              "specially-prepared interrogatories", "special rogs", "SROGs", "SROG's", "S-ROGS",
                              "s. rogs", "SI", "SIs", "rogs", "interrogatories", "interrogs", "Rogs",
                              "the plaintiff's rogs")],
    *[(w, (RFAS,)) for w in ("RFA", "RFAs", "RFA's", "requests for admission", "request for admissions",
                             "requests to admit", "requests for admit", "admissions", "Requests For Admission")],
    *[(w, (RFPS,)) for w in ("RFP", "RFPs", "RFP's", "RPDs", "RFPD", "RFPOD", "RFPODs", "document requests",
                             "requests for documents", "requests for production", "requests for production of "
                             "documents", "demands for inspection or production", "demand for inspection",
                             "inspection demands")],
]  # fmt: skip
#: Words that look like a set and are not one: never read. ``RESIDUE`` names those the wide net raises.
NOT_A_SET = ["P-ROGs", "Rogers", "progress", "admissible", "specials", "fi", "si", "special damages",
             "the form we used last time", "admit it", "interrogation"]  # fmt: skip
RESIDUE = {"P-ROGs": ["P-ROGs"], "Rogers": ["Rogers"], "interrogation": ["interrogation"]}


@pytest.mark.parametrize(("words", "want"), VARIANTS)
def test_every_spelling_reads_as_its_set(words: str, want: tuple[str, ...]) -> None:
    """FALSIFIER: drop a variant from the grammar and its row reads as nothing (or as the wrong set)."""
    assert S.types(words) == want, words
    assert S.types(f"Please send {words} to the driver.") == want, words
    assert S.residue(f"Please send {words} to the driver.") == [], words


@pytest.mark.parametrize("words", NOT_A_SET)
def test_a_word_that_only_looks_like_a_set_is_never_read(words: str) -> None:
    assert S.types(f"Send {words} to the owner.") == (), words
    assert S.residue(words) == RESIDUE.get(words, []), words


def test_the_bare_noun_inside_an_unknown_compound_asks_and_never_reads_as_special() -> None:
    """Risk 3: "Send the P-ROGs to Doe." asks; a variation not built from: "X.rogs" and "PRO-rogs"."""
    for words in ("Send the P-ROGs to Doe.", "Send the X.rogs to Doe.", "Send the pro-rogs to Doe."):
        assert S.types(words) == () and S.residue(words), words


@pytest.mark.parametrize(
    ("words", "skip", "want"),
    [
        ("Send SI, RFA, RFP, FI to Smith", ["JOHN SMITH"], (SROGS, RFAS, RFPS, FROGS)),
        ("SIs to Smith.", ["JOHN SMITH"], (SROGS,)),
        ("SI's to Smith.", ["JOHN SMITH", "SMITH TRUCKING, INC."], (SROGS,)),
        ("FI to the driver.", ["DOE, JANE"], (FROGS,)),
        ("FIs and SIs to both.", ["DOE, JANE", "ACME FREIGHT, LLC"], (SROGS, FROGS)),
        ("RFAs to SI.", ["SI"], (RFAS,)),  # a one-word name that is the letters themselves
    ],
)
def test_the_capital_abbreviations_read_with_any_skip_list(words: str, skip: list[str], want: tuple[str, ...]) -> None:
    """FALSIFIER (Builder B, 4c28792e1): SI with a non-empty skip list read the FI group, None, and crashed."""
    assert S.types(words, skip) == want, words
    assert S.residue(words, skip) == [], words


def test_party_names_are_skipped_for_the_grammar_and_the_wide_net() -> None:
    """Risks 8 and 9: no set read inside a party's printed name, no question on a word of one."""
    assert S.types("Send RFAs to SI Trucking.", ["SI TRUCKING, INC."]) == (RFAS,)
    assert S.types("Send RFAs to SI Trucking.") == (SROGS, RFAS)  # without the order, SI is special
    assert S.types("Send FROGs to FI Logistics and RFPs to Doe.", ["FI LOGISTICS LLC", "DOE, JANE"]) == (RFPS, FROGS)
    assert S.residue("Send discovery to Rogers.", ["ROGERS, ALAN"]) == []
    assert S.residue("Send discovery to Rogers.") == ["Rogers"]
    # A name that is itself set words: "Admissions Group" as printed is the party, not a set.
    assert S.types("RFPs to Admissions Group LLC.", ["ADMISSIONS GROUP LLC"]) == (RFPS,)


def test_mentions_give_each_set_its_span_in_the_words_as_given() -> None:
    words = "FROG\u2019s to John Smith,\u00a0RFAs to both."
    got = [(m.set_type, m.text, words[m.start : m.end]) for m in S.mentions(words)]
    assert got == [(FROGS, "FROG\u2019s", "FROG\u2019s"), (RFAS, "RFAs", "RFAs")]
    pair = S.mentions("form and special interrogatories")
    assert {m.set_type for m in pair} == {SROGS, FROGS} and len({(m.start, m.end) for m in pair}) == 1


def test_filed_reads_a_bare_interrogatories_noun_as_either_set() -> None:
    """A revision names a paper already filed: "interrogatory 2.1" may be the form's or special's."""
    assert S.filed("Please fix the answer to interrogatory 2.1.") == (SROGS, FROGS)
    assert S.filed("Fix RFA 5 and rog 4.") == (SROGS, RFAS, FROGS)
    assert S.filed("Fix special interrogatory 3 and interrogatory 4.") == (SROGS,)
    assert S.filed("Fix form interrogatory 2.1.") == (FROGS,)
    assert S.types("Please fix the answer to interrogatory 2.1.") == (SROGS,)


def test_norm_compares_quotes_whatever_their_spacing_quotes_dashes_and_case() -> None:
    assert S.norm("Send FROG\u2019s\nto  BOTH\u00a0defendants \u2014 now") == "send frog's to both defendants - now"
    assert S.norm("\uff26\uff32\uff2f\uff27s") == "frogs"  # full-width letters, NFKC
    assert S.norm(None) == ""  # type: ignore[arg-type]


def test_names_hold_each_set_types_plain_words() -> None:
    assert set(S.NAMES) == set(S.SETS) == {SROGS, RFAS, RFPS, FROGS}
    assert S.NAMES[FROGS] == "form interrogatories"
