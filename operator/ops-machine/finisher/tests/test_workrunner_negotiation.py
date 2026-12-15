"""The negotiation watch's slot taken by the firm's workspace: which seat rows make one the work runner's
(candidates.py, ``NEGOTIATION``), and one slot claim per workspace (ops-finisher-claim ONE_AT_A_TIME).

A workspace that does not list ``negotiation_offers`` is offered nothing for the lane, whatever its seat's
rows say. Every row here is made up."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

FINISHER = Path(__file__).resolve().parents[1]
BIN = FINISHER.parent / "bin"
CANDIDATES = FINISHER / "candidates.py"
NOW = "2031-03-04T12:00:00Z"
KIND = "negotiation_offers"
HOLD = "lane_unproven: negotiation-watch"
TAKEN = "workrunner: taken by the firm's workspace (negotiation-watch)"

WAIT = "01HNWWWWWWWWWWWWWWWWWWWWWW"  # held unrun on the seat: its lane proof revoked
MINE = "01HNMMMMMMMMMMMMMMMMMMMMMM"  # already the workspace's: RUNNING with a workrunner reason
OLD = "01HNKKKKKKKKKKKKKKKKKKKKKK"  # run by the old route
DONE = "01HNDDDDDDDDDDDDDDDDDDDDDD"  # delivered by the old route
CUT = "01HNXXXXXXXXXXXXXXXXXXXXXX"  # its first SUBMITTED row is outside the read
FRESH = "01HNFFFFFFFFFFFFFFFFFFFFFF"  # noted a minute ago
BACK = "01HNBBBBBBBBBBBBBBBBBBBBBB"  # taken, then given back to wait


def _n(ts: str, row: str, job: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"NEGOTIATION_JOB_{row}", "metadata": json.dumps({"job_id": job, **md})}


def _submitted(ts: str, job: str) -> dict[str, object]:
    """The broker's submission row (negotiation_verbs ``_submit``): no state key."""
    return _n(ts, "SUBMITTED", job, trigger="scheduled", requested_by="admin@firm.example", request_ref="scheduled:x")


def _state(ts: str, row: str, job: str, reason: str | None) -> dict[str, object]:
    """A record of the job's state (negotiation_verbs ``_record``): it carries ``state`` and ``reason``."""
    return _n(ts, row, job, state=row.lower(), reason=reason, cents=0, stage=None, notices=0)


ROWS = [
    _submitted("2031-03-04T10:00:00Z", WAIT),
    _state("2031-03-04T10:00:30Z", "LANE_HELD", WAIT, HOLD),
    _submitted("2031-03-04T10:01:00Z", MINE),
    _state("2031-03-04T10:01:30Z", "LANE_HELD", MINE, HOLD),
    _state("2031-03-04T11:50:00Z", "RUNNING", MINE, TAKEN),
    _submitted("2031-03-04T10:02:00Z", OLD),
    _state("2031-03-04T10:02:30Z", "RUNNING", OLD, None),
    _submitted("2031-03-04T09:00:00Z", DONE),
    _state("2031-03-04T09:00:30Z", "LANE_HELD", DONE, HOLD),
    _state("2031-03-04T09:30:00Z", "DELIVERED", DONE, None),
    # Taken and given back before the read: its release is read, its submission is not.
    _state("2031-03-04T10:03:20Z", "RELEASED", CUT, HOLD),
    _state("2031-03-04T10:03:30Z", "LANE_HELD", CUT, HOLD),
    _submitted("2031-03-04T11:59:00Z", FRESH),
    _state("2031-03-04T11:59:10Z", "LANE_HELD", FRESH, HOLD),
    _submitted("2031-03-04T10:04:00Z", BACK),
    _state("2031-03-04T10:04:30Z", "LANE_HELD", BACK, HOLD),
    _state("2031-03-04T10:05:00Z", "RUNNING", BACK, TAKEN),
    _state("2031-03-04T10:06:00Z", "RELEASED", BACK, HOLD),
]


def _candidates(tmp: Path, rows: list[dict[str, object]], workrunner: list[str]) -> list[str]:
    ws = {
        "workspaces": {
            "acme-law": {
                "app": "ops-acme-law",
                "seat_app": "hermes-acme-law",
                "finisher": {"enabled_kinds": []},
                "workrunner": {"enabled_kinds": workrunner},
            }
        }
    }
    (tmp / "ws.json").write_text(json.dumps(ws))
    (tmp / "rows").mkdir(exist_ok=True)
    (tmp / "rows" / "acme-law.json").write_text(json.dumps(rows))
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    return subprocess.run(  # noqa: S603 - this interpreter, the script under test and temp paths; no shell
        [*argv, "--now", NOW], capture_output=True, text=True, check=True
    ).stdout.splitlines()


def _line(job: str) -> str:
    return f"CAND\tacme-law\tops-acme-law\t{job}\t{KIND}\tworkrunner_queued"


