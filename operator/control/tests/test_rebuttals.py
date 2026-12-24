"""A finding answered with words code can find, and one answered with anything else."""

from __future__ import annotations

from typing import Any

import pytest

from control import checklist as cl
from control import checklist_run as cr
from control import rebuttals
from control.ports import Ask
from control.tests.parts import prop
from control.tests.test_items_reasoning_inputs import Desk, desk, row, texts, word
from control.tests.test_plants_gate import facts

__all__ = ["desk"]
SCAN = "The gate was painted again on May 9, 2031."


@pytest.fixture
def work(desk: Desk) -> Desk:
    desk.matter(log=["The gate was painted on May 2, 2031.", SCAN])
    desk.draft(
        "a.docx", word("The gate was painted on May 9, 2031.", "Yours."), examples=[word("Hoist the blue flag.")]
    )
    desk.lines("Say when the gate was painted.")
    return desk


def _found(ctx: cr.Ctx) -> cr.Found:
    return cr.Found("broken", "a.docx#1", "", "a.docx", "P1", "May 9, 2031", "The log gives May 2, 2031.")


def _tie(work: Desk, because: Any, listed: cl.Property | None = None) -> Ask | None:
    ctx = work.ctx()
    return rebuttals.tie_break(ctx, listed or row("facts"), _found(ctx), {"because": because})


@pytest.mark.parametrize(
    "because",
    [
        {"file": "log", "place": "page 2", "quote": SCAN},
        {"file": "id-1", "quote": "painted  again\non May 9"},  # by its id, no place, spaced otherwise
        {"file": "0.docx", "place": "P1", "quote": "Hoist the blue flag"},
        {"file": "a.docx", "place": "P2", "quote": "Yours."},
        {"file": "request.txt", "quote": "Please draft the letter"},
        {"file": "the request", "place": "request.txt", "quote": "Please draft the letter"},
        {"file": "the profile", "place": "line 1", "quote": "when the gate was painted"},
    ],
)
def test_words_found_where_they_are_said_to_be_get_one_more_read(work: Desk, because: dict[str, str]) -> None:
    ask = _tie(work, because)
    assert ask is not None
    (item,) = ask.items
    assert (item.property, item.item) == (row("facts").id, "a.docx#1")
    got = texts(ask)
    assert got["a.docx | P1"] == "The gate was painted on May 9, 2031."
    assert any(" ".join(because["quote"].split()) in t for at, t in got.items() if at != "a.docx | P1")


@pytest.mark.parametrize(
    "because",
    [
        None,
        "it is right",
        {},
        {"file": "log", "place": "page 1", "quote": SCAN},  # on another page
        {"file": "log", "quote": "The gate was painted once more."},  # nowhere
        {"file": "log", "quote": "."},
        {"file": "", "quote": SCAN},
        {"file": "log", "place": 2, "quote": SCAN},
        {"file": "../../secret", "quote": "x y z"},
    ],
)
def test_any_other_answer_gets_none(work: Desk, because: Any) -> None:
    assert _tie(work, because) is None


def test_a_walled_page_cannot_be_quoted(work: Desk) -> None:
    index = work.home / "prepared/index.json"
    index.write_text(index.read_text().replace('"pages": 2', '"pages": 2, "walled": true'), encoding="utf-8")
    assert _tie(work, {"file": "log", "quote": SCAN}) is None


def test_a_code_rows_finding_can_be_answered_and_a_line_is_read_by_its_own_words(work: Desk) -> None:
    because = {"file": "log", "quote": SCAN}
    assert _tie(work, because, prop("grey", "grey_ink")) is not None
    ctx = work.ctx()
    found = cr.Found("broken", f"{1:020x}", "", "a.docx", "P1", "May 9, 2031")
    ask = rebuttals.tie_break(ctx, row("lines"), found, {"because": because})
    assert ask and "Say when the gate was painted" in texts(ask)[rebuttals.FINDING]


@pytest.mark.parametrize(("right", "ending"), [(True, ""), (False, cl.SEND_BACK)])
def test_the_one_more_read_settles_it(work: Desk, right: bool, ending: str) -> None:
    def judge(ask: Ask) -> dict[str, tuple[str, str]]:
        got = texts(ask)
        if rebuttals.FINDING in got:
            return {} if right else {i.item: ("a.docx | P1", "May 9, 2031") for i in ask.items}
        misread = {i.item: ("a.docx | P1", got["a.docx | P1"]) for i in ask.items if "P1" in i.text.split("\n")[0]}
        return {**misread, **facts(ask)}

    first, _ = work.run("facts", judge)
    assert first.ending == cl.SEND_BACK
    work.result["kept"] = [{"finding": first.findings[0]["id"], "because": {"file": "log", "quote": SCAN}}]
    again, _ = work.run("facts", judge)
    assert again.ending == ending
