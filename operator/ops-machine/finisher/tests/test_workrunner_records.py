"""A records request taken by the firm's workspace: which seat rows make one the work runner's (candidates.py,
``RECORDS``).

The hard rule, the demand's (2026-12-11): the workspace never claims or re-drives a records request the old
lane ran, held, put in SMD's review, delivered or failed, or one SMD closed by hand. It takes only a request
waiting under the lane gate's ``lane_unproven: matter-records`` note that the old lane never touched, or its
own take of one. The two real requests of 2026-12-01 and 2026-12-09 ran the old lane, went to SMD's review
(``scope_unresolved``, ``for_another_person``) and were stopped by SMD: their shape is here, never offered.

The switch stays off: no workspace lists ``matter_documents``, and a workspace that does not list it is
offered nothing for the lane, whatever its seat's rows say. Every row here is made up."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

FINISHER = Path(__file__).resolve().parents[1]
CANDIDATES = FINISHER / "candidates.py"
NOW = "2031-03-04T12:00:00Z"
KIND = "matter_documents"
HOLD = "lane_unproven: matter-records"
TAKEN = "workrunner: taken by the firm's workspace (matter-records)"

WAIT = "01HRWWWWWWWWWWWWWWWWWWWWWW"  # held unrun on the seat: its lane proof revoked for the workspace
MINE = "01HRMMMMMMMMMMMMMMMMMMMMMM"  # already the workspace's: RUNNING with a workrunner reason
BACK = "01HRBBBBBBBBBBBBBBBBBBBBBB"  # taken, then given back to wait
OLD_RUN = "01HRRRRRRRRRRRRRRRRRRRRRRR"  # the old lane claimed and runs it
REVIEWED = "01HRVVVVVVVVVVVVVVVVVVVVVV"  # the old lane's reply in SMD's review, then SMD stopped it
DONE = "01HRDDDDDDDDDDDDDDDDDDDDDD"  # the old lane delivered it
CLOSED = "01HRKKKKKKKKKKKKKKKKKKKKKK"  # held on the old lane, then SMD closed it by hand
RUN_THEN_NOTED = "01HRNNNNNNNNNNNNNNNNNNNNNN"  # an old-lane run, then (the switch turned on) a lane-hold note
CUT = "01HRXXXXXXXXXXXXXXXXXXXXXX"  # its first SUBMITTED row is outside the read
FRESH = "01HRFFFFFFFFFFFFFFFFFFFFFF"  # noted a minute ago


def _r(ts: str, row: str, job: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"RECORDS_JOB_{row}", "metadata": json.dumps({"job_id": job, **md})}


def _submitted(ts: str, job: str) -> dict[str, object]:
    """The broker's submission row (records_verbs ``_submit``): no state key."""
    return _r(ts, "SUBMITTED", job, requested_by="pat@firm.example", request_ref="<made-up@mail.example>",
              ack="turn", by_root=False, month="2031-03", month_cents_used=0)  # fmt: skip


def _state(ts: str, row: str, job: str, state: str, reason: str | None) -> dict[str, object]:
    """A record of the job's state (records_verbs ``_record``): it carries ``state`` and ``reason``."""
    return _r(ts, row, job, state=state, prev_state=None, reason=reason, cents=0, stage=None, review_id=None)


