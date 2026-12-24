"""What a document states, against the matter and against the other files."""

from __future__ import annotations

from control import checklist_run as cr
from control.items.reasoning_form import HOW, document_of
from control.tests.test_items_reasoning_inputs import Desk, desk, texts, word

__all__ = ["desk"]
FACTS, SAME = "facts", "same_facts"


def _about(desk: Desk, words: str) -> dict[str, str]:
    """What the call that asks about the paragraph with these words is handed."""
    for ask in desk.asks(FACTS):
        got = texts(ask)
        if any(words in got[i.text.partition("\n")[0]] for i in ask.items):
            return got
    raise AssertionError("not asked about")


def test_a_wrong_fact_is_read_against_the_page_the_lead_did_not_cite(desk: Desk) -> None:
    pages = [f"Entry {n}. {'The tide was noted. ' * 200}" for n in range(30)]
    pages[17] = "The ferry ticket cost $41.00."
    desk.matter(log=pages)
    desk.draft("a.docx", word("The ferry ticket cost $14.00."))
    desk.result["claims"] = [{"text": "$14.00", "file": "log", "page": 3, "quote": "x"}]
    assert "log | page 18" in _about(desk, "$14.00")


def test_a_wrong_name_with_no_value_in_it_finds_its_page_too(desk: Desk) -> None:
    pages = [f"Entry {n}. {'The tide was noted. ' * 200}" for n in range(30)]
    pages[22] = "Orla Penhallow repaired the boathouse roof."
    desk.matter(log=pages)
    desk.draft("a.docx", word("The boathouse roof was repaired by Tamsin Reddaway."))
    assert "log | page 23" in _about(desk, "boathouse")


def test_a_small_matter_goes_whole(desk: Desk) -> None:
    desk.matter(log=["The gate is green.", "Nothing alike."])
    desk.draft("a.docx", word("The dog barked."))
    assert {"log | page 1", "log | page 2"} <= set(_about(desk, "dog"))


