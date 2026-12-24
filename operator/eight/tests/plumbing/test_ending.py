"""How a request ends: the words that cannot go, the endings with no reply, the row given back, a run's own block."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import REPLY, SAVES, cost, ready_made, reply, save
from eight.tests.plumbing import fake_seat as fake
from eight.tests.plumbing.fake_seat import BEFORE, ROW, killed_everywhere
from eight.tests.plumbing.test_reply import Case, case, during, quick  # noqa: F401 - the fixtures are used by name
from workspace_broker import handover_chron


# -- the reply and the endings -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("", "refused:empty_message"),
        ("Report.txt for 123-45-6789", "refused:ssn_in_message"),
        ("It is saved.", "refused:reply_misses_file:1"),
    ],
)
def test_a_reply_that_cannot_go_is_refused_before_anything_is_saved(case: Case, message: str, code: str) -> None:
    given = json.loads(case.new().result.read_text())
    case.hand_back("new_document", message, *given["files"])
    assert case.finish() == code and case.saves() == 0


def test_a_reply_not_sent_is_never_called_delivered(case: Case) -> None:
    case.seat.reply_outcomes = ["failed"]
    assert case.finish() == "not_yet:reply_failed" and not (case.home / reply.DONE).exists()
    assert case.finish() == "delivered" and len(case.seat.replies) == 1


def test_a_reply_the_seat_will_not_send_goes_to_smd_and_is_not_asked_for_again(case: Case) -> None:
    case.seat.reply_outcomes = ["refused"]
    assert case.finish() == "for_smd:reply_refused:ended" == case.finish() and not case.seat.replies


def test_a_file_gone_before_the_reply_goes_to_smd(case: Case) -> None:
    during(case.new(), "send_file", lambda: case.seat.fail(BEFORE, "unproven_on_matter", "handover_deliver"))
    assert case.finish() == "for_smd:unproven_on_matter:ended" and not case.seat.replies


def test_nothing_ends_quietly_once_a_file_was_saved(case: Case) -> None:
    during(case.new(), "send_file", lambda: case.seat.unreachable(99))
    assert case.finish().startswith("not_yet")
    case.seat.faults.clear()
    assert reply.end_quietly(case.seat, case.home, "nothing_asked") == "refused:files_already_saved"


def test_a_quiet_ending_the_seat_refuses_can_still_be_answered(case: Case) -> None:
    case.seat.quiet_refusal = "nothing_asked_refused"
    end = reply.end_quietly(case.seat, case.home, "nothing_asked")
    assert end == "refused:nothing_asked_refused" and not (case.home / REPLY).exists()
    assert case.finish() == "delivered"


def test_back_to_smd(case: Case) -> None:
    assert (
        reply.end(case.seat, case.home, "work_not_finished") == "ended" == reply.end(case.seat, case.home, "cost_limit")
    )
    assert case.finish() == "for_smd:work_not_finished:ended" and not case.seat.replies


def test_a_request_already_delivered_is_not_ended(case: Case) -> None:
    case.finish()
    (case.home / reply.DONE).unlink()
    assert reply.end(case.seat, case.home, "work_not_finished") == "already_delivered" == case.finish()
    assert (case.home / reply.DONE).exists() and len(case.seat.replies) == 1


def test_giving_back_a_request_that_closed_on_our_own_reply_still_sends_that_reply(case: Case) -> None:
    """The seat closed the row and the send failed: calling it done here would leave the client with no reply."""
    case.new().seat.reply_outcomes = ["failed", "failed"]
    assert case.finish() == "not_yet:reply_failed" == reply.end(case.seat, case.home, "work_not_finished")
    assert not (case.home / reply.DONE).exists() and not case.seat.replies
    assert reply.end(case.seat, case.home, "work_not_finished") == "already_delivered" and len(case.seat.replies) == 1


@pytest.mark.parametrize("left", ["finish", "finish-cut-1", "restage.json"])
def test_a_request_the_old_code_began_is_never_touched(case: Case, left: str) -> None:
    (case.new().home / left).mkdir()
    before = len(case.seat.calls)
    assert case.finish() == "elsewhere:begun_by_the_old_code" and len(case.seat.calls) == before


# -- back to SMD by itself ---------------------------------------------------------------------------------------------


def lost(case: Case) -> Case:
    """Work that can only go to SMD: the record of what was saved cannot be read."""
    save.keep(case.new().home / SAVES / "file-1.json", {"key": "1"})
    save.keep(case.home / save.PLAN, b"{")
    return case


def test_what_cannot_be_finished_here_is_given_back_before_the_caller_is_told(case: Case) -> None:
    assert lost(case).finish() == "for_smd:record_unreadable:ended"
    assert case.seat.rows[ROW]["taker"] == "smd" and case.seat.rows[ROW]["refusal_code"] == "work_not_finished"


def test_a_give_back_the_seat_did_not_take_is_asked_again_and_nothing_else_is(case: Case) -> None:
    lost(case).seat.fail(BEFORE, "seat_unreachable", "handover_end")
    assert case.finish() == "not_yet:seat_unreachable" and case.seat.rows[ROW]["taker"] == "workspace"
    (case.home / save.PLAN).unlink()
    (case.home / SAVES / "file-1.json").unlink()  # it could be finished now, and SMD may have been told already
    assert case.finish() == "for_smd:record_unreadable:ended" and case.seat.rows[ROW]["taker"] == "smd"
    assert not case.seat.replies and not case.saves()


def test_a_give_back_whose_page_did_not_land_is_asked_for_until_it_does(case: Case) -> None:
    """The seat then answers that nothing ended, and the row is still the workspace's."""
    lost(case).seat.lost_pages = 2
    assert case.finish() == "not_yet:end_not_landed" == reply.end(case.seat, case.home, "work_not_finished")
    assert case.seat.rows[ROW]["taker"] == "workspace"
    assert case.finish() == "for_smd:record_unreadable:ended" and case.seat.rows[ROW]["taker"] == "smd"


