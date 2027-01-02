"""The second review's filing faults (2026-12-07): a revised set is never half filed over a set-mate the firm
changed, a finish and a sitting never share one receipts file, and a code-cut exhibit is recorded as an
exhibit, not as a draft to revise."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.ports.errors import WorkDeferred
from document_deliverables.support import finish_from
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls.seat_doorway import SeatDoorway
from document_deliverables.support.tests.test_finish_document import _finish, dry  # noqa: F401 - dry is a pytest fixture used by name
from document_deliverables.support.tests.test_seat_documents import _Revise
from document_deliverables.support.tests.test_seat_task import TASK

SET = {
    "folder_id": "fo-prior",
    "files": {
        "fi-si": {"name": "Responses SI 1.docx", "base_sha256": "si-read"},
        "fi-rfp": {"name": "Responses RFP 1.docx", "base_sha256": "rfp-read"},
    },
}


class _Shas:
    """read_sha as the seat answers it: each delivered file's bytes now."""

    def __init__(self, now: dict[str, str], fails: bool = False) -> None:
        self.now, self.fails, self.calls = now, fails, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(op)
        assert op == "read_sha"
        if self.fails:
            return {"ok": False, "error": "seat_unreachable"}
        return {"ok": True, "sha256": self.now[args["file_id"]]}


def _door(tmp: Path, seat: Any) -> SeatDoorway:
    return SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp, delivered=SET)


def test_before_the_first_filing_a_set_mate_the_firm_changed_is_found_and_nothing_is_filed(tmp_path: Path) -> None:
    names = ["Responses SI 1.docx", "Responses RFP 1.docx"]
    q = {"matter": "M-1", "files": names}
    same = _door(tmp_path, _Shas({"fi-si": "si-read", "fi-rfp": "rfp-read"}))
    assert same.read("delivered_unchanged", q) == {"changed": [], "unknown": []}
    edited = _door(tmp_path, _Shas({"fi-si": "si-read", "fi-rfp": "staff-edit"}))
    assert edited.read("delivered_unchanged", q) == {"changed": ["Responses RFP 1.docx"], "unknown": []}
    assert _door(tmp_path, _Shas({})).read("delivered_unchanged", {**q, "files": ["Other.docx"]})["unknown"] == [
        "Other.docx"
    ]
    with pytest.raises(WorkDeferred):  # could not look is never "unchanged"
        _door(tmp_path, _Shas({}, fails=True)).read("delivered_unchanged", q)


def test_a_version_this_task_already_filed_is_not_a_change_on_a_resumed_sitting(tmp_path: Path) -> None:
    (tmp_path / "filed.json").write_text(json.dumps({"7:file_document:0": {"file_id": "fi-si", "sha256": "si-new"}}))
    door = _door(tmp_path, _Shas({"fi-si": "si-new", "fi-rfp": "rfp-read"}))
    got = door.read("delivered_unchanged", {"matter": "M-1", "files": ["Responses SI 1.docx", "Responses RFP 1.docx"]})
    assert got == {"changed": [], "unknown": []}


def test_a_finish_never_files_any_of_a_set_whose_delivered_file_the_firm_changed(tmp_path: Path, dry: Path) -> None:
    seat = _Revise()
    seat.now = {"fi-si": "staff edited it"}
    assert _finish(tmp_path, seat, dry) == "revise_delivered_changed"
    assert not {"file", "file_version", "stop", "deliver:dry"} & set(seat.ops)


def test_a_finish_never_files_over_a_sittings_receipts_and_a_sitting_never_runs_beside_a_finish(
    tmp_path: Path, dry: Path
) -> None:
    home = tmp_path / "workrunner" / TASK
    home.mkdir(parents=True)
    (home / "filed.json").write_text(json.dumps({"7:file_document:0": {"file_id": "fi-x", "sha256": "s"}}))
    seat = _Revise()
    assert _finish(tmp_path, seat, dry) == "finish_after_sitting_filed"
    assert not {"file", "file_version"} & set(seat.ops)
    (home / "filed.json").unlink()
    (home / finish_from.FINISH_FILED).write_text(json.dumps({"0": {"in_flight": True}}))
    again = _Revise()
    ran = seat_task.run_task(TASK, home_root=tmp_path / "workrunner", seat=again, make_worker=lambda: None, cap_usd=1.0)
    assert ran == "finish_in_progress" and again.ops == []  # never a second draft and a second set filed


def test_a_code_cut_exhibit_is_recorded_as_an_exhibit() -> None:
    assert SeatDoorway._said({"name": "Exhibit A.pdf", "role": "exhibit"})["role"] == "exhibit"
    assert SeatDoorway._said({"name": "Notes.docx", "role": "attorney_notes"})["role"] == "attorney_notes"
    assert SeatDoorway._said({"name": "Responses.docx"})["role"] == "draft"
    assert SeatDoorway._said({"name": "X.docx", "role": "anything"})["role"] == "draft"


def _claim(home: Path, *args: str, now: int, boot: str) -> str:
    """ops-coordinator-take as a tick runs it, its clock and its boot id given."""
    import os
    import subprocess

    claim = Path(finish_from.__file__).resolve().parents[2] / "ops-machine" / "bin" / "ops-coordinator-take"
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_FINISHER_NOW": str(now), "OPS_FINISHER_FREE_MB": "99999",
           "OPS_FINISHER_BOOT_ID": boot, "OPS_FINISHER_LAUNCH": "true"}  # fmt: skip
    return subprocess.run([str(claim), *args], env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_the_claims_restart_guard_counts_a_finish_as_a_filing_begun(tmp_path: Path) -> None:
    """A chronology claimed under one boot, whose finish from a dry run has begun filing (its own receipts), is
    never resumed after a restart as one with nothing filed would be: it stays busy, as after a sitting's
    filing (test_workrunner_chronology.py)."""
    task = "01HCFFFFFFFFFFFFFFFFFFFFFF"
    _claim(tmp_path, "start", task, "medical_chronology", "workrunner", now=1_000_000, boot="boot-a")
    receipts = tmp_path / "workrunner" / task / finish_from.FINISH_FILED
    receipts.parent.mkdir(parents=True)
    receipts.write_text("{}")
    again = _claim(tmp_path, "start", task, "medical_chronology", "workrunner", now=1_000_060, boot="boot-b")
    assert again.split()[0] == "BUSY", again
