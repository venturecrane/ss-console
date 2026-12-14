"""The workspace's connector calls to the seat never hand fly the caller's terminal (seat_calls ``_connector``).

WHY (2026-12-14): a sweep started from a terminal hands its tty to every child, and the replay children run in
sessions of their own; the seat calls that sent ``stdin=b""`` answered, those that inherited stdin through
seat-probe.sh sat silent. A hypothesis the per-call notes (jobs/seat.py ``note_call``) confirm or rule out.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import seat_calls

REPO = Path(__file__).resolve().parents[3]


def test_a_connector_call_spawns_seat_probe_with_stdin_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    def run(argv: list[str], **kw: Any) -> Any:
        seen.append(kw)
        return subprocess.CompletedProcess(argv, 0, b'@@SEAT@@{"ok": true}', b"")

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)
    assert seat._connector("print(1)", "a") == {"ok": True}
    assert seen[0]["stdin"] == subprocess.DEVNULL
