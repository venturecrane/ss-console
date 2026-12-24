"""Whose words a correction is, and how far it reaches. Every name, address and sentence is invented."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from control import corrections
from control.corrections import Line
from control.corrections import decide as d

NOON = datetime(2030, 5, 6, 12, 0, tzinfo=timezone.utc)
RULE = "Put the index on its own page in every packet."

PEOPLE = d.People(
    roster=(
        d.Person("p-wren", ("wren@firm.example", "wren@home.example")),
        d.Person("p-otter", ("otter@firm.example",)),
        d.Person("p-clerk", ("clerk@firm.example",), attorney=False),
        d.Person("p-chief", ("chief@firm.example",)),
    ),
    administrators=("chief@firm.example", "office@firm.example", "help@vendor.example"),
    ours=("vendor.example",),
)
REQUEST = d.Request("r-1", "packet", signer="p-wren")


def msg(text: str = RULE, sender: str = "Wren <Wren@Firm.example>", **more: Any) -> d.Message:
    return d.Message(**{"message_id": "m-1", "sender": sender, "text": text, "sent_at": NOON, **more})


def ask(quote: str = RULE, applies: str = "every_of_kind", **more: Any) -> dict[str, Any]:
    return {"quote": quote, "applies": applies, "about": "the index", **more}


def one(item: Any, *messages: d.Message, request: d.Request = REQUEST) -> d.Decision:
    return d.decide([item], messages, PEOPLE, request)


def codes(got: Any) -> list[str]:
    return [r.code for r in got.refused]


# -- the entry ---------------------------------------------------------------------------------------------------


def test_a_signers_sentence_becomes_their_entry_for_the_kind() -> None:
    got = one(ask(), msg(f"Hi there,\n\nPlease fix page 2. {RULE} Thanks!"))
    (entry,) = got.entries
    assert entry.scope == corrections.Scope("p-wren", "packet", None)
    assert (entry.text, entry.about, entry.status) == (RULE, "the index", corrections.ACTIVE)
    assert entry.source == corrections.Source("email", "m-1", RULE, "p-wren", NOON, "r-1")
    assert (entry.served_in, entry.answered_in, got.refused) == ((), (), ())


def test_every_document_has_no_kind_and_the_second_address_is_the_same_person() -> None:
    (entry,) = one(ask(applies="every_document"), msg(sender="wren@home.example")).entries
    assert entry.scope == corrections.Scope("p-wren", None, None)


def test_the_entry_holds_the_messages_own_words_not_the_leads() -> None:
    said = "Don\u2019t use block quotes, ever!"
    (entry,) = one(ask("don't use block quotes ever."), msg(said)).entries
    assert entry.text == entry.source.quote == said


def test_this_document_makes_no_entry_and_is_still_accounted_for() -> None:
    got = d.decide([ask(applies="this_document"), ask()], [msg()], PEOPLE, REQUEST)
    assert got.this_document == (1,)
    assert len(got.entries) == 1 and not got.refused


def test_the_same_words_keep_one_id_and_a_later_message_gets_another() -> None:
    first, again = one(ask(), msg()).entries[0], one(ask(RULE.upper()), msg()).entries[0]
    later = one(ask(), msg(message_id="m-2")).entries[0]
    assert first.id == again.id != later.id
    twice = d.decide([ask(), ask()], [msg()], PEOPLE, REQUEST)
    assert len(twice.entries) == 1 and twice.refused == (d.Refusal(2, d.REPEATED, "m-1"),)


# -- whole sentences of one message ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("Put the index on its own page", RULE),
        ("on its own page in every packet.", RULE),
        ("Never number the exhibits.", "Never number the exhibits unless I ask. Thanks."),
        ("Use blue tabs. Skip the cover.", "Use blue tabs. Not red. Skip the cover."),
        ("Use blue tabs. Skip the cover.", "Use blue tabs.\n\nSkip the cover."),
        (RULE, "See below.\n\nOn Monday, Otter wrote:\n" + RULE),
        (RULE, "See below.\n\nOn Monday 5 May 2030 at 9:14, Otter Example\n<otter@firm.example> wrote:\n" + RULE),
        (RULE, "Agreed.\n> " + RULE),
        (RULE, "FYI\n\nFrom: otter@firm.example\nSubject: x\n\n" + RULE),
    ],
)
def test_a_part_of_a_sentence_or_somebody_elses_words_are_refused(quote: str, text: str) -> None:
    got = one(ask(quote), msg(text))
    assert not got.entries and got.refused == (d.Refusal(1, d.NOT_WHOLE),)


def test_two_sentences_from_two_messages_are_not_one_quote() -> None:
    got = one(ask("Use blue tabs. Skip the cover."), msg("Use blue tabs."), msg("Skip the cover.", message_id="m-2"))
    assert codes(got) == [d.NOT_WHOLE]


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("Use blue tabs. Skip the cover.", "Hi. Use blue tabs.  Skip the cover. Bye."),
        ("Use blue tabs", "Two things\n- Use blue tabs\n- Skip the cover"),
        ("Use blue tabs", "Two things\r\n1. Use blue tabs\r\n2. Skip the cover"),
        ("Use \u201cIndex\u201d as the title.", 'Always say it so. Use "Index" as the title.'),
        ("please keep the tabs blue", "hi team,\nplease keep the tabs blue\nthanks"),
    ],
)
def test_whole_sentences_are_found_however_they_were_typed(quote: str, text: str) -> None:
    assert len(one(ask(quote), msg(text)).entries) == 1


def test_a_sentence_a_mail_program_broke_in_two_is_still_one() -> None:
    text = (
        "Thanks for sending this one over, it reads well and I have one note.\n"
        "From here on please never number the exhibits in any packet that you\n"
        "Send to the clerk unless I have asked for that in the request itself."
    )
    whole = (
        "From here on please never number the exhibits in any packet that you Send to the clerk "
        "unless I have asked for that in the request itself."
    )
    # "From here" opens the second line and is not a quoted header.
    assert codes(one(ask("From here on please never number the exhibits in any packet that you"), msg(text))) == [
        d.NOT_WHOLE
    ]
    assert one(ask(whole), msg(text)).entries[0].text == whole


# -- the person --------------------------------------------------------------------------------------------------


def test_nothing_in_the_proposal_or_the_text_says_who_it_was() -> None:
    item = ask(person="p-otter", stated_by="p-otter", kind="memo")
    (entry,) = one(item, msg(f"This is Otter writing. {RULE}")).entries
    assert (entry.scope.person, entry.scope.kind) == ("p-wren", "packet")


@pytest.mark.parametrize("sender", ["stranger@else.example", '"wren@firm.example" <stranger@else.example>'])
def test_a_sender_not_on_the_roster_is_listed(sender: str) -> None:
    assert one(ask(), msg(sender=sender)).refused == (d.Refusal(1, d.NOT_ON_ROSTER, "m-1"),)


def test_an_address_two_people_share_is_nobodys() -> None:
    shared = d.People((d.Person("a", ("front@firm.example",)), d.Person("b", ("front@firm.example",))))
    assert codes(d.decide([ask()], [msg(sender="front@firm.example")], shared, d.Request("r", "packet"))) == [
        d.AMBIGUOUS
    ]


def test_firm_wide_only_from_an_administrator() -> None:
    chief = one(ask(whose="firm"), msg(sender="chief@firm.example"))
    office = one(ask(applies="every_document", whose="firm"), msg(sender="office@firm.example"))
    assert chief.entries[0].scope == corrections.Scope(None, "packet", None)
    assert chief.entries[0].source.stated_by == "p-chief"
    assert office.entries[0].scope == corrections.Scope(None, None, None)
    assert office.entries[0].source.stated_by == "office@firm.example"


@pytest.mark.parametrize(("sender", "person"), [("wren@firm.example", "p-wren"), ("otter@firm.example", "p-otter")])
def test_firm_wide_from_another_attorney_is_narrowed_to_them_never_refused(sender: str, person: str) -> None:
    got = one(ask(whose="firm"), msg(sender=sender))
    assert [e.scope.person for e in got.entries] == [person] and not got.refused


def test_an_administrators_own_wish_is_not_made_the_firms() -> None:
    signs = d.Request("r-2", "packet", signer="p-chief")
    assert one(ask(), msg(sender="chief@firm.example"), request=signs).entries[0].scope.person == "p-chief"
    assert codes(one(ask(), msg(sender="office@firm.example"))) == [d.FIRM_NOT_SAID]


@pytest.mark.parametrize(
    ("sender", "whose"),
    [
        ("clerk@firm.example", "own"),
        ("clerk@firm.example", "firm"),
        ("otter@firm.example", "own"),  # on a document wren signs
        ("wren@firm.example", "another"),
        ("chief@firm.example", "another"),
    ],
)
def test_a_relay_makes_no_entry_and_is_listed(sender: str, whose: str) -> None:
    got = one(ask(whose=whose), msg(sender=sender))
    assert not got.entries and got.refused == (d.Refusal(1, d.RELAY, "m-1"),)


def test_with_no_signer_an_attorneys_wish_is_their_own() -> None:
    got = one(ask(), msg(sender="otter@firm.example"), request=d.Request("r-3", "memo"))
    assert got.entries[0].scope == corrections.Scope("p-otter", "memo", None)


@pytest.mark.parametrize(
    "more",
    [
        {"door": "smd_finding"},
        {"door": "supervisor"},
        {"door": "a_door_built_later"},
        {"sender": "help@vendor.example"},  # an administrator of the seat, and still not the firm
    ],
)
def test_a_finding_of_smds_or_the_supervisors_is_refused(more: dict[str, Any]) -> None:
    assert codes(one(ask(whose="firm"), msg(**more))) == [d.NOT_A_PERSONS]


def test_the_firms_own_email_is_kept_though_a_finding_repeats_it() -> None:
    got = one(ask(), msg(door="supervisor", message_id="f-1"), msg())
    assert got.entries[0].source.message_id == "m-1" and not got.refused


@pytest.mark.parametrize("more", [{"forwarded": True}, {"attributed": False}, {"sender": ""}])
def test_words_that_may_be_anothers_are_refused(more: dict[str, Any]) -> None:
    assert codes(one(ask(), msg(**more))) == [d.NOT_THEIR_OWN]


# -- the reach ---------------------------------------------------------------------------------------------------


def test_every_of_kind_needs_a_kind() -> None:
    no_kind = d.Request("r-4", None)
    assert codes(one(ask(), msg(), request=no_kind)) == [d.NO_KIND]
    assert len(one(ask(applies="every_document"), msg(), request=no_kind).entries) == 1


def test_a_saved_emails_words_stay_in_their_matter_until_the_sender_is_confirmed() -> None:
    held = one(ask(), msg(door="saved_email", matter="mt-9"))
    assert held.entries[0].scope == corrections.Scope("p-wren", "packet", "mt-9")
    crossed = one(ask(), msg(door="saved_email", matter="mt-9", confirmed=True))
    assert crossed.entries[0].scope.matter is None
    assert codes(one(ask(), msg(door="saved_email"))) == [d.NO_MATTER]


# -- the form ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "item",
    [
        "a sentence",
        {"quote": RULE},
        {"applies": "every_document"},
        ask("..."),
        ask(applies="always"),
        ask(applies=["every_document"]),
        ask(whose="everyone"),
        {**ask(), "about": 3},
    ],
)
def test_a_proposal_out_of_form_is_listed_and_the_next_still_judged(item: Any) -> None:
    got = d.decide([item, ask()], [msg()], PEOPLE, REQUEST)
    assert got.refused == (d.Refusal(1, d.NOT_IN_FORM),) and len(got.entries) == 1


def test_no_proposal_and_a_proposal_that_is_no_list() -> None:
    assert d.decide(None, [msg()], PEOPLE, REQUEST) == d.Decision()
    assert d.decide("x", [msg()], PEOPLE, REQUEST).refused == (d.Refusal(0, d.NOT_IN_FORM),)


# -- taking a line back ------------------------------------------------------------------------------------------

BACK = "Stop putting the index on its own page."
OWN = Line(4, "e-own", RULE, "p-wren", NOON - timedelta(days=9))
FIRMS = Line(5, "e-firm", "Use blue tabs.", None, NOON - timedelta(days=9))


def back(line: Any, *messages: d.Message, quote: Any = BACK) -> d.Withdrawals:
    return d.withdraw([{"line": line, "quote": quote}], messages, PEOPLE, [OWN, FIRMS])


def test_a_person_takes_back_their_own_line_in_their_own_words() -> None:
    assert back(4, msg(BACK)).accepted == (d.Withdrawal("e-own", "p-wren", BACK, "m-1"),)


@pytest.mark.parametrize("line", [4, 5])
def test_an_administrator_takes_back_any_line(line: int) -> None:
    (got,) = back(line, msg(BACK, sender="office@firm.example")).accepted
    assert got.by == "office@firm.example"


@pytest.mark.parametrize(
    ("line", "message", "code"),
    [
        (4, msg(BACK, sender="otter@firm.example"), d.NOT_THEIRS),
        (5, msg(BACK), d.NOT_THEIRS),
        (4, msg(BACK, sender="stranger@else.example"), d.NOT_ON_ROSTER),
        (4, msg(BACK, sender="help@vendor.example"), d.NOT_A_PERSONS),
        (4, msg(BACK, door="supervisor"), d.NOT_A_PERSONS),
        (4, msg(BACK, forwarded=True), d.NOT_THEIR_OWN),
        (4, msg(BACK, sent_at=OWN.stated_on), d.STATED_LATER),
        (4, msg(BACK, sent_at=OWN.stated_on - timedelta(days=1)), d.STATED_LATER),
        (4, msg("Stop putting the index on its own page for this one."), d.NOT_WHOLE),
        (6, msg(BACK), d.NOT_A_LINE),
        ("4", msg(BACK), d.NOT_IN_FORM),
        (True, msg(BACK), d.NOT_IN_FORM),
    ],
)
def test_a_withdrawal_that_does_not_stand_is_listed(line: Any, message: d.Message, code: str) -> None:
    got = back(line, message)
    assert not got.accepted and codes(got) == [code]


def test_a_line_is_taken_back_once_and_an_answer_out_of_form_is_listed() -> None:
    item = {"line": 4, "quote": BACK}
    got = d.withdraw([item, item, {"line": 4}], [msg(BACK)], PEOPLE, [OWN])
    assert len(got.accepted) == 1 and codes(got) == [d.REPEATED, d.NOT_IN_FORM]
    assert codes(d.withdraw(7, [], PEOPLE, [])) == [d.NOT_IN_FORM]
    assert d.withdraw(None, [], PEOPLE, []) == d.Withdrawals()


# -- what the package may reach ----------------------------------------------------------------------------------


def test_the_package_imports_only_itself_and_the_standard_library() -> None:
    allowed = {"__future__", "collections", "dataclasses", "datetime", "email", "hashlib", "json", "re", "typing"}
    for path in Path(corrections.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                assert name.startswith("control.corrections") or name.split(".")[0] in allowed, (path.name, name)
