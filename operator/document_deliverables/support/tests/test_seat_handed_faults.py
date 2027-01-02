"""The seat calls for a handed request: the reviewed faults (2026-12-06): each test fails without its fix."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.ports.errors import NotSupported
from document_deliverables.seat.calls import seat_errors
from document_deliverables.support import document_delivery
from document_deliverables.seat.calls.seat_doorway import SeatDoorway
from document_deliverables.seat.calls import seat_calls
from document_deliverables.support.tests.test_seat_task import TASK, FakeSeat

REPO = Path(__file__).resolve().parents[4]
ID_A = "1:1:file:x:file_document:0"


def _real(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answers: list[tuple[int, bytes]]
) -> tuple[Any, list[list[str]]]:
    """A RealSeat whose root commands are recorded and answer ``answers`` (exit, stdout) in turn, then 0."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        code, out = answers.pop(0) if answers else (0, b"")
        return subprocess.CompletedProcess(argv, code, out, b"")

    monkeypatch.setattr(seat, "_root", root)
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0)
    monkeypatch.setattr(seat_errors, "RESTART_PAUSES", (0.0,) * 7)
    return seat, ran


def test_nothing_is_stopped_for_a_record_that_would_be_refused(tmp_path: Path) -> None:
    """A filing not proven (no file id, no sha256) stops nothing: the seat task is left waiting."""
    unproven = {"k": {"file_id": None, "name": "R.docx", "bytes": 3, "sha256": "unproven", "folder_id": "fo"}}
    seat = FakeSeat()
    assert document_delivery.deliver(seat, TASK, unproven) == "deliver_unproven_filing" and seat.ops == []


class _StoppedByAnother(FakeSeat):
    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "stop":
            self.ops.append(op)
            return {"ok": False, "error": "stopped_by_another"}
        return super().__call__(op, args)


def test_only_the_work_runners_own_stop_lets_a_task_be_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop read back as anyone else's (or a task that had already ended) records and sends nothing; a stop
    not yet read back is asked again and counts once it reads back as ours."""
    ours = b"stop requested by workrunner\nafter: state=stopped_by_smd by=workrunner why=answered by the workspace\n"
    real, ran = _real(monkeypatch, tmp_path, [(3, b"not yet recorded"), (0, ours)])
    assert real("stop", {"task": TASK}) == {"ok": True} and len(ran) == 2
    other, _ = _real(monkeypatch, tmp_path, [(0, b"already stopped by smd:jo: filed by hand\n")])
    assert other("stop", {"task": TASK}) == {"ok": False, "error": "stopped_by_another"}
    seat = _StoppedByAnother()
    filed = {"0": {"file_id": "fi-1", "name": "R.docx", "bytes": 3, "sha256": "a" * 64, "folder_id": "fo"}}
    assert document_delivery.deliver(seat, TASK, filed) == "stop_stopped_by_another"
    assert not any(o.startswith("deliver") for o in seat.ops)


def test_a_new_file_cut_short_is_never_looked_for_on_the_matter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A kill between a new file's upload and its receipt: the lookup asks the seat nothing and calls the
    filing unknown (help); it never answers None, so it is never filed again. A new version cut short is
    read back by its own file id."""
    calls: list[str] = []
    data = b"the draft"

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append(op)
        if op in ("file", "file_version"):
            raise SystemExit("killed mid-filing")  # the Machine restarts after the upload landed
        if op == "read_sha":
            assert args["file_id"] == "fi-si"
            return {"ok": True, "sha256": hashlib.sha256(data).hexdigest(), "folder_id": "fo-1", "name": "SI.docx"}
        return {"ok": False, "error": "no_such_op"}

    monkeypatch.setattr("document_deliverables.seat.calls.seat_doorway.read_kept", lambda *_a: data)
    delivered = {"folder_id": "fo-1", "files": {"fi-si": {"name": "SI.docx", "base_sha256": "b"}}}
    door = SeatDoorway(
        seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path, folder="F", delivered=delivered
    )
    with pytest.raises(SystemExit):
        door.perform(ID_A, "file_document", "M-1", {"matter": "M-1", "name": "Check before serving.docx"})
    with pytest.raises(NotSupported):
        door.lookup(ID_A)
    assert calls == ["file"]  # nothing searched for, nothing filed again
    version = "1:1:file:y:file_document:1"
    with pytest.raises(SystemExit):
        door.perform(version, "file_document", "M-1", {"matter": "M-1", "name": "SI.docx", "revises": "SI.docx"})
    got = door.lookup(version)
    assert got is not None and got["file_id"] == "fi-si" and calls[-1] == "read_sha"


def test_a_seat_failure_is_a_code_with_its_cause_and_never_a_client_file_name(tmp_path: Path) -> None:
    class SeatError(RuntimeError):
        pass

    SeatError.__module__ = seat_errors.SEAT_ERROR_AT
    code = seat_calls.error_code(SeatError("seat call list returned no payload: Medical Records of J.pdf"))
    assert code == "seat_error:seat_call_list_returned_no_payload" and seat_calls.transient(SeatError("x"))
    assert not seat_calls.transient(ValueError("bad json"))


