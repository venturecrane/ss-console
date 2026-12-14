"""Row g as one rule (12-14): a held ending of a job the workspace ran asks the seat to hand the request over,
unless it filed something, is not a hold of the work, or is the general kind's own. Every value is invented."""

from __future__ import annotations

import json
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
    ("kind", "ending", "code"),
    [
        ("revise_mediation_brief", "help_revise_no_such_number", "revise_no_such_number"),
        ("demand_letter", "failed_no_verdict", "no_verdict"),
        ("matter_documents", "kind_refused_inputs:matter_documents", "kind_refused_inputs"),
        ("memo", "inputs_not_pulled", "inputs_not_pulled"),
    ],
)
def test_a_held_ending_of_any_lane_asks_the_seat_with_its_code_and_job(tmp_path, kind, ending, code) -> None:
    """FALSIFIER: require a per-kind declaration again and every one of these is mailed to SMD."""
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, kind, JOB, ending) == f"opened {code}"
    (call,) = seat.calls
    assert call == {"op": "handover_stop_open", "record": {"job_id": JOB, "kind": kind, "stop_code": code}}


def test_a_job_that_filed_stays_smds(tmp_path) -> None:
    (tmp_path / "filed.json").write_text(json.dumps({"a": {"file_id": "F-1"}}))
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, "memo", JOB, "help_rule_unmet") == "kept filed"
    (tmp_path / "filed.json").write_text("{not json")
    assert handover_stops.route(seat, tmp_path, "memo", JOB, "help_rule_unmet") == "kept filed"
    assert seat.calls == []


def test_an_empty_receipt_file_is_nothing_filed(tmp_path) -> None:
    (tmp_path / "filed.json").write_text("{}")
    assert handover_stops.route(Seat(), tmp_path, "memo", JOB, "help_rule_unmet") == "opened rule_unmet"


@pytest.mark.parametrize(
    "ending",
    [
        "deliver_refused",
        "stop_not_found",
        "finisher_partial",
        "workrunner_deliver_x",
        "delivered",
        "finish_in_progress",
    ],
)
def test_an_ending_that_may_have_filed_stays_smds(tmp_path, ending) -> None:
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, "memo", JOB, ending) == "kept filed"
    assert seat.calls == []


@pytest.mark.parametrize(
    "ending",
    ["needs_firm:which_set", "asked_firm:x", "needs_smd:workrunner_plan", "seat_unreachable:x", "cancelled_by_smd"],
)
def test_an_ending_that_is_not_a_hold_of_the_work_is_never_asked(tmp_path, ending) -> None:
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, "memo", JOB, ending) == "kept not_held"
    assert seat.calls == []


def test_the_general_kind_never_hands_over_again(tmp_path) -> None:
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, "as_asked", JOB, "help_work_failed") == "kept general_kind"
    assert seat.calls == []


@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        ({"ok": True, "opened": False}, "kept not_admitted"),  # an ask only SMD decides, or the switch off
        ({"ok": False, "error": "broker_unreachable"}, "kept seat_broker_unreachable"),
        (RuntimeError("no answer"), "kept seat_RuntimeError"),
    ],
)
def test_a_hand_over_the_seat_does_not_open_is_kept_so_smd_is_mailed(tmp_path, answer, kept) -> None:
    assert handover_stops.route(Seat(answer), tmp_path, "memo", JOB, "help_allowance_spent") == kept
