"""Row g as one rule that fails closed (12-14): an ending is parsed by its structure and its code read against the
runner's own tables; only a stop a kind declares, with nothing filed, is offered to the seat. Every value is
invented."""

from __future__ import annotations

import json
from typing import Any

import pytest

from document_deliverables.runs.core import states
from document_deliverables.support import handover_stops
from workspace_broker import stop_owners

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


def test_every_code_the_runner_declares_is_classified_and_none_hands_over() -> None:
    """FALSIFIER: add a code to states.REASON_CODES or RUNNER_STOP_CODES and this fails until it has a class, so a
    new runner code can never slip into the hand-over unclassified."""
    declared = set(states.REASON_CODES) | set(states.RUNNER_STOP_CODES)
    assert declared == set(handover_stops.RUNNER_CLASSES)
    assert handover_stops.KIND_STOP not in set(handover_stops.RUNNER_CLASSES.values())
    assert not declared & (stop_owners.WORKSPACE_STOPS | stop_owners.SMD_STOPS)


@pytest.mark.parametrize(
    ("kind", "ending", "code"),
    [
        ("revise_mediation_brief", "help_revise_no_such_number", "revise_no_such_number"),
        ("demand_letter", "help_placeholder_in_paper", "placeholder_in_paper"),  # another lane's content failure
        ("revise_memo", "help_revise_not_pinned", "revise_not_pinned"),
        ("medical_chronology", "help_records_unreadable", "records_unreadable"),
    ],
)
def test_a_content_failure_of_the_kind_asks_the_seat_with_its_code_and_job(tmp_path, kind, ending, code) -> None:
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, kind, JOB, ending) == f"opened {code}"
    (call,) = seat.calls
    assert call == {"op": "handover_stop_open", "record": {"job_id": JOB, "kind": kind, "stop_code": code}}


@pytest.mark.parametrize(
    ("ending", "klass"),
    [
        ("cost_limit:per_job_cap", "cost"),
        ("cost_limit:monthly_budget", "cost"),
        ("could_not_cost_declined", "cost"),
        ("help_presumed_spend_at_cap", "cost"),
        ("could_not_not_approved", "approval"),
        ("could_not_approval_expired", "approval"),
        ("stopped_stop_requested", "person_stop"),
        ("could_not_end:x_unclear", "row_state"),
        ("could_not_release:read_timed_out", "row_state"),
        ("filing_send_unknown", "filing"),
        ("filing_record_predates", "filing"),
        ("upload: a send failed and its outcome is unknown; a person reads the folder", "filing"),
        ("deliver_unproven_filing", "filing"),
        ("stop_not_found", "filing"),
        ("help_effect_unknown", "filing"),
        ("no_space", "machinery"),
        ("envelope_mismatch", "machinery"),
        ("help_runner_defect", "machinery"),
        ("help_kind_defect", "machinery"),
        ("help_check_failed", "machinery"),
        ("kind_refused_inputs:negotiation_offers", "machinery"),
        ("could_not_question_unanswered", "firm_question"),
        ("needs_firm:which_set", "firm_question"),
        ("needs_smd:workrunner_plan", "smd_wait"),
        ("help_a_stop_no_kind_declares", "unknown"),
        ("help_revise_form_by_hand", "smd_stop"),
        ("help_not_an_attorney", "smd_stop"),
        ("help_walled_text", "smd_stop"),
        ("help_facts_unread", "smd_stop"),
        ("held_for_smd", "unknown"),
        ("held_for_smd_discarded", "unknown"),
        ("failed_no_verdict", "unknown"),
        ("inputs_not_pulled", "unknown"),
        ("", "unknown"),
    ],
)
def test_everything_but_a_kinds_own_stop_stays_smds(tmp_path, ending, klass) -> None:
    """The review's findings and their classes: each is SMD's, and the seat is never asked."""
    assert handover_stops.classify(ending)[0] == klass
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, "memo", JOB, ending) == f"kept {klass}"
    assert seat.calls == []


def test_a_job_that_filed_stays_smds(tmp_path) -> None:
    seat = Seat()
    (tmp_path / "filed.json").write_text(json.dumps({"a": {"file_id": "F-1"}}))
    assert handover_stops.route(seat, tmp_path, "memo", JOB, "help_revise_no_such_number") == "kept filed"
    (tmp_path / "filed.json").write_text("{not json")
    assert handover_stops.route(seat, tmp_path, "memo", JOB, "help_revise_no_such_number") == "kept filed"
    assert seat.calls == []


def test_the_general_kind_never_hands_over_again(tmp_path) -> None:
    seat = Seat()
    assert handover_stops.route(seat, tmp_path, "as_asked", JOB, "help_revise_no_such_number") == "kept general_kind"
    assert seat.calls == []


@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        ({"ok": True, "opened": False}, "kept not_admitted"),  # the seat's never-list, or the switch off
        ({"ok": False, "error": "broker_unreachable"}, "kept seat_broker_unreachable"),
        (RuntimeError("no answer"), "kept seat_RuntimeError"),
    ],
)
def test_a_hand_over_the_seat_does_not_open_is_kept_so_smd_is_mailed(tmp_path, answer, kept) -> None:
    assert handover_stops.route(Seat(answer), tmp_path, "memo", JOB, "help_revise_no_such_number") == kept
