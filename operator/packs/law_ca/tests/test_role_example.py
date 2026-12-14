"""A set made from the firm's example for a party in its role (packs/law_ca/documents/role_example.py). Invented."""

from __future__ import annotations

from packs.law_ca.documents import role_example

OWNER_EXAMPLE = "SPECIAL INTERROGATORIES\n1. State each date on which YOU owned the vehicle involved in the INCIDENT."
GENERAL = "SPECIAL INTERROGATORIES\n1. State YOUR full name."


def test_the_brief_names_every_verified_role() -> None:
    assert (
        role_example.brief_name("ROE HAULING, INC.", ["owner", "employer"])
        == "ROE HAULING, INC. (the owner and employer)"
    )
    assert role_example.brief_name("DANA ROE", []) == "DANA ROE"
    assert role_example.brief_name("DANA ROE", ["entity"]) == "DANA ROE"


def test_a_role_example_is_confirmed_only_from_its_own_text_and_role_word() -> None:
    quote = "on which YOU owned the vehicle"
    assert role_example.confirmed(OWNER_EXAMPLE, quote, ["owner"])
    assert not role_example.confirmed(OWNER_EXAMPLE, quote, ["driver"])  # no word of driving
    assert not role_example.confirmed(GENERAL, quote, ["owner"])  # not in that example
    assert not role_example.confirmed(None, quote, ["owner"])


def test_an_unconfirmed_role_example_is_a_note_never_a_hold() -> None:
    examples = {"owner set.docx": OWNER_EXAMPLE, "general.docx": GENERAL}
    made = [
        {"party": "ROE HAULING, INC.", "set_type": "special_interrogatories", "example": "owner set.docx",
         "example_role_quote": "YOU owned the vehicle"},
        {"party": "LEE PARK", "set_type": "special_interrogatories", "example": "general.docx",
         "example_role_quote": "YOU owned the vehicle"},
        {"party": "DANA ROE", "set_type": "requests_for_admission", "example": "general.docx"},
    ]  # fmt: skip
    roles = {"ROE HAULING, INC.": ["owner"], "LEE PARK": ["driver"], "DANA ROE": []}
    notes = role_example.check(made, examples, roles)
    assert [n["party"] for n in notes] == ["LEE PARK"]
    assert notes[0]["code"] == role_example.ROLE_EXAMPLE_UNCONFIRMED
    assert notes[0]["line"].startswith("The special interrogatories for LEE PARK were made from the firm's general")
