"""The rows code settles alone. Every name, address and word is invented."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from control.intake import facts as f
from control.intake.sort import sort
from control.ports import Attachment

PAT, REN, LEAD = "pat@firm.example", "ren@firm.example", "lee@smd.example"
FIRM = f.Firm(
    roster=("@firm.example", "sol@other.example"),
    admins=(LEAD, PAT),
    smd_domains=("smd.example",),
    acts=(f.Kind("stack-crates", "puts crates in a stack"),),
    kept=(f.Kind("lamp-count", "counts the lamps"),),
    read_usd=0.03,
    model_key="first",
)
LOGO = f.File("image001.png", 900, signature=True)
SCAN = f.File("ledger.pdf", 5000)


def email(**over: Any) -> f.EmailFacts:
    base: dict[str, Any] = {
        "message_id": "g-9", "internet_message_id": "<9@x>", "conversation_id": "conv-9", "order": 9, "sender": PAT,
        "authenticated": True, "ours": False, "is_automatic": False, "subject": "Blue ledger",
        "own_words": "Please draft the blue ledger letter.",
    }  # fmt: skip
    return f.EmailFacts(**{**base, **over})


def record(n: int = 1, **over: Any) -> f.Candidate:
    base: dict[str, Any] = {
        "record_id": f"r-{n}", "order": n, "sender": PAT, "subject": "Blue ledger",
        "own_words": "Please draft the blue ledger letter.",
    }  # fmt: skip
    return f.Candidate(**{**base, **over})


def test_the_operators_own_mail_comes_before_everything() -> None:
    got = sort(email(ours=True, is_automatic=True, open_record="r-1"), [record()], FIRM)
    assert got and (got.route, got.intake_class) == (f.NONE, f.ECHO)


@pytest.mark.parametrize("sender", [PAT, LEAD, "stranger@else.example"])
def test_automatic_mail_never_joins_or_becomes_work_whoever_sent_it(sender: str) -> None:
    got = sort(email(is_automatic=True, sender=sender, open_record="r-1"), [record()], FIRM)
    assert got and (got.route, got.intake_class, got.joins) == (f.NONE, f.AUTOMATED, "")


def test_a_bounce_of_our_reply_is_named() -> None:
    got = sort(email(is_automatic=True, bounce_of="sent-4"), [], FIRM)
    assert got and got.facts == {"bounce_of": "sent-4"}


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"authenticated": False}, "unauthenticated"),
        ({"authenticated": False, "sender": LEAD}, "unauthenticated"),
        ({"sender": "stranger@else.example"}, "not_on_roster"),
        ({"sender": "pat@notfirm.example"}, "not_on_roster"),
        ({"sender": "stranger@smd.example"}, "not_on_roster"),
        ({"sender": ""}, "not_on_roster"),
    ],
)
def test_outside_mail_never_attaches(over: dict[str, Any], why: str) -> None:
    got = sort(email(open_record="r-1", **over), [record()], FIRM)
    assert got and (got.intake_class, got.why, got.joins) == (f.OUTSIDE, why, "")


def test_smd_is_never_a_request_unless_smd_is_the_client() -> None:
    got = sort(email(sender=" Lee@SMD.example "), [], FIRM)
    assert got and got.intake_class == f.SMD
    own = replace(FIRM, roster=("@smd.example",), smd_domains=())
    assert sort(email(sender=LEAD), [], own) is None


def test_a_firm_admin_is_not_smd_and_an_exact_roster_entry_counts() -> None:
    assert sort(email(sender=PAT), [], FIRM) is None
    assert sort(email(sender="Sol@Other.example"), [], FIRM) is None


def test_mail_in_an_open_conversation_attaches_before_any_other_reading() -> None:
    got = sort(email(open_record="r-3", answers_operator=True, own_words="", files=(SCAN,)), [record()], FIRM)
    assert got and (got.route, got.intake_class, got.joins) == (f.NONE, f.ATTACH, "r-3")


def test_a_reply_to_any_email_of_an_open_record_joins_it_and_a_forward_does_not() -> None:
    held = [record(sender=REN, subject="Other", own_words="Other", message_ids=("<1@x>", "<2@x>"))]
    got = sort(email(references=("<0@x>", "<2@x>")), held, FIRM)
    assert got and (got.joins, got.why) == ("r-1", "reply_to_its_email")
    assert sort(email(references=("<2@x>",), is_forward=True), held, FIRM) is None


def test_the_same_words_sent_again_in_a_new_conversation_join() -> None:
    again = email(subject="RE: Fwd:  blue LEDGER", own_words=" please draft the\n blue ledger  letter. ")
    got = sort(again, [record(1), record(2)], FIRM)
    assert got and (got.intake_class, got.joins, got.why) == (f.ATTACH, "r-2", "same_words")


def test_the_same_file_under_the_same_subject_joins_whatever_the_words() -> None:
    again = email(own_words="Trying once more.", files=(LOGO, replace(SCAN, name="Ledger.PDF")))
    got = sort(again, [record(files=(SCAN,))], FIRM)
    assert got and (got.joins, got.why) == ("r-1", "same_files")


@pytest.mark.parametrize(
    ("new", "held"),
    [
        ({"sender": REN, "to": (PAT,)}, {}),  # a colleague's: read, not joined by code
        ({"own_words": "Please draft the red one."}, {}),
        ({"subject": "Kim: letter"}, {"subject": "Lee: letter"}),  # the same words about another matter
        ({"files": (SCAN,)}, {"files": (replace(SCAN, size=5001),)}),  # the same words, another file
        ({"files": (SCAN,)}, {}),
        ({"own_words": "", "is_forward": True}, {"own_words": ""}),  # no words are not the same words
        ({"own_words": None}, {"own_words": ""}),
        ({"order": 1}, {"order": 1}),  # its own record
        ({"order": 1}, {"order": 2}),  # one opened after it, which may be joining this one
    ],
)
def test_code_alone_does_not_join_what_may_be_another_ask(new: dict[str, Any], held: dict[str, Any]) -> None:
    assert sort(email(**new), [record(**held)], FIRM) is None


def test_an_answer_to_the_operator_keeps_its_older_path() -> None:
    got = sort(email(answers_operator=True, own_words="yes on 1"), [], FIRM)
    assert got and got.intake_class == f.ANSWER_TO_OPERATOR and got.intake_class in f.OLDER_PATH


def test_a_file_without_words_is_an_act_and_a_signature_is_no_file() -> None:
    got = sort(email(own_words=" \n", files=(LOGO, SCAN), is_forward=True), [record()], FIRM)
    assert got and (got.route, got.intake_class, got.related) == (f.OPERATOR, f.SEAT_ACT, ("r-1",))
    assert sort(email(own_words="", files=(LOGO,)), [], FIRM) is None
    assert sort(email(own_words=None, files=(SCAN,)), [], FIRM) is None  # unread words are not no words


def test_near_takes_the_three_newest_of_the_people_on_the_email() -> None:
    held = [record(n) for n in (2, 5, 1, 4)] + [record(6, sender=REN), record(7, sender="sol@other.example")]
    assert [c.order for c in f.near(email(), held)] == [5, 4, 2]
    assert [c.order for c in f.near(email(cc=("REN@firm.example",)), held)] == [6, 5, 4]


def test_only_a_picture_the_sender_sent_before_is_a_signature() -> None:
    def picture(size: int, inline: bool = True) -> Attachment:
        return Attachment("a", "image001.png", "image/png", size, inline)

    pdf = Attachment("b", "ledger.pdf", "application/pdf", 900)
    got = f.as_files([picture(900), picture(700), picture(900, inline=False), pdf], [picture(900), pdf])
    assert [x.signature for x in got] == [True, False, False, False]


def test_a_question_mark_is_read_as_the_seat_reads_it_today() -> None:
    """Held to the older route's reading (workspace_broker/nothing_asked.py) until that is retired."""
    from workspace_broker.nothing_asked import asks

    for words in (
        "Is it in?", "Thanks.", "see https://x.example/a?b=1", "see https://x.example/a?b=1 ok?", "真的吗？", "هل وصل؟",
        "Ευχαριστώ;", "thanks; bye", "",
    ):  # fmt: skip
        assert f.holds_question(words) is asks(words), words
