"""A demand taken by the firm's workspace: which seat rows make one the workspace's (candidates.py, ``DEMAND``).

The hard rule (2026-12-11): the workspace never claims or re-drives a demand the old route ran, held, delivered
or failed, or one SMD recorded by hand. It takes only a demand waiting under the kind gate's
``lane_unproven: demand-letter-drafter`` note that the old route never touched, or its own take of one.

The switch stays off: no workspace lists ``demand_letter``, and a workspace that does not list it is offered
nothing for the kind of work, whatever its seat's rows say. Every row here is made up."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

PICKUP = Path(__file__).resolve().parents[2] / "document_deliverables" / "pickup"
CANDIDATES = PICKUP / "candidates.py"
NOW = "2031-03-04T12:00:00Z"
KIND = "demand_letter"
HOLD = "lane_unproven: demand-letter-drafter"
TAKEN = "workrunner: taken by the firm's workspace (demand-letter-drafter)"

WAIT = "01HDWWWWWWWWWWWWWWWWWWWWWW"  # held unrun on the seat: its kind proof revoked for the workspace
MINE = "01HDMMMMMMMMMMMMMMMMMMMMMM"  # already the workspace's: RUNNING with a workrunner reason
BACK = "01HDBBBBBBBBBBBBBBBBBBBBBB"  # taken, then given back to wait
OLD_RUN = "01HDRRRRRRRRRRRRRRRRRRRRRR"  # the old route claimed and runs it
OLD_HELD = "01HDHHHHHHHHHHHHHHHHHHHHHH"  # the old route held it
DONE = "01HDDDDDDDDDDDDDDDDDDDDDDD"  # the old route delivered it
HAND = "01HDKKKKKKKKKKKKKKKKKKKKKK"  # failed on the old route, then SMD recorded it delivered by hand
HELD_THEN_NOTED = "01HDNNNNNNNNNNNNNNNNNNNNNN"  # a run on the old route, then (the switch turned on) a hold note
CUT = "01HDXXXXXXXXXXXXXXXXXXXXXX"  # its first SUBMITTED row is outside the read
FRESH = "01HDFFFFFFFFFFFFFFFFFFFFFF"  # noted a minute ago


def _d(ts: str, row: str, task: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"DEMAND_TASK_{row}", "metadata": json.dumps({"job_id": task, **md})}


def _submitted(ts: str, task: str) -> dict[str, object]:
    """The broker's submission row (demand_verbs ``_submit``): no state key."""
    return _d(ts, "SUBMITTED", task, matter_number="X-0001", deliverables=["gap_audit", "demand"],
              requested_by="admin@firm.example", request_ref="<made-up@mail.example>")  # fmt: skip


def _state(ts: str, row: str, task: str, reason: str | None) -> dict[str, object]:
    """A record of the task's state (demand_verbs ``_record``): it carries ``state`` and ``reason``."""
    return _d(ts, row, task, state=row.lower(), reason=reason, cents=0, folder_id=None)


