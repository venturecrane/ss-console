"""The request control's waiting requests on the hourly list (bin/lib/work_health_control.py). Invented values."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bin.lib import work_health as wh
from bin.lib.work_health_control import control_items

NOW = datetime(2026, 11, 19, 18, 0, tzinfo=timezone.utc)
SEAT, ONE = "pilot-example", "01HINVENTEDREQAAAAAAAAAAAA"


def _said(state: str, code: str, age_s: float = 5.0) -> dict:
    since = (NOW - timedelta(hours=2)).timestamp()
    return {"control": {"age_s": age_s, "requests": [{"id": ONE, "state": state, "codes": [code], "since": since}]}}


def test_each_waiting_request_is_one_line_naming_its_state_and_code() -> None:
    for state, code, kind in (
        ("stuck", "WORK_S", "job_stuck"),
        ("with_workspace", "unstated_word", "job_held"),
        ("closed", "nothing_asked", "job_held"),
    ):
        (one,) = control_items(SEAT, _said(state, code), NOW)
        assert (one.kind, one.job, one.onset) == (kind, ONE, NOW - timedelta(hours=2))
        assert ONE in one.what and code in one.what


def test_a_seat_the_control_never_ran_on_has_no_line() -> None:
    assert control_items(SEAT, None, NOW) == control_items(SEAT, {"owed": [], "owed_jobs": []}, NOW) == []


def test_one_smd_closed_drops_off_and_a_stopped_loop_and_an_unread_answer_are_said() -> None:
    assert control_items(SEAT, _said("stuck", "WORK_S"), NOW, {(SEAT, ONE)}) == []
    assert "last ran 1h" in control_items(SEAT, _said("stuck", "WORK_S", 3600.0), NOW, {(SEAT, ONE)})[0].what
    assert "Could not read" in control_items(SEAT, {"control": {"unreadable": True}}, NOW)[0].what


def test_an_email_the_control_answers_for_is_not_also_an_unanswered_request() -> None:
    def row(**md: str) -> dict:
        ts = (NOW - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
        md = {"trust_class": "internal", "vendor_message_id": "m-1", **md}
        return {"id": "r", "ts": ts, "action_type": "INBOUND_RECEIVED", "metadata": md}

    cfg = wh.load_config()
    assert wh.request_items(SEAT, [row()], cfg, NOW)
    assert not wh.request_items(SEAT, [row(surface="control")], cfg, NOW)
