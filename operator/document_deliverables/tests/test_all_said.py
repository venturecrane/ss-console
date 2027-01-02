"""Everything an agent ended a turn with is its step's words, never its last message alone. The transcripts are invented, in
the form Claude Code writes them (stand.py ``session``)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.coordinator import agents
from document_deliverables.tests.stand import NOTICE, Stand, session
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_rules_marked import FIRMS, KIND, STATED, hands_back, line

__all__ = ["own"]  # the fixture
REPORT = "1. The date.\nWRONG: the date in the note is not the one in the file.\n\nVERDICT: WRONG"
CLOSING = "My findings above stand.\nVERDICT: WRONG"
RIGHT = "Nothing else came of it.\nVERDICT: RIGHT"
LOOKS = ("tool_use", "Let me read the next page.")


def end(text: str) -> tuple[str, str]:
    return "end_turn", text


def ran(own: Stand, last: str | None, write: Callable[[str], object], **result: Any) -> str:
    """One step run with this result and this transcript: its words."""
    rec = own.rec
    rec.dir.mkdir(parents=True, exist_ok=True)

    def launch(_place: object, _message: str, _usd: float, sid: str, out: Path, *_a: object) -> None:
        write(sid)
        got = {"total_cost_usd": 0.01, "result": last, "is_error": False, **result}
        out.write_text("" if last is None else json.dumps(got) + "\n")

    own.patch.setattr(agents, "launch", launch)
    return agents.run(rec, "checker", "Look.")


def apart(own: Stand) -> object:
    """The step's messages as they are kept beside its words: none where there was one."""
    return own.rec.state["parts"]["checker"]


@pytest.mark.parametrize(
    "between",
    [
        pytest.param([NOTICE], id="a notice woke it"),
        pytest.param([NOTICE, LOOKS], id="it looked again first"),
        pytest.param([NOTICE, end("Still waiting for the other one."), NOTICE], id="two notices"),
    ],
)
def test_the_report_and_the_closing_line_are_both_kept(
    own: Stand, between: list[tuple[str, str]], capsys: pytest.CaptureFixture[str]
) -> None:
    said = ran(own, CLOSING, lambda sid: session(own.home, sid, LOOKS, end(REPORT), *between, end(CLOSING)))
    waits = [text for stop, text in between if stop == "end_turn"]
    assert apart(own) == [REPORT, *waits, CLOSING] and said == "\n\n".join([REPORT, *waits, CLOSING])
    assert "transcript" not in capsys.readouterr().out


@pytest.mark.parametrize("ends", ["VERDICT: WRONG", "**VERDICT:** WRONG", "The work is right in all else."])
def test_what_is_said_beside_a_tool_call_is_left_out_whatever_it_ends_with(own: Stand, ends: str) -> None:
    """Nothing in the transcript tells a report there from a word between two looks, so none is guessed at."""
    beside = ("tool_use", f"WRONG: the date.\n{ends}")
    assert ran(own, CLOSING, lambda sid: session(own.home, sid, LOOKS, beside, NOTICE, LOOKS, end(CLOSING))) == CLOSING
    assert apart(own) == []


@pytest.mark.parametrize("only", ["Good.\nVERDICT: RIGHT", "\n  1. Do it.\u2028Then that. \n\nLEAD: PLAN \n"])
def test_one_final_message_is_the_result_as_it_is(own: Stand, only: str) -> None:
    said = ran(own, only, lambda sid: session(own.home, sid, LOOKS, LOOKS, end(only.strip())))
    assert said == only and apart(own) == []


def test_a_line_separator_in_a_report_loses_nothing(own: Stand) -> None:
    report = "WRONG: one.\u2028WRONG: two.\x85\nVERDICT: WRONG"
    assert ran(own, CLOSING, lambda sid: session(own.home, sid, end(report), NOTICE, end(CLOSING))).startswith(report)


