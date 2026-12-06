"""The work runner's candidates: a drafting job still waiting on the seat, of a kind switched on, and nothing else."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

CANDIDATES = Path(__file__).resolve().parents[1] / "candidates.py"
JOB_Q = "01HQQQQQQQQQQQQQQQQQQQQQQQ"
JOB_NEW = "01HNNNNNNNNNNNNNNNNNNNNNNN"
JOB_DONE = "01HDDDDDDDDDDDDDDDDDDDDDDD"
NOW = "2031-03-04T12:00:00Z"


def _row(ts: str, state: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"DRAFTING_JOB_{state}", "metadata": json.dumps(md)}


ROWS = [
    _row("2031-03-04T11:00:00Z", "SUBMITTED", job_id=JOB_Q, document_class="discovery_response", mode="draft"),
    _row("2031-03-04T11:00:01Z", "QUEUED", job_id=JOB_Q, reason="lane_unproven"),
    _row("2031-03-04T11:59:00Z", "SUBMITTED", job_id=JOB_NEW, document_class="discovery_response", mode="draft"),
    _row("2031-03-04T10:00:00Z", "SUBMITTED", job_id=JOB_DONE, document_class="discovery_response", mode="draft"),
    _row("2031-03-04T10:30:00Z", "DELIVERED", job_id=JOB_DONE),
]


def _candidates(tmp: Path, workrunner_kinds: list[str]) -> str:
    ws = {
        "workspaces": {
            "acme-law": {
                "app": "ops-acme-law",
                "seat_app": "hermes-acme-law",
                "finisher": {"enabled_kinds": []},
                "workrunner": {"enabled_kinds": workrunner_kinds},
            }
        }
    }
    (tmp / "ws.json").write_text(json.dumps(ws))
    (tmp / "rows").mkdir(exist_ok=True)
    (tmp / "rows" / "acme-law.json").write_text(json.dumps(ROWS))
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    return subprocess.run(  # noqa: S603 - argv is this interpreter, the script under test and temp paths; no shell
        [*argv, "--now", NOW], capture_output=True, text=True, check=True
    ).stdout


def test_a_job_waiting_on_the_seat_of_an_enabled_kind_is_the_work_runners(tmp_path: Path) -> None:
    out = _candidates(tmp_path, ["discovery_response"])
    # The job queued an hour ago; the one submitted a minute ago is not yet waiting long enough; the delivered one is done.
    assert out.splitlines() == [f"CAND\tacme-law\tops-acme-law\t{JOB_Q}\tdiscovery_response\tworkrunner_queued"]


def test_nothing_when_no_kind_is_switched_on(tmp_path: Path) -> None:
    assert _candidates(tmp_path, []) == ""
