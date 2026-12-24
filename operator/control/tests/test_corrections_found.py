"""Where a request's corrections may be stated. Every name, address and sentence is invented."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from control.corrections import Scope, decide as d, found as f

NOON = datetime(2030, 5, 6, 12, 0, tzinfo=timezone.utc)
RULE = "Put the index on its own page."
WREN = "wren@firm.example"
PEOPLE = d.People((d.Person("p-wren", (WREN,)),))
REQUEST = d.Request("r-1", "packet", "p-wren")
ANSWER = {"corrections": [{"quote": RULE, "applies": "every_of_kind", "about": "index"}]}


def said(text: str = RULE, **more: Any) -> f.SaidLine:
    return f.SaidLine(**{"file_id": "s-1", "sender": WREN, "sent_at": NOON, "text": text, "attributed": True, **more})


def kept(found: f.Found) -> d.Decision:
    return d.decide(found.corrections, found.messages, PEOPLE, REQUEST)


def test_a_saved_emails_quote_is_kept_for_its_matter() -> None:
    (entry,) = kept(f.gather(ANSWER, [], [said("Hello."), said()], "mt-9")).entries
    assert entry.scope == Scope("p-wren", "packet", "mt-9")
    assert (entry.source.door, entry.source.message_id) == ("saved_email", "s-1")


def test_it_crosses_matters_only_when_every_line_of_it_was_confirmed() -> None:
    sure, unsure = said(confirmed=True), said("Hello.")
    assert kept(f.gather(ANSWER, [], [sure], "mt-9")).entries[0].scope.matter is None
    assert kept(f.gather(ANSWER, [], [sure, unsure], "mt-9")).entries[0].scope.matter == "mt-9"


def test_words_in_the_thread_too_are_the_threads() -> None:
    (entry,) = kept(f.gather(ANSWER, [d.Message("m-1", WREN, RULE, NOON)], [said()], "mt-9")).entries
    assert (entry.source.message_id, entry.scope.matter) == ("m-1", None)


def test_words_nobody_could_be_named_for_are_listed_when_quoted() -> None:
    got = kept(f.gather(ANSWER, [], [said(attributed=False)], "mt-9"))
    assert got.refused == (d.Refusal(1, d.NOT_THEIR_OWN, "s-1"),)


def test_each_message_of_a_file_is_its_own() -> None:
    later = NOON + timedelta(hours=1)
    lines = [said("One."), said("Two.", sender="x@else.example"), said("Three."), said("Four.", sent_at=later)]
    got = f.saved(lines, "mt-9")
    assert [(m.sender, m.text, m.sent_at) for m in got] == [
        (WREN, "One.\nThree.", NOON),
        ("x@else.example", "Two.", NOON),
        (WREN, "Four.", later),
    ]


def test_the_leads_answer_is_passed_on_and_one_bare_object_is_a_list_of_one() -> None:
    back = {"line": 2, "quote": "Stop that."}
    got = f.gather({"corrections": ANSWER["corrections"][0], "withdraws": back}, [], [], "mt-9")
    assert (got.corrections, got.withdraws) == (ANSWER["corrections"], [back])
    none = f.gather({}, [], [], "mt-9")
    assert kept(none) == d.Decision() and none.withdraws is None
    assert kept(f.gather({"corrections": "x"}, [], [], "mt-9")).refused == (d.Refusal(0, d.NOT_IN_FORM),)
