"""The firm-rules stage's parts (``drafting/rulebook``): the book, the sentence
reader, the rule read, the grid and the makers. Every
value here is invented; every refusal path has a test.
"""

from __future__ import annotations

import json

from tasks.drafting.rulebook import book as book_mod

BOOK_ROWS = [
    {"key": "overbroad", "kind": "objection", "names": ["overbroad"], "sets": [], "source": "invented",
     "text": "Responding Party objects to this {item} on the ground that it is overbroad."},
    {"key": "privacy", "kind": "objection", "names": ["privacy"], "sets": [], "source": "invented",
     "text": "Responding Party objects to this {item} on the ground that it invades the privacy of Responding Party."},
    {"key": "trans", "kind": "transition", "names": [], "sets": [], "source": "invented",
     "text": "Without waiving said objections, Responding Party responds as follows:"},
    {"key": "prod", "kind": "disposition", "names": ["produce"], "sets": [], "source": "invented",
     "text": "Responding Party will produce all documents, which can be found at Exhibit {exhibit}."},
    {"key": "nodocs", "kind": "disposition", "names": ["no documents"], "sets": [], "source": "invented",
     "text": "Responding Party has no documents responsive to this Request."},
]  # fmt: skip
BOOK = book_mod.parse(json.dumps(BOOK_ROWS))

MD = """PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION

REQUEST FOR PRODUCTION NO. 1:

All photographs of the scene.

RESPONSE TO REQUEST FOR PRODUCTION NO. 1:

Responding Party objects to this Request on the ground that it is overbroad. Without waiving said objections, \
Responding Party responds as follows: Responding Party will produce all documents, which can be found at Exhibit A.

REQUEST FOR PRODUCTION NO. 2:

All bills from Invented Clinic.

RESPONSE TO REQUEST FOR PRODUCTION NO. 2:

Responding Party will produce the bills he has.

INDEX OF EXHIBITS

EXHIBIT A: PHOTOGRAPHS

EXHIBIT B: MEDICAL BILLS
"""


# ---- book -------------------------------------------------------------------------------
def test_the_book_finds_a_sentence_with_its_slots_filled():
    assert BOOK.find("Responding Party objects to this Request on the ground that it is overbroad") == "overbroad"
    assert BOOK.find("responding party will produce all documents, which can be found at Exhibits A and B.") == "prod"
    assert BOOK.find("Responding Party will produce the bills he has.") is None


def test_the_objection_lead_is_what_every_objection_entry_starts_with():
    assert BOOK.objection_lead() == "Responding Party objects to this {item} on the ground that it"
    one = book_mod.Book({"overbroad": BOOK.entries["overbroad"]})
    assert one.objection_lead() == ""


def test_stated_words_keep_their_casing_with_a_capital_first_letter_and_a_full_stop():
    assert BOOK.cased("the responding party will not respond further") == (
        "The responding party will not respond further."
    )


def test_an_entry_already_in_the_book_keeps_its_words():
    other = book_mod.Entry("prod", "disposition", "Invented other words.")
    assert BOOK.with_entries([other]).entries["prod"].text == BOOK.entries["prod"].text
