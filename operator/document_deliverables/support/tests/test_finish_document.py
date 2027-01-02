"""A document task's dry folder finished for real: new versions of the delivered files, once.

The dry folder is made by the dry seat itself (dry_sitting.py ``DrySeat``) from a revision's own reads, filing and
delivery (seat_revise.py, seat_doorway.py, document_delivery.py), so the finish reads what a dry run left."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import document_delivery, dry_sitting, finish_from
from document_deliverables.seat.calls import seat_revise
from document_deliverables.seat.calls.seat_doorway import SeatDoorway
from document_deliverables.support.tests.test_seat_documents import DELIVERED, _Revise
from document_deliverables.support.tests.test_seat_task import TASK


@pytest.fixture
def dry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A dry run of the revise task TASK: its delivered file read, one new version of it filed, its delivery made."""
    out, home, seat = tmp_path / "dry", tmp_path / "dry" / "home" / TASK, _Revise()
    home.mkdir(parents=True)
    door_seat = dry_sitting.DrySeat(seat, out)
    task = door_seat("envelope", {"task": TASK})["task"]
    delivered = seat_revise.lay_out_delivered(door_seat, task, home)
    door = SeatDoorway(
        seat=door_seat, matter="M-1", matter_id="m-1", folders={}, home=home, folder="unused", delivered=delivered
    )
    monkeypatch.setattr(
        "document_deliverables.seat.calls.seat_doorway.read_kept", lambda *_a: b"PK the document as revised"
    )
    payload = {"matter": "M-1", "name": DELIVERED, "revises": DELIVERED}
    receipt = door.perform("1:1:file:0:file_document:0", "file_document", "M-1", payload)
    assert document_delivery.deliver(door_seat, TASK, {"0": receipt}, "fo-prior") == "delivered"
    dry_sitting.write_manifest(out, TASK, home, door_seat)
    monkeypatch.undo()
    assert not {"file", "file_version", "stop", "deliver:dry", "deliver:confirm"} & set(seat.ops)
    return out


def _finish(tmp: Path, seat: _Revise, out: Path) -> str:
    return finish_from.finish(TASK, out=out, home_root=tmp / "workrunner", seat=seat)


def test_a_dry_revision_is_filed_as_new_versions_once_and_recorded_through_the_drafting_work_kind(
    tmp_path: Path, dry: Path
) -> None:
    manifest = json.loads((dry / dry_sitting.FINISH).read_text())
    assert manifest["lane"] == "drafting" and manifest["revise_folder_id"] == "fo-prior"
    assert manifest["dry"] is True and manifest["waiting_at_dry"] is True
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
                got["task"]["matter_id"] = "m-2"
            return got

    seat = Other()
    assert _finish(tmp_path, seat, dry) == "finish_other_matter" and seat.ops == ["envelope"]


@pytest.mark.parametrize("state", ["running", "pending", "retry", "continue", "asked", "waiting", "{not json"])
def test_a_finish_is_refused_while_the_work_runners_claim_on_the_task_is_open(
    tmp_path: Path, dry: Path, state: str
) -> None:
    """Review of #4446 (2026-12-08): ``--finish-from`` had no lock against a live run of the same task. While the
    workspace's claim (bin/ops-coordinator-take) is open, a sitting may be filing the task or start to: the
    finish reads nothing from the seat and files nothing. An ended claim (done, held) lets it go on."""
    claims = tmp_path / "claims"
    claims.mkdir()
    text = state if state.startswith("{") else json.dumps({"job": TASK, "attempt": 1, "state": state})
    (claims / f"{TASK}.json").write_text(text)
    seat = _Revise()
    got = finish_from.finish(TASK, out=dry, home_root=tmp_path / "workrunner", seat=seat, claims=claims)
    assert got == "finish_claim_open" and seat.ops == []
    (claims / f"{TASK}.json").write_text(json.dumps({"job": TASK, "attempt": 1, "state": "held"}))
    assert finish_from.finish(TASK, out=dry, home_root=tmp_path / "workrunner", seat=seat, claims=claims) == "delivered"