ROWS = [
    _submitted("2031-03-04T10:00:00Z", WAIT),
    _state("2031-03-04T10:00:30Z", "LANE_HELD", WAIT, "queued", HOLD),
    _submitted("2031-03-04T10:01:00Z", MINE),
    _state("2031-03-04T10:01:30Z", "LANE_HELD", MINE, "queued", HOLD),
    _state("2031-03-04T11:50:00Z", "RUNNING", MINE, "running", TAKEN),
    _state("2031-03-04T11:55:00Z", "PROGRESS", MINE, "running", TAKEN),
    _submitted("2031-03-04T10:02:00Z", BACK),
    _state("2031-03-04T10:02:30Z", "LANE_HELD", BACK, "queued", HOLD),
    _state("2031-03-04T10:03:00Z", "RUNNING", BACK, "running", TAKEN),
    _state("2031-03-04T10:04:00Z", "RELEASED", BACK, "queued", HOLD),
    _submitted("2031-03-04T09:00:00Z", OLD_RUN),
    _state("2031-03-04T09:00:30Z", "RUNNING", OLD_RUN, "running", None),
    _submitted("2031-03-04T09:01:00Z", REVIEWED),
    _state("2031-03-04T09:01:30Z", "RUNNING", REVIEWED, "running", None),
    _state("2031-03-04T09:02:00Z", "REVIEW", REVIEWED, "review", "scope_unresolved: no file on the matter"),
    _state("2031-03-04T09:20:00Z", "FAILED", REVIEWED, "failed", "stopped_by_smd: by someone: made up"),
    _submitted("2031-03-04T09:03:00Z", DONE),
    _state("2031-03-04T09:03:30Z", "RUNNING", DONE, "running", None),
    _state("2031-03-04T09:40:00Z", "DELIVERED", DONE, "delivered", None),
    _submitted("2031-03-04T09:04:00Z", CLOSED),
    _state("2031-03-04T09:04:30Z", "RUNNING", CLOSED, "running", None),
    _state("2031-03-04T09:05:00Z", "HELD", CLOSED, "held", "for_another_person: made up"),
    _state("2031-03-04T09:30:00Z", "FAILED", CLOSED, "failed", "closed"),
    _submitted("2031-03-04T09:06:00Z", RUN_THEN_NOTED),
    _state("2031-03-04T09:06:30Z", "RUNNING", RUN_THEN_NOTED, "running", None),
    _state("2031-03-04T09:07:00Z", "LANE_HELD", RUN_THEN_NOTED, "queued", HOLD),  # never possible; refused anyway
    _state("2031-03-04T10:05:00Z", "LANE_HELD", CUT, "queued", HOLD),
    _submitted("2031-03-04T11:59:00Z", FRESH),
    _state("2031-03-04T11:59:10Z", "LANE_HELD", FRESH, "queued", HOLD),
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


def _only(job: str) -> list[dict[str, object]]:
    return [r for r in ROWS if json.loads(str(r["metadata"]))["job_id"] == job]


def test_a_waiting_request_is_offered_and_the_workspaces_own_again_and_nothing_else(tmp_path: Path) -> None:
    # Held unrun, the workspace's own take, and a take given back to wait.
    assert _candidates(tmp_path, ROWS, [KIND]) == sorted([_line(WAIT), _line(MINE), _line(BACK)])


def test_a_request_the_old_lane_ran_reviewed_held_delivered_or_smd_closed_is_never_offered(tmp_path: Path) -> None:
    """Each alone, so no other row of the read can hide one: an old-lane RUNNING row, a reply in SMD's review
    that SMD then stopped (the shape of both real requests of 2026-12), a delivered one, one held then closed by
    SMD, and one the old lane ran that later carries a lane-hold note."""
    for job in (OLD_RUN, REVIEWED, DONE, CLOSED, RUN_THEN_NOTED):
        assert _candidates(tmp_path, _only(job), [KIND]) == [], job
    # The check can fail: the same waiting request with no old-lane row is offered.
    assert _candidates(tmp_path, _only(WAIT), [KIND]) == [_line(WAIT)]


def test_a_review_row_alone_marks_the_old_route(tmp_path: Path) -> None:
    """FALSIFIER for REVIEW in ``old_route``: a waiting request whose only old-route row is a review (no RUNNING
    row before it) is never offered, even when a row after it reads as waiting again (a release the ledger never
    admits off a review: refused here anyway)."""
    rows = [*_only(WAIT), _state("2031-03-04T10:10:00Z", "REVIEW", WAIT, "review", "matter_files_review")]
    rows.append(_state("2031-03-04T10:20:00Z", "RELEASED", WAIT, "queued", HOLD))
    assert _candidates(tmp_path, rows, [KIND]) == []


def test_a_workspace_without_the_kind_switched_on_is_offered_nothing_for_the_lane(tmp_path: Path) -> None:
    assert _candidates(tmp_path, ROWS, []) == []
    assert _candidates(tmp_path, ROWS, ["medical_chronology", "negotiation_offers", "demand_letter"]) == []


def test_every_workspace_claiming_the_kind_has_its_seat_hand_the_lane_over() -> None:
    """Switched on for ashton-price on the Captain's order of 2026-12-11: a workspace that claims the records
    kind has its seat's ``matter-records`` lane proven and handed to the work runner (``taken_by: workrunner``)
    in the same change, so a request is neither left waiting nor taken twice."""
    workspaces = json.loads((FINISHER.parent / "workspaces.json").read_text())["workspaces"]
    on = [n for n, ws in workspaces.items() if KIND in ((ws or {}).get("workrunner") or {}).get("enabled_kinds", [])]
    assert on, "no workspace claims the records kind"
    for name in on:
        proofs = yaml.safe_load((FINISHER.parents[1] / "customers" / name / "lane-proofs.yaml").read_text()) or {}
        assert "matter-records" in (proofs.get("lanes") or {}), name
        taken = [r for r in proofs.get("revoked") or [] if r.get("key") == "matter-records"]
        assert [r.get("taken_by") for r in taken] == ["workrunner"], name
