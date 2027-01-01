"""The hourly triage under a pause, beside what test_work_health_paused_triage.py reads: the seat's own queued task, a
request two readings list, the Captain's reminder, and the first hour after the resume. Every value is invented."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from bin.lib import work_health as wh
from bin.lib import work_health_owed as owed_wh
from bin.lib import work_health_paused as paused_wh
from bin.lib import work_health_waiting as waiting
from bin.lib import work_health_workspace_eight as eight

NOW = datetime(2031, 3, 4, 18, 0, tzinfo=timezone.utc)
CFG, SEAT, ROW = wh.load_config(), "pilot-example", "01" + "E" * 24
WS = {"app": "ops-example", "slug": "example", "seat": SEAT}
SAYS = "paused, waiting on resume"
STOPPED = {"sticky_stop_level": "HARD_STOP"}


def _task(state: str, hours: int, **md: Any) -> dict[str, Any]:
    at = (NOW - timedelta(hours=hours)).isoformat()
    return {"ts": at, "action_type": f"NEGOTIATION_TASK_{state}", "metadata": {"task_id": ROW, **md}}


def _requests(how: str, minutes: int, paused: bool) -> list[wh.Item]:
    listed = eight.parse(f"EIGHT {ROW} finish {minutes * 60} {how} -\nEIGHTLISTED\n")
    return eight.items(WS, {"read_at": NOW.isoformat(), "eight": listed}, NOW, paused)


def test_a_scheduled_slot_that_waits_is_not_called_a_hung_runner() -> None:
    (was,) = wh.task_items(SEAT, [_task("SUBMITTED", 30)], CFG, NOW)
    assert was.kind == "job_stuck"
    assert paused_wh.tasks([was], {"sticky_stop_level": "OK"}, CFG, NOW) == [was]
    (it,) = paused_wh.tasks([was], STOPPED, CFG, NOW)
    assert SAYS in it.what and "hung" not in it.todo and (it.key, it.task, it.onset) == (was.key, was.task, was.onset)


def test_a_task_that_failed_is_still_smds_under_a_pause() -> None:
    found = wh.task_items(SEAT, [_task("FAILED", 1, reason="invented")], CFG, NOW)
    assert found and paused_wh.tasks(found, STOPPED, CFG, NOW) == found


@pytest.mark.parametrize("how", ["open", "stopped:seat_paused"])
def test_a_request_the_seat_and_the_workspace_both_list_is_one_line(how: str) -> None:
    at = (NOW - timedelta(hours=5)).isoformat()
    row = {"id": ROW, "created_at": at, "claimed_at": at, "kind": "drafting_refused", "detail": "invented",
           "taker": "workspace", "reason": "class_unlisted"}  # fmt: skip
    owed = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, None, {"owed": [row], "owed_tasks": []}, paused=True)
    assert SAYS in owed[0].what
    (it,) = eight.once(owed + _requests(how, 300, True))
    assert it.kind == eight.STALLED_KIND and SAYS in it.what


def test_the_captain_is_not_asked_to_have_it_finished() -> None:
    """FALSIFIER: keep the owed line's kind, and two hours on he is mailed to give it to an agent to finish."""
    assert paused_wh.KIND not in waiting.WAITING_KINDS


@pytest.mark.parametrize(("level", "held"), [("HARD_STOP", True), ("unknown", False), (None, False), ("WARN", False)])
def test_only_a_stop_is_a_pause(level: Any, held: bool) -> None:
    assert (SEAT in paused_wh.seats({SEAT: {"sticky_stop_level": level}})) is held
    assert paused_wh.seats({SEAT: {}}) == frozenset()


@pytest.mark.parametrize(("state", "minutes", "listed"), [
    ("SUBMITTED", 10, False), ("SUBMITTED", 20, True), ("RUNNING", 20, False), ("RUNNING", 70, True),
])  # fmt: skip
def test_a_tasks_clock_starts_again_at_the_resume(state: str, minutes: int, listed: bool) -> None:
    """Its kind gives 15 minutes in the queue and an hour's run. FALSIFIER: count the held days, and every resume lists
    each waiting task as stuck."""
    work_kind = CFG.work_kinds["negotiation"]
    assert (work_kind.queue_minutes, work_kind.run_minutes) == (15, 60)
    found = wh.task_items(SEAT, [_task(state, 50)], CFG, NOW)
    row = {"sticky_stop_level": "OK", "resumed_at": (NOW - timedelta(minutes=minutes)).isoformat()}
    assert found and bool(paused_wh.tasks(found, row, CFG, NOW)) is listed


def test_the_status_question_gives_the_last_resume_of_each_seat() -> None:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE fleet_status (customer_slug, last_heartbeat_ts, process_uptime_seconds, connectors_json, "
                "sticky_stop_level)")  # fmt: skip
    con.execute("CREATE TABLE operator_pause_events (customer_slug, action, created_at)")
    con.executemany("INSERT INTO fleet_status VALUES (?, 'x', 1, NULL, 'OK')", [("one",), ("two",)])
    events = [("one", "resume", "2031-01-01"), ("one", "resume", "2031-02-01"), ("one", "pause", "2031-03-01")]
    con.executemany("INSERT INTO operator_pause_events VALUES (?, ?, ?)", events)
    got = {r["customer_slug"]: r["resumed_at"] for r in con.execute(paused_wh.STATUS_SQL)}
    assert got == {"one": "2031-02-01", "two": None}
