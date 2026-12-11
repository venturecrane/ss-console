"""Row g: a recipe job's own declared stop opens a hand-over row; never a runner code, never the general kind.
Every value is invented; the kinds are a scratch copy of a reference kind with one stop marked."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from workrunner_adapters import handover_stops

REFERENCE = Path(__file__).resolve().parents[2] / "workrunner" / "reference" / "kinds" / "scripted"
JOB = {"job_id": "01HJJJJJJJJJJJJJJJJJJJJJJJ", "request_ref": "<CA1@mail.firm.example>", "matter_number": "M-1"}


def _kinds(tmp: Path) -> Path:
    shutil.copytree(REFERENCE, tmp / "kinds" / "scripted")
    toml = tmp / "kinds" / "scripted" / "kind.toml"
    text = toml.read_text()
    marker = "[stops.scripted_block]\n"
    assert marker in text
    toml.write_text(text.replace(marker, marker + "handover = true\n"))
    return tmp / "kinds"


class Seat:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append({"op": op, **args})
        return {"ok": True, "opened": True}


def test_a_declared_stop_opens_a_hand_over_row(tmp_path) -> None:
    seat = Seat()
    assert handover_stops.open_if_declared(seat, _kinds(tmp_path), "scripted", JOB, "help_scripted_block") is True
    (call,) = seat.calls
    assert call["op"] == "handover_stop_open" and call["record"]["stop_code"] == "scripted_block"
    assert call["record"]["handover"] is True


def test_an_undeclared_stop_a_runner_ending_or_the_general_kind_opens_nothing(tmp_path) -> None:
    """The seat refuses the general kind too (test_handover_return.py, the falsifier for the loop)."""
    kinds, seat = _kinds(tmp_path), Seat()
    assert not handover_stops.open_if_declared(seat, kinds, "scripted", JOB, "help_work_failed")
    assert not handover_stops.open_if_declared(seat, kinds, "scripted", JOB, "failed_none")
    assert not handover_stops.open_if_declared(seat, kinds, "as_asked", JOB, "help_scripted_block")
    assert seat.calls == []
