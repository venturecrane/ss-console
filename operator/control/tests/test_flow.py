"""The skeleton end to end on invented work and saved answers: every ending, and every bound that leads to one."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from control import checklist as cl
from control import checklist_run as cr
from control import flow
from control.asking import GRACE_S
from control.state import State, may_file
from control.tests.parts import LIMIT, WORDS, World, both, judges, listed, prop, record, said, second, verdict

INK = prop("ink_not_grey", "grey_ink")
READ = prop("ledger_reads_true", "reads", check=cl.REASONING, worth=9)
PLANTED = replace(READ, plants=True)
ASK = f"ask-{READ.id}"
FORM, FINISHED = (p.id for p in judges())
BROKEN = [said(READ.id, "one"), said(READ.id, "two", "broken", quote="blue  ledger")]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "row"


def outcomes(w: World) -> dict[tuple[str, str], str]:
    return {(p["property"], p["item"]): p["outcome"] for p in w.outcome()["properties"]}


# -- ready, and the gate --


def test_all_pass_is_ready_for_these_files_and_this_reply_only(home: Path) -> None:
    w = World(home, INK, READ, answers=(both(READ.id), verdict(1)))
    assert w.tick() == flow.Ending("ready")
    sha, reply = hashlib.sha256(b"blue").hexdigest(), hashlib.sha256(b"It is filed.").hexdigest()
    assert may_file(home, [sha], reply)
    assert not may_file(home, [sha], sha) and not may_file(home, [reply], reply) and not may_file(home, [], reply)
    assert (w.outcome()["ending"], set(outcomes(w).values())) == ("ready", {"pass"})
    before = w.ready.stat().st_mtime_ns
    assert w.tick().ending == "ready" and w.ready.stat().st_mtime_ns == before  # nothing was cleared or run again


def test_ready_is_withdrawn_when_the_work_changes(home: Path) -> None:
    w = World(home, INK, answers=(verdict(1),))
    assert w.tick().ending == "ready"
    w.work("grey")
    assert w.tick().ending == "send_back" and not w.ready.exists()


def test_a_new_reply_alone_runs_only_the_rows_about_a_reply(home: Path) -> None:
    w = World(home, INK, prop("reply_is_so", "no_input", reply=True, not_verified_when=("nothing_to_read",)))
    w.parts = replace(w.parts, supervisor=None)
    w.work("grey")
    assert w.tick(reply_only=True, allow_unbuilt=True).ending == "ready"
    assert set(outcomes(w)) == {("reply_is_so", "")}


# -- back to the lead --


def test_the_same_finding_goes_back_twice_then_holds(home: Path) -> None:
    w = World(home, INK, READ)  # no saved answer: no reader is asked while a code row fails
    for text, ending in (("grey 1", "send_back"), ("grey 2", "send_back"), ("grey 3", "hold")):
        w.work(text)
        got = w.tick()
        assert (got.ending, got.findings[0]["quote"]) == (ending, "grey")
        assert w.tick() == got  # the same attempt, asked again, is not another round
    row = w.outcome()["properties"][0]
    assert (got.code, row["outcome"], row["round"]) == (cr.PROPERTY_NOT_MET, "hold", 3)
    assert row["evidence"] == "control/quotes.txt#1"
    assert not w.ready.exists() and w.reasoner.missing == []


def test_what_comes_back_unchanged_ends_at_once(home: Path) -> None:
    w = World(home, INK)
    w.work("grey")
    assert w.tick().ending == "send_back"
    w.work("grey")
    got = w.tick()
    assert (got.ending, got.code, got.why) == ("hold", cr.PROPERTY_NOT_MET, "unchanged")
    assert outcomes(w) == {(INK.id, ""): "hold"}


def test_rounds_are_counted_per_item_and_a_request_goes_back_four_times_at_most(home: Path) -> None:
    w = World(home, prop("ink_not_grey", "each_shade"))
    for text in ("grey 1", "grey 2", "ash 1", "ash 2"):
        w.work(text)
        assert w.tick().ending == "send_back"
    w.work("fawn")
    assert (w.tick().ending, w.tick().code) == ("hold", flow.SEND_BACKS_SPENT)


def test_a_correction_starts_the_rounds_afresh(home: Path) -> None:
    w = World(home, INK)
    for n in range(3):
        w.work(f"grey {n}")
        got = w.tick()
    assert got.ending == "hold"
    State(home).reopen()
    w.work("grey 4")
    assert w.tick().ending == "send_back"


def test_what_moved_in_the_world_is_never_counted_against_the_work(home: Path) -> None:
    w = World(home, prop("ink_not_grey", "grey_ink", when=cl.FIRST))
    for _ in range(6):
        w.work("grey")
        assert w.tick().ending == "send_back"


def test_the_next_attempt_is_shown_what_it_answers_and_the_files_as_they_were(home: Path) -> None:
    w = World(home, INK, prop("shows_what_was_sent", "sees_sent"), answers=(verdict(1),))
    w.work("grey")
    w.tick()
    w.work("blue again")
    assert w.tick().ending == "ready"
    assert not State(home).sent.exists()


def test_a_row_that_holds_holds_at_once_under_its_own_id(home: Path) -> None:
    w = World(home, prop("ink_not_grey", "grey_ink", on_fail=cl.HOLD))
    w.work("grey")
    assert (w.tick().ending, w.tick().code) == ("hold", "ink_not_grey")


# -- what a reader says --

SHORT = [said(READ.id, "one")]
INVENTED = [said(READ.id, "one"), said(READ.id, "two", "broken", quote="signed on a Friday")]
UNQUOTED = [said(READ.id, "one"), said(READ.id, "two", "broken")]


@pytest.mark.parametrize("bad", [SHORT, INVENTED, UNQUOTED])
def test_an_answer_not_in_form_is_asked_once_more_then_holds(home: Path, bad: list[dict[str, str]]) -> None:
    w = World(home, READ, answers=(record(ASK, bad), both(READ.id), verdict(1)))
    assert w.tick().ending == "ready"
    w = World(home.parent / "two", READ, answers=(record(ASK, bad),))
    assert (w.tick().ending, w.tick().code) == ("hold", FORM)
    assert w.reasoner._asked == {ASK: 2}


def test_a_broken_answer_stands_only_when_the_other_model_bears_it_out(home: Path) -> None:
    again = second(READ.id, "two")
    w = World(home, READ, answers=(record(ASK, BROKEN), record(again, BROKEN[1:])))
    got = w.tick()
    assert (got.ending, got.findings[0]["item"], got.findings[0]["place"]) == ("send_back", "two", "P1")
    w = World(
        home.parent / "two", READ, answers=(record(ASK, BROKEN), record(again, [said(READ.id, "two")]), verdict(1))
    )
    assert w.tick().ending == "ready"


def kept(quote: str) -> dict[str, Any]:
    return {"finding": cr.finding_id(READ.id, "two"), "because": {"source": "file", "ref": "P1", "quote": quote}}


@pytest.mark.parametrize(
    ("quote", "tie", "ending"),
    [(WORDS, "met", "ready"), (WORDS, "broken", "send_back"), ("no such words", "met", "send_back")],
)
def test_a_finding_the_lead_answers_is_settled_by_one_more_read(home: Path, quote: str, tie: str, ending: str) -> None:
    settled = record(f"tie-{READ.id}-two", [said(READ.id, "two", tie, quote="blue" if tie == "broken" else "")])
    asked = (record(ASK, BROKEN), record(second(READ.id, "two"), BROKEN[1:]), settled, verdict(1))
    w = World(home, READ, answers=asked)
    assert w.tick().ending == "send_back"
    w.work("blue", kept(quote))  # the same bytes, answered: not ended as unchanged
    assert w.tick().ending == ending


def test_a_missed_planted_error_voids_what_that_read_said(home: Path) -> None:
    other = second(READ.id, "one", "two")
    asked = (
        record(ASK, BROKEN),
        both(READ.id, "planted-1"),
        both(READ.id, other),
        both(READ.id, "planted-2"),
        verdict(1),
    )
    w = World(home, PLANTED, answers=asked, misses=1)
    assert w.tick().ending == "ready"  # the finding was void, and the second read stands
    w = World(home.parent / "two", PLANTED, answers=asked, misses=2)
    assert w.tick().ending == "ready"
    assert outcomes(w) == {(READ.id, "one"): "not_verified", (READ.id, "two"): "not_verified"}


def test_a_planted_row_is_never_read_without_its_plants(home: Path) -> None:
    w = World(home, PLANTED, answers=(both(READ.id), verdict(1)))
    w.parts = replace(w.parts, plants=None)
    assert (w.tick().ending, w.tick().why) == ("waiting", "not_built:plants")


# -- money --


def test_what_the_money_does_not_cover_is_not_verified_the_least_worth_first(home: Path) -> None:
    less = replace(READ, id="ledger_reads_well", worth=1)
    w = World(home, less, READ, answers=(both(READ.id), verdict(1)))
    w.limits = replace(w.limits, checklist_usd=0.15)
    assert w.tick().ending == "ready"
    assert outcomes(w)[(less.id, "")] == "not_verified" and outcomes(w)[(READ.id, "one")] == "pass"
    assert w.reasoner._asked == {ASK: 1, "read-1": 1}


def test_no_money_at_all_holds_nothing(home: Path) -> None:
    w = World(home, READ, answers=(verdict(1),))
    w.limits = replace(w.limits, checklist_usd=0.0)
    assert w.tick().ending == "ready"


# -- waiting --


def test_a_reader_that_cannot_be_had_waits_then_holds_at_the_bound(home: Path) -> None:
    w = World(home, READ, answers=(record(ASK, [], "unreached"),))
    assert w.tick() == flow.Ending("waiting", why="unreached")
    w.clock.advance(flow.UNAVAILABLE_S - 1)
    assert w.tick().ending == "waiting"
    w.clock.advance(1)
    assert (w.tick().code, w.outcome()["ending"], w.outcome()["code"]) == (FINISHED, "hold", FINISHED)
    assert json.loads((home / "control" / "waits.json").read_text(encoding="utf-8"))["checklist"]["tries"] == 3


def test_something_new_answered_starts_the_wait_afresh(home: Path) -> None:
    late = replace(READ, id="ledger_reads_well")
    lost = record(f"ask-{late.id}", [], "unreached")
    w = World(home, READ, late, answers=(record(ASK, [], "unreached"), both(READ.id), lost))
    w.tick()
    w.clock.advance(flow.UNAVAILABLE_S)
    assert w.tick().ending == "waiting"  # one was answered on this tick
    w.clock.advance(flow.UNAVAILABLE_S)
    assert w.tick().ending == "hold"


def test_a_reader_at_work_is_waited_for_and_a_silent_one_given_up(home: Path) -> None:
    w = World(home, READ, answers=(record(ASK, both(READ.id).answered.answers, takes_s=30), verdict(1)))
    assert w.tick() == flow.Ending("waiting", why="reading")
    w.clock.advance(30)
    assert w.tick().ending == "ready"

    w = World(home.parent / "two", READ, answers=(both(READ.id),))
    w.reasoner.result = lambda handle: None  # type: ignore[method-assign]
    assert w.tick().why == "reading"
    w.clock.advance(LIMIT.wall_s + GRACE_S + 1)
    assert w.tick().why == "no_answer"


def test_the_supervisors_wait_is_not_cleared_by_the_checklist_passing(home: Path) -> None:
    w = World(home, INK, answers=(record("read-1", [], "unreached"),))
    for _ in range(4):
        assert w.tick().ending == "waiting"
        w.clock.advance(flow.UNAVAILABLE_S / 4)
    assert (w.tick().ending, w.tick().code) == ("hold", flow.SUPERVISOR_UNFINISHED)


@pytest.mark.parametrize("runs", ["silent", "crashes", "no_input", "not_there", "control.no_such_part:any"])
def test_a_row_that_did_not_do_its_part_never_passes(home: Path, runs: str) -> None:
    w = World(home, prop("ink_not_grey", runs))
    first = w.tick()
    assert first.ending == "waiting" and "client" not in first.why
    w.clock.advance(flow.UNAVAILABLE_S)
    assert (w.tick().ending, w.ready.exists()) == ("hold", False)


# -- the Supervisor --


def finding(mark: str = flow.WRONG, name: str = "tuesday") -> dict[str, Any]:
    return {"id": name, "mark": mark, "property": flow.OPEN, "quote": "Tuesday", "why": "never a Tuesday"}


def test_what_the_supervisor_finds_wrong_goes_back_twice_then_holds(home: Path) -> None:
    w = World(home, INK, answers=tuple(verdict(n, finding()) for n in (1, 2, 3)))
    for text, ending in (("a", "send_back"), ("b", "send_back"), ("c", "hold")):
        w.work(text)
        assert w.tick().ending == w.tick().ending == ending
    assert w.tick().code == flow.SUPERVISOR_NOT_ACCEPTED
    assert w.reasoner._asked == {"read-1": 1, "read-2": 1, "read-3": 1}
    row = w.outcome()["properties"][-1]
    assert (row["property"], row["by"], row["round"]) == (flow.OPEN, "supervisor", 3)


def test_the_supervisor_reads_on_while_what_was_wrong_is_mended(home: Path) -> None:
    w = World(home, INK, answers=(verdict(1, finding(name="a")), verdict(2, finding(name="b")), verdict(3)))
    for text, ending in (("a", "send_back"), ("b", "send_back"), ("c", "ready")):
        w.work(text)
        assert w.tick().ending == ending


def test_a_judgment_stops_nothing_and_is_kept_in_the_outcome(home: Path) -> None:
    w = World(home, INK, answers=(verdict(1, finding(flow.JUDGMENT)),))
    assert w.tick() == flow.Ending("ready")
    assert outcomes(w)[(flow.OPEN, "")] == "judgment"


# -- the shipped list --


def test_an_input_that_does_not_exist_is_not_verified_and_does_not_stop_the_work(home: Path) -> None:
    w = World(home, prop("ink_not_grey", "no_input", not_verified_when=("nothing_to_read",)), answers=(verdict(1),))
    assert w.tick().ending == "ready"
    assert outcomes(w) == {("ink_not_grey", ""): "not_verified"}


def test_the_shipped_list_runs_through_unbuilt_but_nothing_can_be_filed_on_it(home: Path) -> None:
    shipped = [replace(p, runs="control.no_such_part:any") for p in cl.load().properties if p.when != cl.READING]
    w = World(home)
    parts = flow.Parts(listed(*shipped))
    assert w.tick(parts=parts).ending == "waiting"
    assert w.tick(parts=parts, allow_unbuilt=True).ending == "ready"
    assert not may_file(home, w.outcome()["sha256"], w.outcome()["reply_sha256"])
    ran = {(p.id, "") for p in shipped if p.list == cl.DOCUMENT and p.when != cl.ACTED}
    assert outcomes(w) == dict.fromkeys(ran, "not_verified")