def test_what_is_not_the_agents_own_is_left_out(own: Stand) -> None:
    def write(sid: str) -> None:
        session(own.home, sid, end(REPORT), NOTICE)
        session(own.home, sid, end("API Error: overloaded"), model="<synthetic>")
        session(own.home, sid, (None, "Half a sen"))  # type: ignore[arg-type] - cut off as it was said
        path = session(own.home, sid, end(CLOSING))
        helper = {"type": "assistant", "isSidechain": True, "timestamp": "2099-01-01T00:00:00.000Z",
                  "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "A helper's."}]}}  # fmt: skip
        path.write_text(json.dumps(helper) + "\n[1]\n{cut sho\n" + path.read_text())

    assert ran(own, CLOSING, write) == f"{REPORT}\n\n{CLOSING}"


def test_an_earlier_run_of_the_same_session_is_not_this_ones(own: Stand) -> None:
    def write(sid: str) -> None:
        session(own.home, sid, end("What it said that day.\nVERDICT: WRONG"), at="2020-01-01T00:00:00.000Z")
        session(own.home, sid, end("Good."), NOTICE, end(RIGHT))

    assert ran(own, RIGHT, write) == f"Good.\n\n{RIGHT}"


def test_what_the_session_was_told_after_the_run_is_not_the_runs(own: Stand) -> None:
    said = ran(own, CLOSING, lambda sid: session(own.home, sid, end(REPORT), NOTICE, end(CLOSING), end("Asked later.")))
    assert said == f"{REPORT}\n\n{CLOSING}"


def unreadable(own: Stand, sid: str) -> None:
    session(own.home, sid, end(REPORT), NOTICE, end(CLOSING)).chmod(0)


@pytest.mark.parametrize(
    "write",
    [
        pytest.param(lambda _own, _sid: None, id="none"),
        pytest.param(unreadable, id="not readable"),
        pytest.param(lambda own, sid: session(own.home, sid, end(REPORT)), id="without the result"),
    ],
)
def test_a_transcript_that_cannot_be_used_leaves_the_result_and_is_named(
    own: Stand, write: Callable[[Stand, str], object], capsys: pytest.CaptureFixture[str]
) -> None:
    assert ran(own, CLOSING, lambda sid: write(own, sid)) == CLOSING
    assert apart(own) == [] and f"{own.rec.row} checker: its transcript does not lead" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("last", "result", "ends"),
    [
        (None, {}, agents.Stopped),
        ("", {"is_error": True}, agents.Stopped),
        ("", {"subtype": "error_max_budget_usd"}, agents.CostLimit),
    ],
)
def test_a_run_with_no_answer_ends_as_before(
    own: Stand, last: str | None, result: dict[str, Any], ends: type[Exception]
) -> None:
    with pytest.raises(ends):
        ran(own, last, lambda sid: session(own.home, sid, end(REPORT)), **result)


def test_a_run_finished_after_its_coordinator_died_keeps_all_it_said(own: Stand) -> None:
    ran(own, CLOSING, lambda sid: session(own.home, sid, end(REPORT), NOTICE, end(CLOSING)))
    rec = own.rec
    rec.save(run={k: v for k, v in rec.state["run"].items() if k != "taken"})
    own.patch.setattr(agents, "launch", lambda *_a: pytest.fail("paid for again"))
    assert agents.run(rec, "checker", "Look.") == f"{REPORT}\n\n{CLOSING}"


# -- a whole request: each message is read by itself -------------------------------------------------------------------

STILL = "The date is still not the one in the file.\n**VERDICT: WRONG**"
BACK = "I looked again: the file does have that date, so what I said of it falls.\nVERDICT: RIGHT"


def goes(own: Stand, **says: str | list[str]) -> list[str]:
    """One request with these words for the Checker's steps, taken to its one reply: the steps it took."""
    own.makes()
    own.does |= {step.replace("_", " "): lambda told=told: told for step, told in says.items()}
    assert own.go() == "filed" and len(own.replies()) == 1
    return own.steps()


@pytest.mark.parametrize(
    "only",
    [
        "You asked about:\n> WRONG: the date.\n> VERDICT: WRONG\nIt is put right.\nVERDICT: RIGHT",
        "## Before\nVERDICT: WRONG\n## Now, after the fix\nVERDICT: RIGHT",
    ],
)
def test_one_message_that_quotes_an_earlier_verdict_is_read_by_its_last_line(own: Stand, only: str) -> None:
    assert goes(own, checker=REPORT, confirm=only) == ["lead", "worker", "checker", "fix", "confirm"]


def test_one_first_report_that_names_both_endings_is_read_by_its_last_line(own: Stand) -> None:
    only = "I end with one of these:\nVERDICT: WRONG\nVERDICT: RIGHT\nAll of it holds.\nVERDICT: RIGHT"
    assert goes(own, checker=only) == ["lead", "worker", "checker"]


@pytest.mark.parametrize("first", [REPORT, "WRONG: the date, it seems. I am still waiting for the last page."])
def test_a_finding_taken_back_in_a_later_message_is_asked_about_once(own: Stand, first: str) -> None:
    assert goes(own, checker=[first, BACK]) == ["lead", "worker", "checker", "verdict of checker"]
    asked = own.given("verdict of checker")
    assert first in asked and BACK in asked and asked.index(first) < asked.index(BACK)


def test_a_verdict_taken_back_at_the_check_of_a_fix_is_asked_about_once(own: Stand) -> None:
    steps = goes(own, checker=REPORT, confirm=[STILL, BACK])
    assert steps == ["lead", "worker", "checker", "fix", "confirm", "verdict of confirm"]


@pytest.mark.parametrize("answer", ["VERDICT: WRONG", "I cannot say."])
def test_a_careless_last_line_hides_no_finding(own: Stand, answer: str) -> None:
    steps = goes(own, checker=[REPORT, RIGHT], verdict_of_checker=answer)
    assert steps == ["lead", "worker", "checker", "verdict of checker", "fix", "confirm"]
    assert "WRONG: the date in the note" in own.given("fix")


