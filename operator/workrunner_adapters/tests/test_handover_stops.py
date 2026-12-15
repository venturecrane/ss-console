"""Row g as one line (the Captain, 12-14): any job the Operator did not finish goes to the workspace, whatever its
ending, but someone's stop or discard and a client's declined spend. Every value is invented."""

from __future__ import annotations

from typing import Any

import pytest

from workrunner_adapters import handover_stops

JOB = "01HJJJJJJJJJJJJJJJJJJJJJJJ"


class Seat:
    def __init__(self, answer: dict[str, Any] | Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.answer = answer if answer is not None else {"ok": True, "opened": True}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append({"op": op, **args})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.mark.parametrize(
    ("ending", "code"),
    [
        ("help_revise_no_such_number", "revise_no_such_number"),  # help_<stop>
        ("workrunner_help_revise_no_such_number", "revise_no_such_number"),  # the claim's held reason
        ("workrunner_workrunner_help_revise_no_such_number", "revise_no_such_number"),
        (" help_revise_no_such_number ", "revise_no_such_number"),
        ("workrunner_revise_delivered_file_missing", "revise_delivered_file_missing"),  # the live miss, 12-14
        ("revise_delivered_file_missing", "revise_delivered_file_missing"),  # a bare code
        ("could_not_question_unanswered", "question_unanswered"),  # <state>_<reason>
        ("stopped_none", "none"),
        ("needs_firm:which_set", "needs_firm"),  # <prefix>:<code>
        ("could_not_end:x_unclear", "could_not_end"),
        ("cost_limit:per_job_cap", "per_job_cap"),  # a cap names its setting
        ("upload: a send failed and its outcome is unknown", "upload"),
        ("crash_rc137", "crash_rc137"),
        ("workrunner_wall_clock", "wall_clock"),
    ],
)
def test_the_code_is_read_in_every_form_the_workspace_writes(ending, code) -> None:
    assert handover_stops.code_of(ending) == code


@pytest.mark.parametrize(
    "ending",
    [
        "workrunner_revise_delivered_file_missing",  # the live miss: no kind named it
        "help_a_stop_never_seen_before",
        "a_code_never_seen_before",
        "cost_limit:per_job_cap",  # a cap: run inside the firm's caps, escalated by the agents if hit
        "cost_limit:monthly_budget",
        "filing_send_unknown",  # a filing that may be on the matter: the agents check first
        "needs_firm:which_set",
        "help_walled_text",
        "help_runner_defect",
        "workrunner_wall_clock",
        "crash_rc137",
        "",
    ],
)
def test_any_job_the_operator_did_not_finish_hands_over(ending) -> None:
    """FALSIFIER: put a deny-list back and the live miss (``revise_delivered_file_missing``) waits for a person."""
    seat = Seat()
    goes, _code = handover_stops.decide(ending)
    assert goes
    assert handover_stops.route(seat, "revise_memo", JOB, ending).startswith("opened ")
    (call,) = seat.calls
    assert call["op"] == "handover_stop_open" and call["record"]["job_id"] == JOB


@pytest.mark.parametrize(
    ("ending", "code"),
    [
        ("stopped_stop_requested", "stop_requested"),  # a person stopped it
        ("workrunner_stopped_stop_requested", "stop_requested"),
        ("held_for_smd_discarded", "held_for_smd_discarded"),  # SMD discarded it
        ("held_for_smd", "held_for_smd"),  # the review hold a person configured
        ("workrunner_help_review_held", "review_held"),
        ("could_not_cost_declined", "cost_declined"),  # the client declined the spend
        ("workrunner_could_not_cost_declined", "cost_declined"),
        ("stopped_by_smd", "stopped_by_smd"),
    ],
)
def test_the_two_exceptions_are_never_handed_over(ending, code) -> None:
    """Someone told it to stop, or the client declined the spend: not "doesn't know what to do"."""
    seat = Seat()
    assert handover_stops.decide(ending) == (False, code)
    assert handover_stops.route(seat, "revise_memo", JOB, ending) == f"kept {code}"
    assert seat.calls == []


def test_a_code_that_is_not_a_plain_code_reaches_the_seat_as_unknown() -> None:
    seat = Seat()
    assert handover_stops.route(seat, "memo", JOB, "Not A Code") == "opened unknown"
    assert seat.calls[0]["record"]["stop_code"] == "unknown"


def test_the_general_kind_never_hands_over_again() -> None:
    seat = Seat()
    assert handover_stops.route(seat, "as_asked", JOB, "help_revise_no_such_number") == "kept general_kind"
    assert seat.calls == []


@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        ({"ok": True, "opened": False}, "kept not_admitted"),  # the seat's switch off, or its hand-over ended
        ({"ok": False, "error": "broker_unreachable"}, "kept seat_broker_unreachable"),
        (RuntimeError("no answer"), "kept seat_RuntimeError"),
    ],
)
def test_a_hand_over_the_seat_does_not_open_is_kept_so_smd_is_mailed(answer, kept) -> None:
    assert handover_stops.route(Seat(answer), "memo", JOB, "help_revise_no_such_number") == kept


def test_the_seats_copy_of_the_runners_states_is_the_runners_own() -> None:
    """The one parser lives on the seat, which ships without the runner: its states are held to the runner's here."""
    from workrunner.core import states
    from workspace_broker import handover

    assert set(handover.RUNNER_STATES) == set(states.STATES)
    assert list(handover.RUNNER_STATES) == sorted(handover.RUNNER_STATES, key=len, reverse=True)
    assert handover_stops.code_of is handover.code_of
