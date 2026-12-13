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
    assert (asked.word_sets, asked.form) == (sets, form)
    assert asked.named == bool(sets)
    # The form is a set of its own since 2026-12-13, made by code on the court's form.
    assert (p.FROGS in asked.sets) == form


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


def test_a_form_only_request_makes_no_word_set_and_form_with_other_sets_is_told_code_fills_it() -> None:
    said = p.told("Please send form rogs to the driver.", {})
    assert "make no document" in said and '"set_unclear"' not in said
    said = p.told("Form/Special Interrogatories, RFAs, RFPDs", {})
    assert "code fills them on the court's form" in said
    assert "special interrogatories; requests for admission; requests for production" in said


def test_the_sets_are_read_from_the_new_words_and_the_firms_answer() -> None:
    ask = "Form rogs to the driver please.\n\nOn Mon, Jan 5, 2026, Jane Example wrote:\n> RFAs to the owner"
    assert p.read(p.words(ask, {})).sets == (p.FROGS,)  # the quoted history's set is not this request's
    assert p.read(p.words(ask, {"set_unclear": "special interrogatories"})).sets == (S, p.FROGS)
    # The firm's answer to which sets to prepare is the sets (a version 4 answer that left the form out).
    assert p.answered(ask, "special interrogatories").sets == (S,)
    assert p.answered(ask, "special_interrogatories, requests_for_admission").sets == (S, A)
    assert p.answered(ask, "yes please").sets == (p.FROGS,)  # an answer naming no set leaves the request's


@pytest.mark.parametrize(
    ("words", "sets"),
    [
        # The four phrasings of the bug review (2026-12-13): each says the form is not wanted.
        ("SROGs and RFAs, but not form rogs.", (S, A)),
        ("We already did FROGs; please send RFAs to the owner.", (A,)),
        ("No form interrogatories needed, just RFPs.", (R,)),
        ("The form rogs were already served. Send the special interrogatories.", (S,)),
        # Variations the rule was not built from.
        ("Please prepare RFAs without the FROGs.", (A,)),
        ("Form interrogatories are not needed; RFPs to the driver.", (R,)),
    ],
)
def test_words_that_say_the_form_is_not_wanted_mean_no_form(words: str, sets: tuple[str, ...]) -> None:
    asked = p.read(words)
    assert not asked.form and asked.sets == sets


def test_a_wanted_form_beside_a_denied_word_elsewhere_is_still_the_form() -> None:
    assert p.read("No rush. Form rogs and RFAs to the driver.").form  # "No" is in another sentence
    assert p.read("Form rogs to the driver, not the owner.").form  # the "not" follows, about the party


def test_a_count_beside_the_form_never_crashes_and_stays_with_its_own_set() -> None:
    """The form has no word of its own in the Word sets' table: a count beside it is read, never a crash."""
    asked = p.read("40 form interrogatories and 20 RFAs, no more than 10 RFPs")
    assert asked.sets == (A, R, p.FROGS) and asked.word_sets == (A, R)
    assert asked.counts[A].low == 20 and asked.counts[R].high == 10 and p.FROGS not in asked.counts


def test_a_request_naming_no_set_means_the_form_too_only_when_the_library_is_ready() -> None:
    ready, not_ready = p.read("Propound discovery to the owner.", True), p.read("Propound discovery to the owner.")
    assert ready.sets == (S, A, R, p.FROGS) and not ready.form_skipped
    assert not_ready.sets == (S, A, R) and not_ready.form_skipped
    assert not p.read("RFAs to the owner.").form_skipped  # a named set never means the form was skipped
