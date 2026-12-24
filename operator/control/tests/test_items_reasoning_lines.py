"""Each served profile line answered for."""

from __future__ import annotations

from control import checklist_run as cr
from control import profile_lines as pl
from control.corrections import Line
from control.tests.test_items_reasoning_inputs import Desk, desk, texts, word

__all__ = ["desk"]
LINES = "lines"


def test_every_served_line_is_one_item_named_by_its_entry(desk: Desk) -> None:
    desk.draft("a.docx", word("One."))
    desk.lines(*(f"Rule {n} on the harbor." for n in range(30)))
    asks = desk.asks(LINES)
    named = [i.item for a in asks for i in a.items]
    assert named == [f"{n:020x}" for n in range(1, 31)]
    assert all(texts(a)[pl.LINES].count("\n") == 29 for a in asks)  # each call sees all the lines


def test_a_line_gets_the_paragraphs_it_is_about_and_never_the_whole_file(desk: Desk) -> None:
    paras = [f"Paragraph {n} says that the tide was noted, as it was on each day before that one." for n in range(400)]
    paras[222] = "The orchard was surveyed by the two sisters, who walked every row of it before noon that day."
    desk.draft("a.docx", word(*paras))
    desk.lines("Write orchard with a capital O.")
    (ask,) = desk.asks(LINES)
    assert "a.docx | P223" in texts(ask)
    assert len(texts(ask)) < 60


def test_a_line_about_the_writing_at_large_gets_some_of_all_of_it(desk: Desk) -> None:
    desk.draft(
        "a.docx", word(*(f"Paragraph {n} says that the tide was noted, as on each day before it." for n in range(400)))
    )
    desk.lines("Avoid semicolons.")
    (ask,) = desk.asks(LINES)
    places = [int(at.rpartition("P")[2]) for at in texts(ask) if at.startswith("a.docx")]
    assert any(100 < p < 200 for p in places) and any(200 < p < 300 for p in places)


def test_an_answer_with_no_file_is_held_to_the_lines_too(desk: Desk) -> None:
    desk.lines("Be brief.")
    assert "the reply" in texts(desk.asks(LINES)[0])


def test_no_lines_served_is_met_and_nothing_to_read_is_not(desk: Desk) -> None:
    desk.lines()
    assert [f.status for f in desk.says(LINES) if isinstance(f, cr.Found)] == ["met"]
    desk.lines("Be brief.")
    desk.result["message"] = ""
    got = [f for f in desk.says(LINES) if isinstance(f, cr.Found)]
    assert [(f.status, f.item) for f in got] == [("not_verified", f"{1:020x}")]


def _said(item: str, why: str, answer: str = "does_not_apply") -> dict[str, str]:
    return {"item": item, "answer": answer, "why": why}


def test_two_lines_that_cannot_both_be_met_are_one_pair() -> None:
    served = [Line(n, f"entry-{n}", "x", None, "2031-02-03") for n in (1, 2, 3)]
    clash = pl.CLASH
    answers = [_said("entry-2", f"{clash} 1: one wants it long."), _said("entry-1", f"{clash.capitalize()} 2.")]
    assert pl.unable_both(answers, served) == (("entry-1", "entry-2"),)
    others = [
        _said("entry-1", f"{clash} 9"),  # no such line
        _said("entry-1", f"{clash} 1"),  # itself
        _said("entry-x", f"{clash} 1"),  # not served
        _said("entry-1", f"{clash} 2", "met"),
        _said("entry-3", "It has no table."),
    ]
    assert pl.unable_both(others, served) == ()