def test_a_careless_last_line_at_the_check_of_a_fix_hides_none_either(own: Stand) -> None:
    steps = goes(own, checker=REPORT, confirm=[STILL, RIGHT], verdict_of_confirm="VERDICT: WRONG")
    assert steps[3:] == ["fix", "confirm", "verdict of confirm", "fix 2", "confirm 2"]
    assert "still not the one in the file" in own.given("fix 2")


@pytest.mark.parametrize("last", [CLOSING, "WRONG: the name too.\nVERDICT: WRONG"])
def test_messages_that_all_find_it_wrong_are_asked_about_too_and_the_worker_gets_them_in_order(
    own: Stand, last: str
) -> None:
    steps = goes(own, checker=[REPORT, last], verdict_of_checker="VERDICT: WRONG")
    assert steps == ["lead", "worker", "checker", "verdict of checker", "fix", "confirm"]
    assert f"{REPORT}\n\n{last}" in own.given("fix")


@pytest.mark.parametrize("first", ["Still waiting for the last page.", "All of it holds.\nVERDICT: RIGHT"])
def test_several_messages_with_nothing_wrong_are_asked_about_once_and_filed(own: Stand, first: str) -> None:
    assert goes(own, checker=[first, RIGHT]) == ["lead", "worker", "checker", "verdict of checker"]


@pytest.mark.parametrize(
    "first",
    [
        "The date is still not the one in the file.\nVERDICT: WRONG\n\nOne page is still being read.",
        "WRONG: the date is still not the one in the file. One page is still being read.",
    ],
)
def test_a_finding_with_no_verdict_under_it_is_not_lost_at_the_check_of_a_fix(own: Stand, first: str) -> None:
    steps = goes(own, checker=REPORT, confirm=[first, RIGHT], verdict_of_confirm="VERDICT: WRONG")
    assert steps[3:] == ["fix", "confirm", "verdict of confirm", "fix 2", "confirm 2"]
    assert first in own.given("verdict of confirm") and first in own.given("fix 2")


@pytest.mark.parametrize(
    "first",
    [
        "### Finding 1 (WRONG): the date is not in the file.\nVERDICT: WRONG\nOne page is still being read.",
        "| WRONG | the date is not in the file |\nOne page is still being read.",
        "The date in the note is nowhere in the file.",
    ],
)
def test_a_finding_with_no_verdict_under_it_is_not_lost_at_the_first_check(own: Stand, first: str) -> None:
    steps = goes(own, checker=[first, RIGHT], verdict_of_checker="VERDICT: WRONG")
    assert steps == ["lead", "worker", "checker", "verdict of checker", "fix", "confirm"]
    assert first in own.given("verdict of checker") and first in own.given("fix")


def test_what_was_answered_before_a_kill_is_not_asked_again(own: Stand) -> None:
    own.makes()
    own.does["checker"] = lambda: [REPORT, RIGHT]
    own.does["verdict of checker"] = lambda: "VERDICT: WRONG"

    def killed() -> None:
        raise agents.Stopped("killed")

    own.does["fix"] = killed
    assert own.go() == "stopped:killed"
    del own.does["fix"]
    assert own.go() == "filed" and own.steps().count("verdict of checker") == 1 and len(own.replies()) == 1


def test_the_look_at_the_rules_alone_is_asked_about_when_it_comes_in_several_messages(own: Stand) -> None:
    hands_back(own, FIRMS, papers=(("Note.docx", KIND),))
    own.does["rules of checker"] = lambda: ["Note.docx has no such number.", f"{line(STATED, 'FOLLOWED', 1)}\n{RIGHT}"]
    own.does["verdict of rules of checker"] = lambda: "VERDICT: WRONG"
    assert own.go() == "filed" and "no such number" in own.given("fix")
    assert own.steps() == ["lead", "worker", "checker", "rules of checker", "verdict of rules of checker", "fix", "confirm"]  # fmt: skip


def test_a_stated_rule_marked_again_as_followed_is_asked_about_once(own: Stand) -> None:
    hands_back(own, FIRMS, papers=(("Note.docx", KIND),))
    own.does["checker"] = lambda: [f"{line(STATED, 'NOT FOLLOWED', 1)}\nVERDICT: WRONG", f"{line(STATED, 'FOLLOWED', 1)}\n{BACK}"]  # fmt: skip
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker", "verdict of checker"]


def test_a_line_said_again_does_not_stand_for_a_second_paper(own: Stand) -> None:
    """Two papers, one rule; the first paper's line comes twice, under two openings, and the second's never did."""
    hands_back(own, FIRMS, papers=(("Note 1.docx", KIND), ("Note 2.docx", KIND)))
    one = line(STATED, "FOLLOWED", 1)
    own.does["checker"] = lambda: [f"My report.\n{one}\nVERDICT: RIGHT", f"As I said before:\n{one}\nVERDICT: RIGHT"]
    own.does["rules of checker"] = lambda: f"{line(STATED, 'NOT FOLLOWED', 2)}\nVERDICT: WRONG"
    assert own.go() == "filed"
    assert own.steps() == ["lead", "worker", "checker", "rules of checker", "fix", "confirm"]
