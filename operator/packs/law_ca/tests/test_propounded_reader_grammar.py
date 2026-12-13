"""How code reads which sets of discovery a request asks for (packs/law_ca/documents/propounded.py ``read``).

Interrogatories are read as a word grammar (2026-12-13): "form" governs the noun "interrogatories"/"rogs"
whenever it is attached to it, alone or coordinated with "special" so the two share one noun. Before, only
the fixed phrases "form interrogatories" and "frogs" were the form, so "form rogs" read as special
interrogatories (the Operator would have drafted a set nobody asked for) and "Form/Special Interrogatories,
RFAs, RFPDs" lost both the form and the requests for production. Every phrasing here is invented.
"""

from __future__ import annotations

import pytest

from packs.law_ca.documents import propounded as p

S, A, R = p.SROGS, p.RFAS, p.RFPS


@pytest.mark.parametrize(
    ("words", "sets", "form"),
    [
        # The three phrasings measured on 2026-12-13.
        ("Please send form rogs to the driver.", (), True),
        ("Form/Special Interrogatories, RFAs, RFPDs", (S, A, R), True),
        ("form and special interrogatories", (S,), True),
        # Variations the grammar was not built from.
        ("Frogs, Srogs and RPDs to the owner", (S, R), True),
        ("special and form interrogatories to Beta Example LLC", (S,), True),
        ("form & special rogs for the employer", (S,), True),
        ("Form Interrogatories - General (DISC-001) and RFAs", (A,), True),
        ("F. rogs only, please", (), True),
        ("Form, Special Interrogatories and Requests for Production of Documents", (S, R), True),
        ("form interrogatories and specially prepared interrogatories", (S,), True),
        ("requests for production of documents to the owner", (R,), False),
        ("RFPODs and RFAs", (A, R), False),
    ],
)
def test_form_interrogatories_are_read_wherever_form_governs_the_noun(
    words: str, sets: tuple[str, ...], form: bool
) -> None:
    asked = p.read(words)
    assert (asked.sets, asked.form) == (sets, form)
    assert asked.named == bool(sets)


@pytest.mark.parametrize(
    ("words", "sets"),
    [
        ("Please prepare interrogatories to the driver.", (S,)),
        ("rogs and RFAs", (S, A)),
        ("SROGs, RFAs and RFPs", (S, A, R)),
        ("special interrogatories", (S,)),
        ("Send roggs to Gamma Example Inc.", (S,)),
        # "form" not governing the noun is not the form: the noun stands alone, special.
        ("Use the form and interrogatories from the last matter.", (S,)),
        ("Propound discovery to the owner.", (S, A, R)),
    ],
)
def test_what_works_today_still_works(words: str, sets: tuple[str, ...]) -> None:
    asked = p.read(words)
    assert asked.sets == sets and not asked.form


def test_a_count_still_belongs_to_its_set() -> None:
    asked = p.read("40 specially prepared interrogatories and 125 to 150 RFAs")
    assert (asked.counts[S].low, asked.counts[S].high) == (40, 40)
    assert (asked.counts[A].low, asked.counts[A].high) == (125, 150)


def test_a_form_only_request_is_told_to_ask_and_form_with_other_sets_is_noted() -> None:
    assert '"set_unclear"' in p.told("Please send form rogs to the driver.", {})
    said = p.told("Form/Special Interrogatories, RFAs, RFPDs", {})
    assert "form interrogatories, which this job does not make" in said
    assert "special interrogatories; requests for admission; requests for production" in said


def test_the_sets_are_read_from_the_new_words_and_the_firms_answer() -> None:
    ask = "Form rogs to the driver please.\n\nOn Mon, Jan 5, 2026, Jane Example wrote:\n> RFAs to the owner"
    assert p.read(p.words(ask, {})).sets == ()  # the quoted history's set is not this request's
    assert p.read(p.words(ask, {"set_unclear": "special interrogatories"})).sets == (S,)
