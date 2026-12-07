"""The seat hand-over's reviewed faults (2026-12-06): each test fails without its fix."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from workrunner.ports.errors import NotSupported
from workrunner_adapters import seat_calls, seat_job
from workrunner_adapters.tests.test_seat_job import JOB, REF, FakeSeat, _run

REPO = Path(__file__).resolve().parents[3]


def _real(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, codes: list[int]) -> tuple[Any, list[list[str]]]:
    """A RealSeat whose root commands are recorded and answer ``codes`` in turn (then 0)."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, codes.pop(0) if codes else 0, b"", b"")

    monkeypatch.setattr(seat, "_root", root)
    return seat, ran


class _DeliverRefused(FakeSeat):
    """Its delivery dry run is refused, once; after that the seat answers as it does."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.refuse = True

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "deliver" and self.refuse:
            self.ops.append("deliver:dry")
            self.refuse = False
            return {"ok": False, "error": "deliver_exit_1"}
        return super().__call__(op, args)


class _Moved(FakeSeat):
    """The seat after the stop: the envelope is no longer in the queue."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            self.ops.append(op)
            return {"ok": False, "error": "not_queued"}
        return super().__call__(op, args)


def test_nothing_is_stopped_for_a_record_that_would_be_refused_and_a_stopped_job_is_still_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix 1. An unproven filing stops nothing; a stop not yet read back is asked again; a job stopped
    whose delivery did not finish is delivered on its next run, from what its home kept."""
    unproven = {"k": {"file_id": None, "name": "R.docx", "bytes": 3, "sha256": "unproven", "folder_id": "fo"}}
    seat = FakeSeat()
    assert seat_job.deliver(seat, JOB, unproven) == "deliver_unproven_filing" and seat.ops == []

    real, ran = _real(monkeypatch, tmp_path, [3, 0])
    assert real("stop", {"job": JOB})["ok"] and len(ran) == 2  # exit 3, asked again, read back

    first = _DeliverRefused()
    assert _run(tmp_path, first, "ok") == "deliver_deliver_exit_1"
    assert first.ops[-2:] == ["stop", "deliver:dry"]  # the seat job is stopped: its envelope moved
    later = _Moved()
    assert _run(tmp_path, later, "ok") == "delivered"
    assert later.ops == ["envelope", "stop", "deliver:dry", "deliver:confirm"]


def test_a_filing_cut_short_is_found_on_the_matter_and_never_sent_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix 2. A driver killed between the upload and its receipt leaves the filing's intent; the runner's
    lookup finds it on the matter by name, size and sha256, or calls it unknown, never None."""
    calls: list[str] = []
    data = b"the draft"

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append(op)
        if op == "file":
            raise SystemExit("killed mid-filing")  # the Machine restarts after the upload landed
        if op == "find_filed":
            assert (args["name"], args["size"]) == ("Responses SI 1.docx", len(data))
            return {"ok": True, "found": {"folder_id": "fo-1", "file_id": "fi-9", "name": args["name"]}}
        return {"ok": False, "error": "no_such_op"}

    door = seat_job.SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path, folder="F")
    monkeypatch.setattr("workrunner_adapters.seat_doorway.read_kept", lambda *_a: data)
    payload = {"matter": "M-1", "name": "Responses SI 1.docx"}
    with pytest.raises(SystemExit):
        door.perform("1:1:file:x:file_document:0", "file_document", "M-1", payload)
    got = door.lookup("1:1:file:x:file_document:0")
    assert got is not None and got["file_id"] == "fi-9" and got["sha256"] == hashlib.sha256(data).hexdigest()
    assert calls == ["file", "find_filed"]  # found, not filed again
    held = json.loads((tmp_path / "filed.json").read_text())
    held["1:1:file:x:file_document:0"] |= {"in_flight": True}
    (tmp_path / "filed.json").write_text(json.dumps(held))
    missing = seat_job.SeatDoorway(
        seat=lambda op, a: {"ok": True, "found": None}, matter="M-1", matter_id="m-1", folders={}, home=tmp_path
    )
    with pytest.raises(NotSupported):
        missing.lookup("1:1:file:x:file_document:0")


class _AskLost(FakeSeat):
    """The first confirm's answer is lost (the note was recorded); the same confirm again says already."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "ask" and args["confirm"] and "ask:confirm" not in self.ops:
            self.ops.append("ask:confirm")
            return {"ok": False, "error": "TimeoutExpired"}
        if op == "ask" and args["confirm"]:
            self.ops.append("ask:confirm")
            return {"ok": True, "asked": "already"}
        return super().__call__(op, args)


def test_a_question_whose_answer_was_lost_is_confirmed_again_not_left_to_smd(tmp_path: Path) -> None:
    """Fix 3."""
    seat = _AskLost(examples=0, ref=REF)
    assert _run(tmp_path, seat, "ok") == "asked_firm:example_needed"
    assert seat.ops[-3:] == ["ask:dry", "ask:confirm", "ask:confirm"]


def test_a_drafts_bytes_never_stay_in_the_seats_tmp_when_filing_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix 6. The spool is removed by the call that placed it, whatever the connector did."""
    seat, ran = _real(monkeypatch, tmp_path, [])
    monkeypatch.setattr(seat, "_connector", lambda *_a: {"ok": False, "error": "no_folder"})
    doc = tmp_path / "R.docx"
    doc.write_bytes(b"draft")
    args = {"matter_id": "m-1", "folder_id": "", "folder_name": "F", "name": doc.name, "path": str(doc)}
    assert not seat("file", args)["ok"]
    spool = f"/tmp/smd-workrunner-{hashlib.sha256(b'draft').hexdigest()[:16]}"
    assert ["rm", "-f", spool] in ran


class _Recorded(FakeSeat):
    """Keeps the delivery record the confirm run is handed."""

    def __init__(self) -> None:
        super().__init__()
        self.record: dict[str, Any] = {}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "deliver" and args["confirm"]:
            self.record = args["record"]
        return super().__call__(op, args)


def test_a_fresh_drafts_note_is_delivered_as_attorney_notes_never_as_a_document_to_revise(tmp_path: Path) -> None:
    """The pack files the findings note with role attorney_notes on a fresh draft too (c9b6cab6b): the seat
    reads it back with that role, and the delivery records it so, which keeps the broker from listing it as
    a unit a later revision changes (workspace_broker/drafting_revise_units.py)."""
    seat = _Recorded()
    assert _run(tmp_path, seat, "notes") == "delivered"
    roles = {f["name"]: f["role"] for f in seat.record["files"]}
    assert roles == {"Responses SI 1.docx": "draft", "Check before serving.docx": "attorney_notes"}
