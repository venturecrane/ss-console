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


#: The second review's phrasings (2026-12-13) and six more not from it: each MENTIONS the form, whatever it says
#: about it. Whether a mentioned form is wanted is the planner's quoted read, checked by code (planned.py
#: ``form_wanted``); the reader never reads "no" from verbs, and the defaults never add or remove it.
MENTIONS = [
    "Send discovery to Acme but no form rogs.",
    "Propound discovery to Acme - no FROGs.",
    "Please send all discovery except form rogs.",
    "Send everything except the form interrogatories.",
    "Please get FROGs out to Smith.",
    "Please get the form interrogatories out by Friday.",
    "Form rogs to Acme, they need to go out this week.",
    "We need form rogs done for Acme.",
    "Can you have form interrogatories sent to the driver?",
    "Discovery to Acme, but we already did FROGs.",
    "except for the form rogs, send everything",
    "not needed for Smith but please do them for Acme: form interrogatories",
    # Variations the redesign was not built from.
    "Skip the frogs this time; discovery to the owner.",
    "Hold off on form interrogatories until the answer is in.",
    "f rogs to the driver when you can",
    "Form Interrogatories - General (DISC-001) were served last month; send the rest.",
    "Can you knock out the FROGs for Beta Example LLC?",
    "Form rogs: yes for the driver, no for the owner.",
]


@pytest.mark.parametrize("words", MENTIONS)
@pytest.mark.parametrize("ready", [True, False])
def test_a_mentioned_form_is_mentioned_and_never_added_or_removed_by_defaults(words: str, ready: bool) -> None:
    asked = p.read(words, ready)
    assert asked.form and not asked.form_skipped
    assert p.FROGS in asked.sets and asked.sets == (*asked.word_sets, p.FROGS)  # the form decision is not code's
    assert asked.word_open == (not asked.word_sets)


def test_a_request_that_never_mentions_the_form_gets_the_default_rule() -> None:
    assert p.read("Send discovery to the driver.", True).sets == (S, A, R, p.FROGS)
    assert p.read("Send discovery to the driver.", False).form_skipped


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