def test_the_ssh_seats_own_error_is_known_by_its_name() -> None:
    """It is known by its name and its module's, since the module needs the tasks venv. FALSIFIER: name another module in
    ``SEAT_ERROR_AT``: each read the connection drops then ends its run where it was asked again."""
    from document_deliverables.seat.wire import seat

    assert seat.SeatError.__module__ == seat_errors.SEAT_ERROR_AT
    assert seat_calls.transient(seat.SeatError("x"))


def test_a_read_that_lost_its_connection_is_asked_again_and_a_write_never_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0)
    monkeypatch.setattr(seat_errors, "RESTART_PAUSES", (0.0,) * 7)
    tries = {"read_sha": 0, "stop": 0}

    def flaky_read(**_: Any) -> dict[str, Any]:
        tries["read_sha"] += 1
        if tries["read_sha"] < 3:
            raise subprocess.TimeoutExpired("fly", 900)
        return {"ok": True, "sha256": "s"}

    def flaky_write(**_: Any) -> dict[str, Any]:
        tries["stop"] += 1
        raise subprocess.TimeoutExpired("fly", 900)

    monkeypatch.setattr(seat, "op_read_sha", flaky_read)
    monkeypatch.setattr(seat, "op_stop", flaky_write)
    assert seat("read_sha", {"matter_id": "m", "file_id": "f"})["ok"] and tries["read_sha"] == 3
    assert seat("stop", {"task": TASK}) == {"ok": False, "error": "timeout_expired"} and tries["stop"] == 1


def test_a_queue_file_is_gone_only_when_the_seat_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dropped connection (no answer) is never read as a missing queue file: it is asked again, and ends a
    transient code, not ``not_queued``."""
    absent, _ = _real(monkeypatch, tmp_path, [(0, b"@@SEAT@@NONE\n")])
    assert absent("envelope", {"task": TASK}) == {"ok": False, "error": "not_queued"}
    dropped, ran = _real(monkeypatch, tmp_path, [(255, b"")] * (1 + len(seat_errors.RESTART_PAUSES)))
    got = dropped("envelope", {"task": TASK})
    assert got["error"].startswith("seat_unreachable") and len(ran) == 1 + len(seat_errors.RESTART_PAUSES)  # a restart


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


def test_an_agent_run_is_held_to_the_time_left_and_not_started_with_too_little(tmp_path: Path) -> None:
    """No run outlives the wall: its timeout is cut to the time left before the deadline, and with less
    than MIN_RUN_S left nothing is started and nothing spent."""
    import time

    from document_deliverables.worker import worker_cli

    seen: list[int] = []

    def builder(task: Any) -> list[str]:
        seen.append(task["limits"]["timeout_s"])
        return ["true"]

    (tmp_path / "in").mkdir()
    (tmp_path / "out").mkdir()
    task = {
        "brief": "b",
        "inputs_dir": str(tmp_path / "in"),
        "out_dir": str(tmp_path / "out"),
        "limits": {"max_cost_micros": 1, "timeout_s": 3600},
    }
    roomy = worker_cli.CliWorker(builder=builder, deadline=time.monotonic() + 2000)
    roomy.run("k", task)  # type: ignore[arg-type]
    assert len(seen) == 1 and 1990 <= seen[0] <= 2000
    tight = worker_cli.CliWorker(builder=builder, deadline=time.monotonic() + worker_cli.MIN_RUN_S - 60)
    reply = tight.run("k", task)  # type: ignore[arg-type]
    assert reply.error_code == "no_time_left" and reply.usage_micros == 0 and len(seen) == 1


def test_after_a_first_filing_cut_short_no_new_file_makes_a_second_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The twin's kill case (2026-12-06): the draft's filing was cut short before its receipt, so the folder
    it made is not known; the note after it is not sent (it would have made a second folder of the same
    name), and its effect goes unknown on the next send, so a person looks."""
    calls: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append(op)
        raise SystemExit("killed mid-filing")

    monkeypatch.setattr("document_deliverables.seat.calls.seat_doorway.read_kept", lambda *_a: b"bytes")
    door = SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path, folder="F")
    with pytest.raises(SystemExit):
        door.perform(ID_A, "file_document", "M-1", {"matter": "M-1", "name": "Responses SI 1.docx"})
    note = {"matter": "M-1", "name": "Check before serving.docx", "role": "attorney_notes"}
    with pytest.raises(NotSupported, match="a person finishes the task"):  # terminal: help once, not every send
        door.perform("1:1:file:x:file_document:1", "file_document", "M-1", note)
    assert calls == ["file"]  # only the draft's own, cut-short filing ever reached the seat