def test_what_the_blank_form_holds_is_not_asked_and_what_only_an_example_holds_is(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    form, shared, new = "We write about the gate.", "The gate cost $90.00.", "The gate is blue."
    desk.draft("a.docx", word(form, shared, new), base=word(form), examples=[word(form, shared)])
    desk.result["message"] = ""
    (ask,) = desk.asks(FACTS)
    asked = [texts(ask)[i.text.partition("\n")[0]] for i in ask.items]
    assert asked == [shared, new]
    assert form in texts(ask).values()  # still there to be read by


def test_a_document_that_is_all_the_blank_form_says_it_is_met(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    desk.draft("a.docx", word("We write."), base=word("We write."))
    assert [f.status for f in desk.says(FACTS) if isinstance(f, cr.Found)] == ["met"]


def test_a_revision_is_read_like_any_document(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    desk.draft("a.docx", word("The gate is blue."))
    desk.result["form"] = "revision"
    desk.files[0]["revises"] = "id-1"
    assert desk.asks(FACTS)


def test_not_verified_only_when_nobody_could_read_a_page(desk: Desk) -> None:
    desk.draft("a.docx", word("The gate is blue."))
    (found,) = desk.says(FACTS)
    assert isinstance(found, cr.Found) and found.status == "not_verified"
    desk.result["message"] = "The gate was painted on May 2, 2031."
    assert [f.item for f in desk.says(FACTS) if isinstance(f, cr.Found)] == ["a.docx", "the reply"]
    desk.put("case-files/files/id-9 scan.pdf", b"%PDF")
    assert desk.asks(FACTS)  # a page no search can find is still no page that gives it


def test_a_cited_page_with_no_text_is_handed_as_a_picture(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    desk.put("case-files/files/id-9 scan.pdf", b"%PDF")
    desk.draft("a.docx", word("The bell cost $77.00."))
    desk.result["bills"] = [{"amount": "$77.00", "file": "id-9", "page": 4, "quote": "$77.00"}]
    desk.result["message"] = ""
    (ask,) = desk.asks(FACTS)
    assert isinstance(ask.material, list)
    assert [m.label for m in ask.material if m.kind == "picture"] == ["scan.pdf | page 4"]


def test_a_file_nothing_can_be_read_from_is_never_met(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    desk.draft("a.docx", b"not a Word file")
    for runs in (FACTS, SAME, "sections", "attachment_statements"):
        got = desk.says(runs)
        assert [f.status for f in got if isinstance(f, cr.Found)] == ["not_verified"], runs


def test_every_paragraph_is_asked_about_once_in_calls_of_a_bounded_size(desk: Desk) -> None:
    desk.matter(log=[f"Page {n}. {'The tide was noted. ' * 300}" for n in range(40)])
    desk.draft(
        "a.docx", word(*(f"On day {n} the crew of boat {n} painted hull {n}." for n in range(90)), "Done.", "Done.")
    )
    desk.result["message"] = ""
    asks = desk.asks(FACTS)
    named = [i.item for a in asks for i in a.items]
    assert len(named) == len(set(named)) == 92
    assert all(len(a.items) <= 20 for a in asks)


def test_the_same_work_is_the_same_ask_and_a_paragraph_put_in_changes_no_items_name(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    desk.draft("a.docx", word("The gate is blue.", "The dog barked."))
    first, again = desk.asks(FACTS), desk.asks(FACTS)
    assert [a.ask_id for a in first] == [a.ask_id for a in again]
    before = {i.item for a in first for i in a.items}
    desk.draft("a.docx", word("A new line.", "The gate is blue.", "The dog barked."))
    after = {i.item for a in desk.asks(FACTS) for i in a.items}
    assert before < after


def test_an_exhibit_is_not_asked_whether_it_is_true(desk: Desk) -> None:
    desk.matter(log=["The gate is green."])
    desk.exhibit("b.docx", word("The gate is pink."))
    desk.result["message"] = ""
    (found,) = desk.says(FACTS)
    assert isinstance(found, cr.Found) and found.status == "met"


def test_the_reply_is_read_against_the_matter_with_a_file_and_with_none(desk: Desk) -> None:
    pages = [f"Entry {n}. {'The tide was noted. ' * 200}" for n in range(30)]
    pages[17] = "The ferry ticket cost $41.00."
    desk.matter(log=pages)
    desk.result |= {"form": "answer", "message": "The ferry ticket cost $14.00."}
    (alone,) = desk.asks(FACTS)
    assert document_of(alone.items[0].item) == "the reply" and "log | page 18" in texts(alone)
    desk.draft("a.docx", word("The gate is blue."))
    beside, reply = desk.asks(FACTS)
    assert [document_of(a.items[0].item) for a in (beside, reply)] == ["a.docx", "the reply"]
    assert texts(beside)[HOW] != texts(reply)[HOW] == texts(alone)[HOW]


# -- one file against another ----------------------------------------------------------------------------------


def _pairs(desk: Desk) -> set[str]:
    return {document_of(i.item) for a in desk.asks(SAME) for i in a.items}


def test_every_pair_of_drafted_files_and_the_reply_is_compared_and_no_exhibit(desk: Desk) -> None:
    desk.draft("a.docx", word("The gate was painted on May 2, 2031."))
    desk.draft("b.docx", word("The gate was painted on May 3, 2031."))
    desk.exhibit("c.docx", word("The gate was painted on June 9, 2031."))
    desk.exhibit("d.docx", word("The gate was never painted."))
    assert _pairs(desk) == {"a.docx | b.docx", "a.docx | the reply", "b.docx | the reply"}
    assert not any(label.startswith(("c.docx", "d.docx")) for a in desk.asks(SAME) for label in texts(a))


def test_one_file_is_compared_with_the_reply(desk: Desk) -> None:
    desk.draft("a.docx", word("The gate was painted on May 2, 2031."))
    assert _pairs(desk) == {"a.docx | the reply"}
    desk.result["message"] = ""
    assert [f.status for f in desk.says(SAME) if isinstance(f, cr.Found)] == ["met"]


def test_two_long_files_are_compared_part_with_every_part(desk: Desk) -> None:
    desk.result["message"] = ""
    long = [f"Paragraph {n}. {'The tide was noted again. ' * 150}" for n in range(24)]
    desk.draft("a.docx", word(*long))
    desk.draft("b.docx", word(*long))
    asks = desk.asks(SAME)
    met = {(x, y) for a in asks for x in texts(a) for y in texts(a) if x.startswith("a.") and y.startswith("b.")}
    assert len(asks) > 1 and len(met) == 24 * 24
    assert all(HOW in texts(a) for a in asks)
