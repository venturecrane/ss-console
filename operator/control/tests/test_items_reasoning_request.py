"""What was asked, and what the reply says."""

from __future__ import annotations

from dataclasses import replace

from control import checklist_run as cr
from control.items import reasoning_request as rr
from control.items.reasoning_form import HOW
from control.tests.parts import prop
from control.tests.test_items_reasoning_inputs import Desk, desk, texts, word

__all__ = ["desk"]
DONE, ASKS, STATES = "request_done", "asks_nothing", "states_not_verified"


def test_the_request_is_read_with_all_that_was_made(desk: Desk) -> None:
    desk.put("inputs/request/thread.txt", "Earlier: and a list of keys, please.")
    desk.draft("a.docx", word("Dear caretaker."))
    desk.exhibit("b.pdf", b"%PDF", mark="Tab 1")
    desk.files[0] |= {"revises": "id-7", "folder": {"path": "Letters"}}
    desk.result["acts"] = [{"act": "rename", "target": "folder 4"}]
    (ask,) = desk.asks(DONE)
    got = texts(ask)
    assert "a list of keys" in got["the request | thread.txt"]
    assert "a.docx; drafted" in got[rr.MADE] and "b.pdf; an attachment" in got[rr.MADE]
    assert "a new version" in got[rr.MADE] and "Letters" in got[rr.MADE]
    assert "folder 4" in got[rr.ACTS]
    assert got["a.docx | P1"] == "Dear caretaker." and got["the reply"] == "The letter is filed."
    assert len(ask.items) == 2


def test_what_was_asked_after_the_work_began_is_part_of_what_was_asked(desk: Desk) -> None:
    desk.put("thread/after-claim.json", '{"messages": [{"text": "Make it two letters."}]}')
    (ask,) = desk.asks(DONE)
    assert "Make it two letters." in texts(ask)["the request | later message 1"]


def test_an_answer_with_no_files_is_asked_too(desk: Desk) -> None:
    (ask,) = desk.asks(DONE)
    assert texts(ask)[rr.MADE] == "(none)"


def test_of_a_long_document_the_part_the_request_names_is_shown(desk: Desk) -> None:
    desk.put("inputs/request/request.txt", "Add the orchard survey to the report.")
    paras = [f"Paragraph {n}. {'The tide was noted once more here. ' * 40}" for n in range(120)]
    paras[70] = "The orchard survey was taken in spring. " + "It is long. " * 30
    desk.draft("a.docx", word(*paras))
    (ask,) = desk.asks(DONE)
    assert "a.docx | P71" in texts(ask)
    assert sum(map(len, texts(ask).values())) < rr.WHOLE_CHARS


def test_a_reply_is_asked_about_and_an_empty_one_has_nothing_to_ask(desk: Desk) -> None:
    assert texts(desk.asks(ASKS)[0])["the reply"] == "The letter is filed."
    desk.result["message"] = " "
    assert [f.status for f in desk.says(ASKS) if isinstance(f, cr.Found)] == ["met"]


def test_a_reply_may_ask_only_as_the_one_question_the_work_ends_with(desk: Desk) -> None:
    desk.result |= {"form": "answer", "message": "Which boat is it?"}
    (usual,) = desk.asks(ASKS)
    assert "the request | request.txt" not in texts(usual) and desk.asks(DONE)
    desk.result["asks_firm"] = True
    (only,) = desk.asks(ASKS)
    assert texts(only)[HOW] != texts(usual)[HOW] and "the request | request.txt" in texts(only)
    assert not desk.asks(DONE)
    desk.draft("a.docx", word("Dear caretaker."))  # with work beside it, it is a reply like any other
    (again,) = desk.asks(ASKS)
    assert texts(again)[HOW] == texts(usual)[HOW] and desk.asks(DONE)


def test_a_correction_has_no_reply_to_say_anything_in(desk: Desk) -> None:
    desk.result["message"] = ""
    desk.checker["origin"] = "correction"
    not_verified = (cr.NotVerified("seal", "", "The age of the seal is as stated", "y"),)
    assert desk.asks(STATES, replace(desk.ctx(), not_verified=not_verified)) == desk.asks(ASKS) == []


def test_each_property_not_verified_is_one_item_with_the_files_it_is_of(desk: Desk) -> None:
    desk.draft("a.docx", word("One."))
    ctx = desk.ctx()
    assert [f.status for f in desk.says(STATES, ctx) if isinstance(f, cr.Found)] == ["met"]
    unverified = (
        cr.NotVerified("ink", "a.docx", "The ink is blue", "x"),
        cr.NotVerified("ink", "a.docx#p", "The ink is blue", "x"),
        cr.NotVerified("seal", "", "The seal is whole", "y"),
    )
    (ask,) = desk.asks(STATES, replace(ctx, not_verified=unverified))
    assert len(ask.items) == 2
    said = [texts(ask)[i.text.partition("\n")[0]] for i in ask.items]
    assert "a.docx" in said[0] and "The ink is blue" in said[0] and "The seal is whole" in said[1]


def test_nothing_said_at_all_of_what_was_not_verified_can_be_quoted(desk: Desk) -> None:
    desk.result["message"] = ""
    ctx = replace(desk.ctx(), not_verified=(cr.NotVerified("seal", "", "The seal is whole", "y"),))
    (ask,) = desk.asks(STATES, ctx)
    assert ask.items[0].text.partition("\n")[0] in texts(ask)


def test_what_the_reply_claims_is_read_beside_the_acts_and_the_files(desk: Desk) -> None:
    desk.draft("a.docx", word("One."))
    desk.result["acts"] = [{"act": "rename", "target": "folder 4"}]
    listed = prop("claims", "control.items.reasoning_request:reply_claims")
    (ask,) = rr.reply_claims(desk.ctx(), listed, ())
    assert not isinstance(ask, cr.Found)
    assert {"the reply", rr.ACTS, rr.MADE} <= set(texts(ask))
