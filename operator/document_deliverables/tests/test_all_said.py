"""Everything an agent ended a turn with is its step's words, never its last message alone. The transcripts are invented, in
the form Claude Code writes them (stand.py ``session``)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables import agents
from document_deliverables.tests.stand import NOTICE, Stand, session
from document_deliverables.tests.stand import stand as own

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


def last_only(own: Stand) -> object:
    return own.rec.state.get("last_only")


@pytest.mark.parametrize(
    "between",
    [
        pytest.param([NOTICE], id="a notice woke it"),
        pytest.param([NOTICE, LOOKS], id="it looked again first"),
        pytest.param([NOTICE, end("Still waiting for the other one."), NOTICE], id="two notices"),
    ],
)
def test_the_report_and_the_closing_line_are_both_kept(own: Stand, between: list[tuple[str, str]]) -> None:
    said = ran(own, CLOSING, lambda sid: session(own.home, sid, LOOKS, end(REPORT), *between, end(CLOSING)))
    waits = [text for stop, text in between if stop == "end_turn"]
    assert said == "\n\n".join([REPORT, *waits, CLOSING])
    assert last_only(own) is None


def test_a_whole_report_that_calls_a_tool_after_it_is_kept(own: Stand) -> None:
    """It ends with the last line asked for, so it is no word between two looks."""
    said = ran(own, CLOSING, lambda sid: session(own.home, sid, LOOKS, ("tool_use", REPORT), LOOKS, end(CLOSING)))
    assert said == f"{REPORT}\n\n{CLOSING}"


@pytest.mark.parametrize("only", ["Good.\nVERDICT: RIGHT", "\n  1. Do it.\u2028Then that. \n\nLEAD: PLAN \n"])
def test_one_final_message_is_the_result_as_it_is(own: Stand, only: str) -> None:
    said = ran(own, only, lambda sid: session(own.home, sid, LOOKS, LOOKS, end(only.strip())))
    assert said == only and last_only(own) is None


def test_a_line_separator_in_a_report_loses_nothing(own: Stand) -> None:
    report = "WRONG: one.\u2028WRONG: two.\x85\nVERDICT: WRONG"
    assert ran(own, CLOSING, lambda sid: session(own.home, sid, end(report), NOTICE, end(CLOSING))).startswith(report)


def test_a_report_said_again_whole_is_kept_once(own: Stand) -> None:
    """Code counts the lines on a rule: one said twice would stand for a second paper."""
    again = f"The same as before.\n{REPORT}"
    assert ran(own, again, lambda sid: session(own.home, sid, end(REPORT), NOTICE, end(again))) == again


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
    own: Stand, write: Callable[[Stand, str], object]
) -> None:
    assert ran(own, CLOSING, lambda sid: write(own, sid)) == CLOSING
    assert last_only(own) == ["checker"]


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
    assert last_only(own) is None


def test_a_run_finished_after_its_coordinator_died_keeps_all_it_said(own: Stand) -> None:
    ran(own, CLOSING, lambda sid: session(own.home, sid, end(REPORT), NOTICE, end(CLOSING)))
    rec = own.rec
    rec.save(run={k: v for k, v in rec.state["run"].items() if k != "taken"})
    own.patch.setattr(agents, "launch", lambda *_a: pytest.fail("paid for again"))
    assert agents.run(rec, "checker", "Look.") == f"{REPORT}\n\n{CLOSING}"


# -- a whole request ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("closing", [CLOSING, RIGHT])
def test_the_worker_is_given_what_was_found_whatever_the_closing_line_says(own: Stand, closing: str) -> None:
    own.makes()
    own.does["checker"] = lambda: [REPORT, closing]
    own.go()
    assert "fix" in own.steps() and "WRONG: the date in the note" in own.given("fix")
    assert len(own.replies()) == 1


def test_a_check_of_a_fix_that_closes_right_after_wrong_is_wrong(own: Stand) -> None:
    own.makes()
    own.does["checker"] = lambda: REPORT
    own.does["confirm"] = lambda: ["The date is still not the one in the file.\n**VERDICT: WRONG**", RIGHT]
    own.go()
    assert "still not the one in the file" in own.given("fix 2") and len(own.replies()) == 1
