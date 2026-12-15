"""A saved answer covers a replay's call only when the call is asked the same way today (2026-12-13).

The demand replay was handed an OLD work run's 16 files against TODAY's 16 ids (4 matching) and stopped
work_failed: the stub served the newest saved reply under a call key whatever its request had become. Now, in the
readiness sweep's replay (strict): a work run asked another way is refused (``saved_answer_stale:<step>``, the
replay's input failure, never the job's); a changed model call is served but counted, and such a replay never
reads plain reached_filing; a runner state laid out by a rehearsal's folder route is never relayed through the
seat's; and the ranking counts only answers that would be served unchanged (test_readiness_coverage.py). Every
call, file and id here is invented.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from workrunner.core.work import WORK_RUN
from workrunner_adapters import readiness_replay, readiness_sweep
from workrunner_adapters.chron_replay import Unreplayable
from workrunner_adapters.stub_worker import Answers

SAVED_HASH, TODAY = "a" * 64, "b" * 16


def _state(tmp: Path, *, work: bool) -> Path:
    """An old run's state holding one settled call of key ``draft:set`` under ``SAVED_HASH``."""
    db = tmp / "home" / "state" / "state.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, job_id INTEGER, call_key TEXT, request_hash TEXT, "
                 "reply_json TEXT)")  # fmt: skip
    wire = {"content": {"ok": True, "files": [], "result": {}}, "usage": {WORK_RUN: True} if work else {}}
    conn.execute("INSERT INTO calls (job_id, call_key, request_hash, reply_json) VALUES (1, 'draft:set', ?, ?)",
                 (SAVED_HASH, json.dumps(wire)))  # fmt: skip
    conn.commit()
    conn.close()
    return db


def test_a_work_run_asked_another_way_today_is_refused_in_a_replay(tmp_path: Path) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, work=True)]
    with pytest.raises(Unreplayable, match="saved_answer_stale:draft"):
        answers.pick(f"7:1:draft:draft:set:{TODAY}", work=True)
    assert answers.counts == {"saved_answer_stale:draft": 1}
    same = answers.pick(f"7:1:draft:draft:set:{SAVED_HASH[:16]}", work=True)  # asked the same way: served
    assert same is not None and answers.counts["served_exact"] == 1
    loose = Answers(None)  # a plain dry sitting (not the sweep's replay) still serves it, counted changed
    loose.dbs = answers.dbs
    assert loose.pick(f"7:1:draft:draft:set:{TODAY}", work=True) is not None and loose.counts["served_changed"] == 1


def test_a_replay_stopped_on_a_stale_work_run_is_not_replayable_never_the_jobs_failure(tmp_path: Path) -> None:
    line = {"ending": "help_attempts_exhausted", "served": {"saved_answer_stale:draft": 2}}
    assert readiness_sweep.outcome(line, tmp_path) == {"outcome": "not_replayable", "code": "saved_answer_stale:draft"}


def test_a_changed_model_call_is_counted_and_never_reads_plain_reached_filing(tmp_path: Path) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, work=False)]
    assert answers.pick(f"7:1:facts:draft:set:{TODAY}", work=False) is not None  # served, counted
    assert answers.counts == {"served_changed": 1}
    line = {"ending": "delivered", "served": dict(answers.counts)}
    got = readiness_sweep.outcome(line, tmp_path)
    assert got == {"outcome": "reached_filing_with_stale_answers"}
    assert not readiness_sweep.passed({"kinds": {"memo": {"verdict": readiness_sweep._worst({got["outcome"]: 1})}}})


def _runner_state(tmp: Path, file_id: str) -> Path:
    db = tmp / "state.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, inputs_json TEXT)")
    conn.execute("CREATE TABLE checkpoints (job_id INTEGER, value_json TEXT)")
    conn.execute("CREATE TABLE calls (job_id INTEGER, reply_json TEXT)")
    conn.execute("INSERT INTO jobs VALUES (1, ?)", (json.dumps({"matter": "M-9"}),))
    conn.execute("INSERT INTO checkpoints VALUES (1, ?)", (json.dumps({"documents": [{"id": file_id}]}),))
    conn.commit()
    conn.close()
    return db


def test_a_runner_state_laid_out_by_a_rehearsals_folder_route_is_never_relayed_through_the_seats(
    tmp_path: Path,
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    folder = _runner_state(tmp_path / "a", "doc-0123456789ab")  # a rehearsal's path-hash id
    seat_laid = _runner_state(tmp_path / "b", "01JQFILE0001")  # the seat's own id
    assert readiness_replay.laid_by_folder(folder, 1) and not readiness_replay.laid_by_folder(seat_laid, 1)

    class Row:
        id, kind, state = 1, "demand_letter", "finished"
        inputs = {"matter": "M-9", "ask": "a demand please", "request_ref": "<r1@mail.example>"}

    def seat(op: str, args: dict[str, object]) -> dict[str, object]:
        return {"ok": True, "job_id": "01JDEMANDSEATJOB0000000000"}

    got = readiness_replay.relay(folder, Row(), tmp_path / "out", seat, 60, tmp_path / "none")
    assert got is not None and got["ending"] == "relay_route_mismatch"
    assert readiness_sweep.outcome(got, tmp_path)["outcome"] == "not_replayable"


# -- one rule: reached_filing only when every call was served unchanged ---------------------------------------


def _verdict(outcome: str) -> str:
    return readiness_sweep._worst({outcome: 1})


def test_a_seat_only_replay_on_made_up_replies_never_passes(tmp_path: Path) -> None:
    """With --no-fallback-answers a seat-only row's calls get the stub's minimal reply (``stubbed``)."""
    got = readiness_sweep.outcome({"ending": "delivered", "served": {"stubbed": 3}}, tmp_path)
    assert got == {"outcome": "reached_filing_with_unsaved_answers"}
    assert _verdict(got["outcome"]) != "reached_filing"
    assert not readiness_sweep.passed({"kinds": {"memo": {"verdict": _verdict(got["outcome"])}}})


def test_a_changed_answer_that_reaches_the_old_cursor_never_passes(tmp_path: Path) -> None:
    line = {"ending": "help_work_failed", "saved_cursor": True, "old_state": "waiting_help",
            "no_saved_answer_by_stage": {"draft": 1}, "served": {"served_changed": 2, "no_saved_answer": 1}}  # fmt: skip
    got = readiness_sweep.outcome(line, tmp_path)
    assert got["outcome"] == "reached_saved_cursor_with_stale_answers"
    assert _verdict(got["outcome"]) != "reached_filing"


def test_a_replay_whose_every_call_was_served_unchanged_still_passes(tmp_path: Path) -> None:
    assert readiness_sweep.outcome({"ending": "delivered", "served": {"served_exact": 4}}, tmp_path) == {
        "outcome": "reached_filing"}  # fmt: skip
    cursor = {"ending": "help_work_failed", "saved_cursor": True, "old_state": "waiting_help",
              "no_saved_answer_by_stage": {"draft": 1}, "served": {"served_exact": 3, "no_saved_answer": 1}}  # fmt: skip
    assert readiness_sweep.outcome(cursor, tmp_path)["outcome"] == "reached_saved_cursor"
    assert readiness_sweep.not_exact({"served": {"served_exact": 2, "a_new_kind_of_serve": 1}}) == {
        "a_new_kind_of_serve": 1}  # a serve kind added later is never counted as tested  # fmt: skip
