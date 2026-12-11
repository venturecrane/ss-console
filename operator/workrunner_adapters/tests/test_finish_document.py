"""A document job's revision, dry and then finished for real: new versions of the delivered files, once."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import dry_sitting, finish_from
from workrunner_adapters.tests.test_dry_sitting import _args
from workrunner_adapters.tests.test_rehearse_job import FAKE
from workrunner_adapters.tests.test_seat_documents import _Revise
from workrunner_adapters.tests.test_seat_job import JOB
from workrunner_adapters.worker_cli import CliWorker


@pytest.fixture
def dry(tmp_path: Path) -> Path:
    """A dry sitting of the revise job JOB: its fake agent proposes the change as a value and code writes it."""
    (tmp_path / "fake.py").write_text(FAKE)
    os.environ["FAKE_MODE"] = "ok"
    try:
        out = tmp_path / "dry"
        seat = _Revise()
        line = dry_sitting.run(
            _args(out, job_id=JOB), seat, lambda: CliWorker(f"{sys.executable} {tmp_path / 'fake.py'} {tmp_path}")
        )
    finally:
        del os.environ["FAKE_MODE"]
    assert line["ending"] == "delivered", line
    assert not {"file", "file_version", "stop", "deliver:dry", "deliver:confirm"} & set(seat.ops)
    return out


def _finish(tmp: Path, seat: _Revise, out: Path) -> str:
    return finish_from.finish(JOB, out=out, home_root=tmp / "workrunner", seat=seat)


def test_a_dry_revision_is_filed_as_new_versions_once_and_recorded_through_the_drafting_lane(
    tmp_path: Path, dry: Path
) -> None:
    manifest = json.loads((dry / dry_sitting.FINISH).read_text())
    assert manifest["lane"] == "drafting" and manifest["revise_folder_id"] == "fo-prior"
    seat = _Revise()
    assert _finish(tmp_path, seat, dry) == "delivered"
    assert seat.ops == ["envelope", "read_sha", "file_version", "stop", "deliver:dry", "deliver:confirm"]
    assert seat.versioned[0]["file_id"] == "fi-si" and seat.versioned[0]["base_sha256"] == "sha-now"
    assert seat.filed_new == []  # the firm had no note to carry forward: nothing else is filed
    assert Path(seat.versioned[0]["path"]).read_bytes() == (dry / "filed" / "Responses SI 1.docx").read_bytes()
    again = _Revise()
    assert _finish(tmp_path, again, dry) == "already_delivered" and again.ops == []


def test_a_document_the_firm_changed_since_the_dry_run_is_never_overwritten(tmp_path: Path, dry: Path) -> None:
    class Changed(_Revise):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "file_version":
                self.ops.append(op)
                return {"ok": False, "error": "delivered_file_changed"}
            return super().__call__(op, args)

    seat = Changed()
    assert _finish(tmp_path, seat, dry) == "file_delivered_file_changed"
    assert not {"file", "stop", "deliver:dry"} & set(seat.ops)


def test_a_document_dry_run_for_another_request_is_refused(tmp_path: Path, dry: Path) -> None:
    class Other(_Revise):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            if op == "envelope":
                got["job"]["matter_id"] = "m-2"
            return got

    seat = Other()
    assert _finish(tmp_path, seat, dry) == "finish_other_matter" and seat.ops == ["envelope"]


@pytest.mark.parametrize("state", ["running", "pending", "retry", "continue", "asked", "waiting", "{not json"])
def test_a_finish_is_refused_while_the_work_runners_claim_on_the_job_is_open(
    tmp_path: Path, dry: Path, state: str
) -> None:
    """Review of #4446 (2026-12-08): ``--finish-from`` had no lock against a live run of the same job. While the
    work runner's claim (bin/ops-finisher-claim) is open, a sitting may be filing the job or start to: the
    finish reads nothing from the seat and files nothing. An ended claim (done, held) lets it go on."""
    claims = tmp_path / "claims"
    claims.mkdir()
    text = state if state.startswith("{") else json.dumps({"job": JOB, "attempt": 1, "state": state})
    (claims / f"{JOB}.json").write_text(text)
    seat = _Revise()
    got = finish_from.finish(JOB, out=dry, home_root=tmp_path / "workrunner", seat=seat, claims=claims)
    assert got == "finish_claim_open" and seat.ops == []
    (claims / f"{JOB}.json").write_text(json.dumps({"job": JOB, "attempt": 1, "state": "held"}))
    assert finish_from.finish(JOB, out=dry, home_root=tmp_path / "workrunner", seat=seat, claims=claims) == "delivered"