def test_a_row_that_had_gone_back_already_is_not_asked_about_for_ever(case: Case) -> None:
    lost(case)
    during(case, "answer_thread", lambda: case.seat.rows[ROW].update(taker="smd"))
    assert case.finish() == "for_smd:record_unreadable:ended"


@pytest.mark.parametrize("ending", ["finish", "end"])
def test_a_request_closed_by_somebody_else_leaves_its_home_to_be_swept(case: Case, ending: str) -> None:
    case.new().seat.rows[ROW]["closed"] = True
    said = case.finish() if ending == "finish" else reply.end(case.seat, case.home, "work_not_finished")
    assert said == "already_delivered" and (case.home / reply.SWEEP).exists() and (case.home / reply.DONE).exists()
    assert case.finish() == "already_delivered" and case.saves() == 0


def test_a_death_while_giving_it_back_still_gives_it_back(tmp_path: Path) -> None:
    def make() -> Case:
        return lost(Case(tmp_path / str(len(list(tmp_path.iterdir())))))

    def check_(c: Case) -> None:
        assert c.finish() == "for_smd:record_unreadable:ended" and c.seat.rows[ROW]["taker"] == "smd"

    assert killed_everywhere(make, Case.finish, lambda c: c.seat, check_, 3) >= 4


def test_the_seat_refusing_to_stage_saves_nothing(case: Case) -> None:
    case.new().seat.fail(BEFORE, "invented_refusal", "handover_stage")
    assert case.finish() == "for_smd:invented_refusal:ended" and case.saves() == 0


# -- a ready-made run's block for the record ---------------------------------------------------------------------------

BLOCK = fake._block_name()


def needing(case: Case, **entry: Any) -> Case:
    """A request whose lane is one the seat wants a block on."""
    case.new().seat.rows[ROW]["envelope"]["lane"] = handover_chron.LANE
    case.settings = {
        "ready_made": [{"name": "r", "record": BLOCK, "record_for": {"envelope.lane": [handover_chron.LANE]}, **entry}]
    }
    return case


@pytest.mark.parametrize("held", [None, {}, {BLOCK: {}}, {BLOCK: "words"}])
def test_a_block_the_seat_needs_is_missed_before_a_file_is_saved(case: Case, held: Any) -> None:
    if held is not None:
        save.keep(needing(case).home / ready_made.PASSED, held)
    assert needing(case).finish() == "for_smd:record_block_missing:ended" and case.saves() == 0


def test_a_block_the_seat_would_drop_is_told_before_a_file_is_saved(case: Case) -> None:
    save.keep(needing(case).home / ready_made.PASSED, {BLOCK: {"a": 1}, "other": {}})
    assert case.finish() == "for_smd:record_block_unknown:ended" and case.saves() == 0


def test_a_run_whose_settings_do_not_say_when_its_block_is_needed_saves_nothing(case: Case) -> None:
    needing(case).settings["ready_made"][0].pop("record_for")
    assert case.finish() == "for_smd:record_block_unknown:ended" and case.saves() == 0


def test_every_firms_settings_name_the_seats_own_block_and_when_it_is_needed() -> None:
    """The seat drops a block by any other name unsaid and refuses once the files are saved, so it is caught here."""
    spaces = json.loads((cost.OPERATOR / "ops-machine/workspaces.json").read_text())["workspaces"].values()
    runs = [e for w in spaces for e in (w.get("eight") or {}).get("ready_made") or [] if "record" in e]
    assert [e["name"] for e in runs if e["record"] != BLOCK or "record_for" not in e] == []


def test_a_block_goes_with_the_record_and_an_answer_needs_none(case: Case) -> None:
    needing(case).answers()
    assert case.finish() == "delivered"
    other = needing(Case(case.root.parent / "second"))
    save.keep(other.home / ready_made.PASSED, {BLOCK: {"covered": {"covered": []}}})
    assert other.finish() == "delivered" and BLOCK in other.seat.deliveries[ROW]


def test_two_runs_never_finish_at_once(case: Case) -> None:
    codes: list[str] = []
    during(case.new(), "send_file", lambda: codes.append(case.finish()))
    assert case.finish() == "delivered" and codes == ["not_yet:another_run"]


def test_preferences_are_kept_after_the_reply_and_never_change_it(case: Case) -> None:
    said = "Always put the date at the top right of every page."
    case.hand_back("answer", "Yes.", preferences=[{"quote": said, "kind": "k"}, {"quote": "short", "kind": "k"}, 7])
    case.seat.fail(BEFORE, "seat_unreachable", "handover_prefer")
    assert case.finish() == "delivered" and not case.seat.preferences
    assert case.finish() == "already_delivered"
    assert case.seat.preferences == [{"quote": said, "kind": "k", "signer": fake.SIGNER, "about": "wording"}]
    assert (case.home / SAVES / "lock").exists() and (case.home / ".DELIVERED").exists()
