"""Review 1, finding 6 (2026-12-07): a revision's new exhibit after a first draft's lettered A and B came out as
"Exhibit 1 - 12345 Scene photos.pdf" with an index line in another format. The labels, the name and the index
line are now discovery/exhibits.py's for both; the revise flow (builder RB) calls these.
"""

from __future__ import annotations

import pytest

from packs.law_ca.discovery import exhibits


@pytest.mark.parametrize(
    ("delivered", "expected"),
    [
        (["Exhibit A - MEDICAL RECORDS.pdf", "Exhibit B - MEDICAL BILLS.pdf", "Responses RFP 1.docx"], "C"),
        (["Exhibit B - MEDICAL BILLS (part 2 of 2).pdf", "Exhibit A - MEDICAL RECORDS.pdf"], "C"),
        (["Exhibit Z - LIENS.pdf"], "AA"),
        (["Exhibit 3 - Scene.pdf", "Exhibit 12.pdf"], "13"),  # a firm that numbers its exhibits
        (["Responses RFP 1.docx"], "A"),
        ([], "A"),
    ],
)
def test_the_next_label_follows_the_delivered_scheme(delivered: list[str], expected: str) -> None:
    assert exhibits.next_label(delivered) == expected


def test_a_revisions_exhibit_is_named_and_indexed_as_a_first_drafts() -> None:
    name = exhibits.exhibit_name("C", "SCENE PHOTOS")
    assert name == "Exhibit C - SCENE PHOTOS.pdf"
    assert exhibits.exhibit_name("C", "", part=1, parts=2) == "Exhibit C (part 1 of 2).pdf"
    lines = exhibits.exhibit_lines("C", "SCENE PHOTOS", ["6"], [("12345 Scene photos.pdf", [1, 2])])
    assert lines == ["EXHIBIT C: SCENE PHOTOS", "1. Scene photos.pdf (2 pages; Request No. 6)"]  # no seat id


def test_a_title_falls_back_to_the_source_file_shown_without_the_seat_id() -> None:
    assert exhibits.shown("12345 Scene photos.pdf") == "Scene photos.pdf"
    assert exhibits.title_of("12345 Scene photos.pdf") == "Scene photos"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Responsive documents are produced as Exhibit C.", ["C"]),
        ("See Exhibits A and C, and EXHIBIT 4.", ["A", "C", "4"]),
        ("Produced as Exhibits A through C.", ["A", "B", "C"]),
        ("No exhibit is attached.", []),
    ],
)
def test_the_exhibits_a_text_names_are_read(text: str, expected: list[str]) -> None:
    assert exhibits.referenced([text]) == expected


def test_a_changed_text_naming_an_exhibit_code_did_not_make_is_found() -> None:
    texts = ["Responsive documents are produced as Exhibits B and D."]
    assert exhibits.unmade(texts, ["A", "B", "C"]) == ["D"]
    assert exhibits.unmade(["Produced as Exhibit C."], ["A", "B", "C"]) == []


@pytest.mark.parametrize(
    "named",
    ["B", "Exhibit B", "Exhibit B - MEDICAL BILLS", "Exhibit B - MEDICAL BILLS.pdf", "exhibit b (part 1 of 2).pdf"],
)
def test_every_form_a_document_names_a_made_exhibit_by_is_that_exhibit(named: str) -> None:
    # Review 2 (2026-12-07): the file name code gives the exhibit, and the name the check brief tells the
    # checker to expect, read as exhibits never made, and a correct draft was held after its redraft.
    assert exhibits.label(named) == "B"
    assert exhibits.missing({"exhibits": [{"exhibit": "B"}]}, [named]) == []


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("Exhibit to Motion.pdf", None),  # review 1, second read: once read as a label "TO", next "TP"
        ("Exhibit A - X.pdf", "A"),
        ("Exhibit AA - X (part 1 of 2).pdf", "AA"),
        ("Exhibit B.pdf", "B"),
        ("exhibit b.pdf", "B"),  # a firm's own hand-named file: one lower-case letter, alone, is a label
        ("Exhibit 3 (part 2 of 2).pdf", "3"),
        ("Exhibits.pdf", None),
        ("Exhibit ab - X.pdf", None),  # two lower-case letters are a word, never a label
    ],
)
def test_a_delivered_files_label_is_read_only_where_it_stands_alone(name: str, label: str | None) -> None:
    after = exhibits.next_label([name])
    if label is None:
        assert after == "A"
    else:
        assert after == exhibits.next_label([exhibits.exhibit_name(label, "X")])


def test_a_delivered_file_that_is_not_an_exhibit_label_never_moves_the_next_label() -> None:
    assert exhibits.next_label(["Exhibit A - X.pdf", "Exhibit B - Y.pdf", "Exhibit to Motion.pdf"]) == "C"


def test_two_new_exhibits_take_the_next_labels_in_order() -> None:
    delivered = ["Exhibit A - X.pdf", "Exhibit B - Y.pdf"]
    assert exhibits.next_labels(delivered, 2) == ["C", "D"]
    assert exhibits.next_labels(["Exhibit Y.pdf"], 3) == ["Z", "AA", "AB"]
    assert exhibits.next_labels(["Exhibit 4.pdf"], 2) == ["5", "6"]
    assert exhibits.next_labels([], 0) == []


def test_a_changed_text_must_name_the_label_of_its_own_exhibit() -> None:
    assert exhibits.names("Will produce 3. See Exhibit C.", "C")
    assert not exhibits.names("Will produce 5. See Exhibit C.", "D")  # both texts naming C: one is wrong
    assert exhibits.names("See Exhibits C and D.", "D")


def test_an_exhibit_named_and_never_made_is_still_missing() -> None:
    drafted = {"exhibits": [{"exhibit": "B"}]}
    assert exhibits.missing(drafted, ["Exhibit C - LIENS.pdf", "Exhibit B"]) == ["Exhibit C - LIENS.pdf"]
