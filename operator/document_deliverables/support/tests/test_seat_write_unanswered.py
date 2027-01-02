"""A seat write whose answer never came back is the seat out of reach, never the seat saying no (2026-12-22: a quiet
close met a seat restarting, read ``record_not_placed`` and then ``no_payload``, and the Supervisor resumed its lead
twice). The seat's own refusals and a crash on the seat stay refusals. Every value is invented."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.ports.errors import ReceiverError
from document_deliverables.support import lead_seat
from document_deliverables.seat.calls import seat_calls, seat_doorway, seat_errors

REPO = Path(__file__).resolve().parents[4]
ROW = "01HQQQQQQQQQQQQQQQQQQQQQQQ"
CRASH = b"Traceback (most recent call last):\n  File x\nKeyError: invented\n"


def _seat(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answers: list[tuple[int, bytes, bytes]]
) -> tuple[Any, list[list[str]]]:
    """A RealSeat whose root commands answer ``answers`` (exit, stdout, stderr) in turn, then the seat gone."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"", timeout_s: int = 0) -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        code, out, err = answers.pop(0) if answers else (1, b"", b"Error: no machine is running\n")
        return subprocess.CompletedProcess(argv, code, out, err)

    monkeypatch.setattr(seat, "_root", root)
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0)
    monkeypatch.setattr(seat_errors, "RESTART_PAUSES", (0.0,) * 7)
    return seat, ran


GONE = (1, b"", b"Error: ssh: connection refused\n")
PLACED = (0, b"", b"")


