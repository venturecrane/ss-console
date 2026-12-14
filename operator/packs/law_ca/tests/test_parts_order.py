"""A set's parts in the order of the firm's example (packs/law_ca/documents/parts_order.py). Invented text."""

from __future__ import annotations

from packs.law_ca.documents import parts_order

EXAMPLE = (
    "SPECIAL INTERROGATORIES, SET ONE\n1. State your name.\n"
    "DECLARATION FOR ADDITIONAL DISCOVERY\nI, Kit Vale, declare: the matter's complexity warrants more.\n"
    "PROOF OF SERVICE\nI served the foregoing by email, which proof of service is attached."
)


def test_the_declaration_comes_before_the_proof_of_service_as_the_example_has_it() -> None:
    swapped = (
        "SPECIAL INTERROGATORIES, SET ONE\n1. State your name.\nPROOF OF SERVICE\nI served it.\n"
        "Declaration of Kit Vale for Additional Discovery\nI declare."
    )
    assert parts_order.order_of(EXAMPLE) == ["declaration", "proof_of_service"]
    assert parts_order.check(swapped, EXAMPLE) == parts_order.PARTS_OUT_OF_ORDER
    assert parts_order.check(EXAMPLE.replace("Kit Vale", "Ola Marsh"), EXAMPLE) is None


def test_a_part_one_side_lacks_is_not_judged_and_body_words_are_not_headings() -> None:
    no_decl = (
        "REQUESTS FOR ADMISSION\nAdmit you drove. See the proof of service below for the date.\nPROOF OF SERVICE\n"
    )
    assert parts_order.check(no_decl, EXAMPLE) is None
    assert parts_order.order_of("Body text mentioning a declaration for additional discovery and more words.") == []
    assert parts_order.check("anything", "") is None
