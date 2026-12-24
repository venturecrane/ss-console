"""What a paper says of its attachments, and its sections against the firm's own."""

from __future__ import annotations

import pytest

from control import checklist_run as cr
from control.items.reasoning_papers import FILED
from control.tests.test_items_reasoning_inputs import Desk, desk, texts, word

__all__ = ["desk"]
ATTACHED, SECTIONS = "attachment_statements", "sections"


def _asked(desk: Desk) -> set[str]:
    return {texts(a)[i.text.partition("\n")[0]] for a in desk.asks(ATTACHED) for i in a.items}


def test_a_statement_is_read_beside_the_attachment_it_names(desk: Desk) -> None:
    said = "Attached as Exhibit B is the certified weather log."
    desk.draft("a.docx", word("The gate is green.", said))
    desk.exhibit("one.pdf", b"%PDF one", mark="Exhibit A", pages=2)
    desk.exhibit("two.pdf", b"%PDF two", mark="Exhibit B", pages=9)
    (ask,) = desk.asks(ATTACHED)
    got = texts(ask)
    assert _asked(desk) == {said}
    assert {"two.pdf | page 1", "two.pdf | page 3", "two.pdf | page 9"} <= set(got)
    assert not any(at.startswith("one.pdf") for at in got)
    assert "9" in got["two.pdf | what it is"]


def test_a_paper_said_to_be_enclosed_with_no_attachment_filed_is_still_asked(desk: Desk) -> None:
    said = "We enclose a copy of the ledger."
    desk.draft("a.docx", word(said))
    (ask,) = desk.asks(ATTACHED)
    assert _asked(desk) == {said}
    assert texts(ask)[FILED] == "a.docx"


def test_the_forms_own_sentence_about_an_attachment_is_asked_too(desk: Desk) -> None:
    said = "A true copy is attached."
    desk.draft("a.docx", word(said), base=word(said))
    assert _asked(desk) == {said}


@pytest.mark.parametrize(
    ("said", "shown"),
    [
        ("Exhibit B is the log.", {"B"}),
        ("See Exhibits A and C.", {"A", "C"}),
        ("A copy is attached.", {"A", "B", "C"}),  # an article is no mark
        ("Exhibits A through C are attached.", {"A", "B", "C"}),
    ],
)
def test_a_mark_recorded_bare_is_found_only_where_it_is_one(desk: Desk, said: str, shown: set[str]) -> None:
    desk.draft("a.docx", word(said))
    for mark in ("A", "B", "C"):
        desk.exhibit(f"{mark}.pdf", mark.encode(), mark=mark)
    got = {at[0] for a in desk.asks(ATTACHED) for at in texts(a) if at.partition(" | ")[0].endswith(".pdf")}
    assert got == shown


def test_words_with_no_mark_are_read_beside_every_attachment(desk: Desk) -> None:
    desk.draft("a.docx", word("The attached photographs show the gate."))
    for n in range(5):
        desk.exhibit(f"{n}.jpg", b"jpeg %d" % n, mark=f"Tab {n}")
    shown = {at.partition(" | ")[0] for a in desk.asks(ATTACHED) for at in texts(a)}
    assert {f"{n}.jpg" for n in range(5)} <= shown


def test_a_paper_that_speaks_of_none_is_met(desk: Desk) -> None:
    desk.draft("a.docx", word("The gate is green."))
    assert [f.status for f in desk.says(ATTACHED) if isinstance(f, cr.Found)] == ["met"]


def _paper(*headings: str) -> bytes:
    return word(*(x for h in headings for x in (h, "Some words.")), headings=headings)


def test_a_paper_is_outlined_beside_each_of_the_firms(desk: Desk) -> None:
    firm = [_paper("Background", "Losses", "Terms"), _paper("Background", "Losses", "Terms")]
    desk.draft("0.docx", _paper("Background", "Terms"), examples=firm)
    (ask,) = desk.asks(SECTIONS)
    outlines = {at: t for at, t in texts(ask).items() if at.endswith("outline")}
    assert len(outlines) == 3  # one bears an example's own name
    assert "Losses" not in outlines["0.docx | outline"]
    assert sum("Losses" in t for t in outlines.values()) == 2
    assert len(ask.items) == 4


def test_a_table_the_firm_has_is_in_the_outline(desk: Desk) -> None:
    table = [["Day", "Sum"], ["Monday", "$4.00"]]
    desk.draft("a.docx", word("Terms"), examples=[word("Terms", table=table)])
    (ask,) = desk.asks(SECTIONS)
    assert any("table 1" in t for at, t in texts(ask).items() if at.startswith("the firm's"))


def test_no_example_of_the_firm_is_not_verified_and_one_unreadable_is_a_fault(desk: Desk) -> None:
    desk.draft("a.docx", _paper("Terms"))
    (found,) = desk.says(SECTIONS)
    assert isinstance(found, cr.Found) and found.status == "not_verified"
    desk.draft("a.docx", _paper("Terms"), examples=[b"torn"])
    with pytest.raises(cr.Fault):
        desk.says(SECTIONS)
