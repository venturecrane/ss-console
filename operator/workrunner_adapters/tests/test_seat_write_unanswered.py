"""A seat write whose answer never came back is the seat out of reach, never the seat saying no (2026-12-22: a quiet
close met a seat restarting, read ``record_not_placed`` and then ``no_payload``, and the monitor resumed its lead
twice). The seat's own refusals and a crash on the seat stay refusals. Every value is invented."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import lead_seat, seat_calls, seat_errors

REPO = Path(__file__).resolve().parents[3]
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
