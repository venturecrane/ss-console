"""Intake from the email to its verdict, with saved answers. Every name and word is invented."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from control.intake import facts as f
from control.intake.decide import Pending, begin, finish
from control.ports import Answered
from control.reasoners.scripted import Saved, Scripted
from control.tests.test_intake_sort import FIRM, LOGO, PAT, REN, SCAN, email, record
from workrunner.standins.clock import ManualClock

OURS = (f.Said("It is on the shelf.", "Blue ledger"),)


def run(
    tmp_path: Path,
    mail: f.EmailFacts,
    held: tuple[f.Candidate, ...] = (),
    status: str = "answered",
    takes_s: float = 1.0,
    **answer: Any,
) -> f.Verdict:
    """Both calls, over the scripted reader."""
    first = begin(mail, held, FIRM)
    assert isinstance(first, Pending)
    said = {"asks": "work", "act": "", "joins": 0, "relation": "different", **answer}
    answers = [said] if status == "answered" else []
    clock = ManualClock(tmp_path / "clock.db")
    reader = Scripted([Saved(Answered(first.ask.ask_id, status, answers, 0.01), takes_s)], clock)
    handle = reader.start(first.ask)
    assert reader.result(handle) is None
    clock.advance(first.ask.limit.wall_s)
    return finish(mail, held, FIRM, reader.result(handle))


@pytest.mark.parametrize(
    ("answer", "route", "klass", "act"),
    [
        ({"asks": "work"}, f.WORKSPACE, f.WORK, ""),
        ({"asks": "question"}, f.OPERATOR, f.QUESTION, ""),
        ({"asks": "act", "act": "stack-crates"}, f.OPERATOR, f.SEAT_ACT, "stack-crates"),
        ({"asks": "work", "act": "lamp-count"}, f.OPERATOR_JOB, f.KEPT_JOB, "lamp-count"),
        ({"asks": "act", "act": "lamp-count"}, f.OPERATOR_JOB, f.KEPT_JOB, "lamp-count"),
    ],
)
def test_each_reading_has_its_route(tmp_path: Path, answer: dict[str, Any], route: str, klass: str, act: str) -> None:
    got = run(tmp_path, email(), **answer)
    assert (got.route, got.intake_class, got.act) == (route, klass, act)


@pytest.mark.parametrize("status", ["unreached", "over_limit", "malformed"])
def test_a_read_that_failed_is_work(tmp_path: Path, status: str) -> None:
    got = run(tmp_path, email(), (record(own_words="Other."),), status=status)
    assert (got.route, got.why, got.related) == (f.WORKSPACE, status, ("r-1",))


def test_a_read_past_its_time_is_work(tmp_path: Path) -> None:
    assert run(tmp_path, email(), takes_s=21, asks="question").why == "over_limit"
    got = finish(email(), [], FIRM, None)
    assert (got.route, got.why) == (f.WORKSPACE, "no_answer_in_time")


def test_an_answer_out_of_form_is_work_and_joins_nothing(tmp_path: Path) -> None:
    got = run(tmp_path, email(), (record(own_words="Other."),), asks="ask", joins=1, relation="same")
    assert (got.route, got.why, got.joins, got.related) == (f.WORKSPACE, "malformed", "", ("r-1",))


@pytest.mark.parametrize("answer", [{"asks": "act", "act": "burn-it"}, {"asks": "act"}, {"act": "Pat's own words"}])
def test_an_act_the_seat_does_not_have_is_work_and_is_not_repeated(tmp_path: Path, answer: dict[str, Any]) -> None:
    got = run(tmp_path, email(), **answer)
    assert (got.route, got.why, got.act) == (f.WORKSPACE, "unknown_act", "")
    assert answer.get("act", "-") not in got.facts.values()


def test_an_answer_to_another_ask_is_never_used() -> None:
    held = (record(1, own_words="One."), record(2, own_words="Two."))
    first = begin(email(), held, FIRM)
    assert isinstance(first, Pending)
    same = {"asks": "work", "act": "", "joins": 1, "relation": "same"}
    answered = Answered(first.ask.ask_id, "answered", [same], 0.0)
    assert finish(email(), held, FIRM, answered).joins == "r-2"
    # The newest record closed meanwhile, so number 1 would now name the other one.
    got = finish(email(), held[:1], FIRM, answered)
    assert (got.route, got.why, got.joins, got.related) == (f.WORKSPACE, "answers_another_ask", "", ("r-1",))


def test_words_that_could_not_be_read_are_work_without_a_read() -> None:
    got = begin(email(own_words=None), [record()], FIRM)
    assert isinstance(got, f.Verdict) and (got.route, got.why, got.related) == (f.WORKSPACE, "words_unread", ("r-1",))


# -- code after the read --


def test_a_thank_you_in_a_thread_we_wrote_in_closes(tmp_path: Path) -> None:
    mail = email(subject="Re: Blue ledger", own_words="Thanks, perfect.", operator_wrote=OURS, files=(LOGO,))
    got = run(tmp_path, mail, asks="nothing")
    assert (got.route, got.intake_class) == (f.NONE, f.NOTHING_ASKED)


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"operator_wrote": ()}, "no_earlier_message"),
        ({"files": (SCAN,)}, "carries_a_file"),
        ({"is_forward": True}, "carries_a_file"),
        ({"own_words": "a" * 200}, "too_long_for_nothing"),
        ({"own_words": "Thanks. Is the red one in?"}, "asks_a_question"),
        ({"own_words": ""}, "words_unread"),
        ({"subject": "Where is the red one?"}, "asks_a_question"),
        ({"operator_wrote": (*OURS, f.Said("Shall I send it?"))}, "answers_our_question"),
        ({"operator_wrote": (f.Said(None, "Blue ledger"),)}, "words_unread"),
    ],
)
def test_nothing_does_not_stand_on_the_reading_alone(tmp_path: Path, over: dict[str, Any], why: str) -> None:
    mail = email(**{"own_words": "Thanks.", "operator_wrote": OURS, **over})
    got = run(tmp_path, mail, asks="nothing")
    assert (got.route, got.why) == (f.WORKSPACE, why)


def test_nothing_stands_just_under_the_length_and_under_our_own_questioning_subject(tmp_path: Path) -> None:
    ours = (f.Said("Yes, it is.", "Is it in?"),)
    mail = email(own_words="a" * 199, subject="Re: Is it in?", operator_wrote=ours)
    assert run(tmp_path, mail, asks="nothing").intake_class == f.NOTHING_ASKED


@pytest.mark.parametrize("over", [{"files": (SCAN,)}, {"is_forward": True}])
def test_a_question_about_material_is_work(tmp_path: Path, over: dict[str, Any]) -> None:
    got = run(tmp_path, email(**over), asks="question")
    assert (got.route, got.why) == (f.WORKSPACE, "question_with_material")


def test_a_question_with_only_a_signature_stays_a_question(tmp_path: Path) -> None:
    assert run(tmp_path, email(files=(LOGO,)), asks="question").intake_class == f.QUESTION


def test_an_email_too_long_to_show_whole_is_work(tmp_path: Path) -> None:
    got = run(tmp_path, email(own_words="a " * 2500), asks="question")
    assert (got.route, got.why) == (f.WORKSPACE, "words_cut_short")


# -- the two measured shapes, and what they were not built from --


def test_an_out_of_office_starts_nothing() -> None:
    mail = email(is_automatic=True, subject="Automatic reply: Blue ledger", own_words="I am out until Monday.")
    got = begin(mail, [record()], FIRM)
    assert isinstance(got, f.Verdict) and (got.route, got.intake_class) == (f.NONE, f.AUTOMATED)


def test_the_same_ask_in_two_conversations_is_one_record(tmp_path: Path) -> None:
    held = (record(own_words="Could you get the blue ledger letter drafted."),)
    got = run(tmp_path, email(), held, joins=1, relation="same")
    assert (got.route, got.intake_class, got.joins, got.related) == (f.NONE, f.ATTACH, "r-1", ())


def test_a_colleague_sending_the_ask_again_joins_and_a_stranger_to_it_is_never_offered(tmp_path: Path) -> None:
    held = (record(),)
    assert run(tmp_path, email(sender=REN, cc=(PAT,)), held, joins=1, relation="adds").joins == "r-1"
    got = run(tmp_path, email(sender=REN), held, joins=1, relation="same")
    assert (got.route, got.joins, got.related) == (f.WORKSPACE, "", ())


def test_two_asks_of_one_person_stay_two_and_know_each_other(tmp_path: Path) -> None:
    held = (record(1, own_words="Other."), record(2, own_words="Another."))
    for answer in ({"joins": 0}, {"joins": 1}, {"joins": 3, "relation": "same"}, {"relation": "same"}):
        got = run(tmp_path, email(), held, **answer)
        assert (got.route, got.joins, got.related) == (f.WORKSPACE, "", ("r-2", "r-1")), answer


def test_two_emails_arriving_together_never_join_each_other() -> None:
    one, two = email(order=1), email(order=2)
    first = begin(one, [record(2)], FIRM)
    second = begin(two, [record(1)], FIRM)
    assert isinstance(first, Pending) and isinstance(second, f.Verdict) and second.joins == "r-1"


def test_what_code_settled_since_stands_over_the_read() -> None:
    first = begin(email(), [], FIRM)
    assert isinstance(first, Pending)
    said = Answered(first.ask.ask_id, "answered", [{"asks": "work", "act": "", "joins": 0, "relation": "different"}], 0)
    assert finish(replace(email(), open_record="r-1"), [], FIRM, said).joins == "r-1"


def test_intake_reaches_nothing_outside() -> None:
    allowed = {"__future__", "collections", "control", "dataclasses", "hashlib", "re", "typing", "unicodedata"}
    for path in Path(f.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                known = name.split(".")[0] in allowed or name == "workrunner_adapters.check_questions"
                assert known, f"{path.name}: {name}"
                assert not name.startswith("control.coordinator"), f"{path.name}: {name}"