def test_a_waiting_slot_is_offered_and_the_workspaces_own_again_and_nothing_else(tmp_path: Path) -> None:
    # Held unrun, the workspace's own take, and a take given back to wait; never the old route's running or
    # delivered slot, one whose first row was not read, or one noted a minute ago.
    assert _candidates(tmp_path, ROWS, [KIND]) == sorted([_line(WAIT), _line(MINE), _line(BACK)])


def test_a_workspace_without_the_kind_switched_on_is_offered_nothing_for_the_lane(tmp_path: Path) -> None:
    assert _candidates(tmp_path, ROWS, []) == []
    assert _candidates(tmp_path, ROWS, ["medical_chronology", "discovery_response"]) == []


# -- the claim ------------------------------------------------------------------------------------------------


def _claim(home: Path, *args: str, now: int) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "OPS_FINISHER_NOW": str(now),
        "OPS_FINISHER_FREE_MB": "99999",
        "OPS_FINISHER_BOOT_ID": "boot-a",
        "OPS_FINISHER_LAUNCH": "true",
    }
    argv = [str(BIN / "ops-finisher-claim"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_one_slot_claim_per_workspace_and_a_failed_slot_never_holds_the_next(tmp_path: Path) -> None:
    t = 1_000_000
    assert _claim(tmp_path, "start", WAIT, KIND, "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", MINE, KIND, "workrunner", now=t + 1).split() == ["WAIT", MINE, "negotiation", WAIT]
    assert not (tmp_path / "finisher" / "claims" / f"{MINE}.json").exists()  # nothing claimed for it
    # A chronology is another group: it runs beside the slot.
    chron = "01HCNNNNNNNNNNNNNNNNNNNNNN"
    assert _claim(tmp_path, "start", chron, "medical_chronology", "workrunner", now=t + 2).split()[0] == "STARTED"
    # A declared stop ends the slot failed on the seat and its claim held (mailed once); the next slot goes.
    _claim(tmp_path, "end", WAIT, "1", "held", "could_not_work_failed", now=t + 3)
    assert _claim(tmp_path, "start", MINE, KIND, "workrunner", now=t + 4).split()[0] == "STARTED"


def _slot(home: Path, job: str, reason: str, ending: str, now: int) -> str:
    """One slot claimed and ended as the driver's ending says (bin/ops-workrunner-run)."""
    assert _claim(home, "start", job, KIND, "workrunner", now=now).split()[0] == "STARTED"
    return _claim(home, "end", job, "1", ending, reason, now=now + 1).strip()


TIMED_OUT = "next_slot:plan_timeout_expired"


def test_a_slot_whose_plan_read_timed_out_ends_done_and_only_the_third_running_is_held(tmp_path: Path) -> None:
    """A timed-out seat read changed nothing and its seat row is already ended failed: the claim is done and
    the next slot reads again. Only the third slot running that ends so is held (mailed once), counted from the
    claim records themselves."""
    jobs = [f"01HNT{n:021d}" for n in range(3)]
    assert _slot(tmp_path, jobs[0], TIMED_OUT, "done", 2_000_000) == f"ENDED {jobs[0]} done {TIMED_OUT}"
    assert _slot(tmp_path, jobs[1], TIMED_OUT, "done", 2_000_100) == f"ENDED {jobs[1]} done {TIMED_OUT}"
    assert _slot(tmp_path, jobs[2], TIMED_OUT, "done", 2_000_200) == f"ENDED {jobs[2]} held {TIMED_OUT}"
    report = _claim(tmp_path, "report", now=2_000_300)
    assert f"HELD {jobs[2]}" in report and jobs[0] not in report and jobs[1] not in report


def test_a_slot_that_ended_another_way_between_resets_the_count(tmp_path: Path) -> None:
    jobs = [f"01HNR{n:021d}" for n in range(5)]
    _slot(tmp_path, jobs[0], TIMED_OUT, "done", 3_000_000)
    _slot(tmp_path, jobs[1], "delivered", "done", 3_000_100)  # a slot that ran
    assert _slot(tmp_path, jobs[2], TIMED_OUT, "done", 3_000_200).split()[2] == "done"
    assert _slot(tmp_path, jobs[3], TIMED_OUT, "done", 3_000_300).split()[2] == "done"
    assert _slot(tmp_path, jobs[4], TIMED_OUT, "done", 3_000_400).split()[2] == "held"


def test_another_kinds_timeouts_never_count_toward_a_slots_hold(tmp_path: Path) -> None:
    # A chronology whose read timed out (a different kind, a different reason) is not one of the lane's
    # slots: the run of two slot timeouts stays two.
    other = "01HRQQQQQQQQQQQQQQQQQQQQQQ"
    assert _claim(tmp_path, "start", other, "medical_chronology", "workrunner", now=4_000_000).split()[0] == "STARTED"
    _claim(tmp_path, "end", other, "1", "done", TIMED_OUT, now=4_000_001)
    jobs = [f"01HNQ{n:021d}" for n in range(2)]
    _slot(tmp_path, jobs[0], TIMED_OUT, "done", 4_000_100)
    assert _slot(tmp_path, jobs[1], TIMED_OUT, "done", 4_000_200).split()[2] == "done"