ROWS = [
    _submitted("2031-03-04T10:00:00Z", WAIT),
    _state("2031-03-04T10:00:30Z", "KIND_HELD", WAIT, HOLD),
    _submitted("2031-03-04T10:01:00Z", MINE),
    _state("2031-03-04T10:01:30Z", "KIND_HELD", MINE, HOLD),
    _state("2031-03-04T11:50:00Z", "RUNNING", MINE, TAKEN),
    _state("2031-03-04T11:55:00Z", "PROGRESS", MINE, TAKEN),
    _submitted("2031-03-04T10:02:00Z", BACK),
    _state("2031-03-04T10:02:30Z", "KIND_HELD", BACK, HOLD),
    _state("2031-03-04T10:03:00Z", "RUNNING", BACK, TAKEN),
    _state("2031-03-04T10:04:00Z", "RELEASED", BACK, HOLD),
    _submitted("2031-03-04T09:00:00Z", OLD_RUN),
    _state("2031-03-04T09:00:30Z", "RUNNING", OLD_RUN, None),
    _submitted("2031-03-04T09:01:00Z", OLD_HELD),
    _state("2031-03-04T09:01:30Z", "RUNNING", OLD_HELD, None),
    _state("2031-03-04T09:30:00Z", "HELD", OLD_HELD, "review_failed: the letter was held"),
    _submitted("2031-03-04T09:02:00Z", DONE),
    _state("2031-03-04T09:02:30Z", "RUNNING", DONE, None),
    _state("2031-03-04T09:40:00Z", "DELIVERED", DONE, None),
    _submitted("2031-03-04T09:03:00Z", HAND),
    _state("2031-03-04T09:03:30Z", "RUNNING", HAND, None),
    _state("2031-03-04T09:20:00Z", "FAILED", HAND, "no_verdict: the runner exited 1 without a verdict"),
    _state("2031-03-04T09:50:00Z", "RUNNING", HAND, None),
    _state("2031-03-04T09:50:01Z", "DELIVERED", HAND, None),
    _submitted("2031-03-04T09:04:00Z", HELD_THEN_NOTED),
    _state("2031-03-04T09:04:30Z", "RUNNING", HELD_THEN_NOTED, None),
    _state("2031-03-04T09:05:00Z", "KIND_HELD", HELD_THEN_NOTED, HOLD),  # never possible on the ledger; refused anyway
    _state("2031-03-04T10:05:00Z", "KIND_HELD", CUT, HOLD),
    _submitted("2031-03-04T11:59:00Z", FRESH),
    _state("2031-03-04T11:59:10Z", "KIND_HELD", FRESH, HOLD),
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


def _line(task: str) -> str:
    return f"CAND\tacme-law\tops-acme-law\t{task}\t{KIND}\tworkrunner_queued"


@pytest.mark.parametrize("code", ["lane_unproven", "task_for_workspace"])
def test_a_waiting_demand_is_offered_and_the_workspaces_own_again_and_nothing_else(tmp_path: Path, code: str) -> None:
    # Held unrun, the workspace's own take, and a take given back to wait, by either name of the wait.
    rows = [{**r, "metadata": str(r["metadata"]).replace("lane_unproven", code)} for r in ROWS]
    assert _candidates(tmp_path, rows, [KIND]) == sorted([_line(WAIT), _line(MINE), _line(BACK)])


def test_a_demand_the_old_work_kind_ran_held_delivered_or_smd_filed_by_hand_is_never_offered(tmp_path: Path) -> None:
    """Each alone, so no other row of the read can hide one: an old-route RUNNING or HELD row, a delivered one,
    and a hand delivery after a failure are never the workspace's, and neither is a demand the old route ran that
    later carries a hold note."""
    for task in (OLD_RUN, OLD_HELD, DONE, HAND, HELD_THEN_NOTED):
        rows = [r for r in ROWS if json.loads(str(r["metadata"]))["job_id"] == task]
        assert _candidates(tmp_path, rows, [KIND]) == [], task
    # The check can fail: the same waiting demand with no old-route row is offered.
    waiting = [r for r in ROWS if json.loads(str(r["metadata"]))["job_id"] == WAIT]
    assert _candidates(tmp_path, waiting, [KIND]) == [_line(WAIT)]


def test_a_workspace_without_the_kind_switched_on_is_offered_nothing_for_the_work_kind(tmp_path: Path) -> None:
    assert _candidates(tmp_path, ROWS, []) == []
    assert _candidates(tmp_path, ROWS, ["medical_chronology", "negotiation_offers"]) == []


def test_a_workspace_that_takes_the_demand_has_the_seat_route_closed() -> None:
    """Switched on for a firm only with the seat's old demand route closed to the workspace (2026-12-11)."""
    workspaces = json.loads((Path(__file__).resolve().parents[1] / "workspaces.json").read_text())["workspaces"]
    on = [
        name for name, ws in workspaces.items() if KIND in ((ws or {}).get("workrunner") or {}).get("enabled_kinds", [])
    ]
    for name in on:
        doc = yaml.safe_load((PICKUP.parents[1] / "customers" / name / "kind-proofs.yaml").read_text()) or {}
        taken = {str(r.get("key")): str(r.get("taken_by") or "") for r in doc.get("revoked") or []}
        assert taken.get("demand-letter-drafter") == "workrunner", name