def test_a_quiet_close_whose_file_never_reached_the_restarting_seat_is_out_of_reach(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seat, ran = _seat(monkeypatch, tmp_path, [GONE, GONE])
    code = lead_seat.quiet(seat, ROW, "msg-invented-1")
    assert seat_errors.unreachable(code) and "not_placed" not in code
    assert len(ran) == 2  # the put and its clean-up: the deliver itself was never asked


def test_a_quiet_close_whose_answer_was_lost_after_the_file_was_placed_is_out_of_reach(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seat, _ = _seat(monkeypatch, tmp_path, [PLACED, GONE, PLACED])
    code = lead_seat.quiet(seat, ROW, "msg-invented-1")
    assert seat_errors.unreachable(code) and code != "no_payload"


def test_a_nothing_asked_whose_row_read_meets_the_seat_restarting_is_out_of_reach(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The read verb, not the write the fix was found on: asked again through the restart, then out of reach."""
    seat, ran = _seat(monkeypatch, tmp_path, [])
    code = lead_seat.nothing_asked(seat, ROW)
    assert seat_errors.unreachable(code) and len(ran) > 1


def test_the_seats_own_refusals_and_a_crash_on_the_seat_stay_refusals(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    refused = (0, b'@@SEAT@@{"ok": false, "error": "not_sent_by_operator"}\n', b"")
    seat, _ = _seat(monkeypatch, tmp_path, [PLACED, refused, PLACED])
    assert lead_seat.quiet(seat, ROW, "msg-invented-1") == "not_sent_by_operator"
    seat, _ = _seat(monkeypatch, tmp_path, [(1, b"@@SEAT@@NOT_PLACED\n", b"sh: cannot create\n"), PLACED])
    assert lead_seat.quiet(seat, ROW, "msg-invented-1") == "record_not_placed"
    seat, _ = _seat(monkeypatch, tmp_path, [PLACED, (1, b"", CRASH), PLACED])
    assert lead_seat.quiet(seat, ROW, "msg-invented-1") == "no_payload"


def test_a_put_that_the_seat_refuses_says_so_and_one_it_takes_is_placed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seat, ran = _seat(monkeypatch, tmp_path, [PLACED, PLACED])
    with seat._placed("/tmp/invented.json", b"{}") as placed:
        assert placed
    assert "NOT_PLACED" in ran[0][-1] and ran[1] == ["rm", "-f", "/tmp/invented.json"]


def test_a_quiet_close_while_the_seats_broker_is_not_yet_listening_is_out_of_reach(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Just after a restart ssh answers before the broker listens: the marked ``broker_unreachable`` waits too."""
    not_up = (1, b'@@SEAT@@{"error": "broker_unreachable", "ok": false}\n', b"")
    seat, _ = _seat(monkeypatch, tmp_path, [PLACED, not_up, PLACED])
    assert seat_errors.unreachable(lead_seat.quiet(seat, ROW, "msg-invented-1"))
    seat, _ = _seat(monkeypatch, tmp_path, [not_up] * 12)  # the read verb, asked again through the restart
    assert seat_errors.unreachable(lead_seat.nothing_asked(seat, ROW))


def test_a_command_the_seat_cannot_run_is_the_seats_own_failure_not_out_of_reach() -> None:
    missing = subprocess.CompletedProcess([], 127, b"", b"env: '/opt/invented/python': No such file or directory\n")
    assert not seat_errors.unanswered_call(missing, b"@@SEAT@@")
    assert seat_errors.unanswered_call(subprocess.CompletedProcess([], *GONE), b"@@SEAT@@")


def _door(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, seat: Any) -> seat_doorway.SeatDoorway:
    monkeypatch.setattr(seat_doorway, "read_kept", lambda *_a: b"invented draft bytes")
    return seat_doorway.SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path)


def _file(door: seat_doorway.SeatDoorway) -> dict[str, Any]:
    payload = {"matter": "M-1", "name": "Invented draft.docx", "sha256": "0" * 64, "size": 20}
    return door.perform("1:1:file:x:file_document:0", "file_document", "M-1", payload)


def test_a_filing_whose_upload_never_reached_the_restarting_seat_is_filed_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """FALSIFIER: read a put that never reached the seat as any other unreached filing and the draft is marked
    unproven: never sent again, a person looks."""
    seat, _ = _seat(monkeypatch, tmp_path, [GONE, GONE])
    door = _door(monkeypatch, tmp_path, seat)
    with pytest.raises(ReceiverError, match=seat_errors.NOTHING_PLACED):
        _file(door)
    assert door._held() == {}  # no intent left: the next finish files it


def test_a_filing_cut_off_after_its_connector_ran_stays_unproven(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seat, _ = _seat(monkeypatch, tmp_path, [PLACED, PLACED])

    def dropped(*_a: Any) -> dict[str, Any]:
        raise seat_errors.SeatUnreachable("no answer from the seat")  # the upload may have landed

    monkeypatch.setattr(seat, "_connector", dropped)
    got = _file(_door(monkeypatch, tmp_path, seat))
    assert got["sha256"] == "unproven"


def test_a_put_whose_write_fails_partway_is_not_placed_even_when_its_chown_goes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The put's own command, run by a real sh: a write cut short (a full /tmp) followed by a good chown is not
    placed, so no cut-short bytes are ever filed."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "cat").write_text("#!/bin/sh\nprintf part\nexit 1\n")  # half the bytes, then the disk is full
    (fake / "chown").write_text("#!/bin/sh\nexit 0\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")

    def root(argv: list[str], stdin: bytes = b"", timeout_s: int = 0) -> subprocess.CompletedProcess[bytes]:
        env = {"PATH": f"{fake}:/usr/bin:/bin"}
        return subprocess.run(argv, input=stdin, capture_output=True, env=env, check=False)  # noqa: S603 - the put's own argv, run on local test files

    monkeypatch.setattr(seat, "_root", root)
    spool = tmp_path / "spool"
    with seat._placed(str(spool), b"the whole draft", owner="invented") as placed:
        assert not placed
    (fake / "cat").write_text('#!/bin/sh\nexec /bin/cat "$@"\n')
    with seat._placed(str(spool), b"the whole draft", owner="invented") as placed:
        assert placed and spool.read_bytes() == b"the whole draft"
