"""The firm's drafting switches on the workspace (drafting_levers.py): read from the seat once, when a job's
inputs are laid out, so a job keeps the values it was planned with; a seat with no such read, or a value it
does not know, is the defaults. Every value is invented; nothing reaches a seat."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner_adapters import drafting_levers, seat_job


class Seat:
    """A stand-in seat: every read a job's inputs need answers ok; the switches are what the test says."""

    def __init__(self, levers: dict[str, Any] | None) -> None:
        self.levers = levers
        self.asked = 0

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "drafting_levers":
            self.asked += 1
            if self.levers is None:
                return {"ok": False, "error": "no_such_op"}
            return {"ok": True, "levers": self.levers, "from": "firm"}
        if op == "matter_attorney":
            return {"ok": True, "whose": {}}
        return {"ok": True}


JOB = {"job_id": "J-1", "matter_id": "M-1", "document_class": "memo", "request_text": "draft it"}


def _laid(tmp: Path, seat: Seat) -> dict[str, str]:
    inputs = tmp / "inputs"
    inputs.mkdir(exist_ok=True)
    got = seat_job.lay_out(seat, JOB, inputs)  # type: ignore[arg-type]
    assert got["ok"], got
    return json.loads(Path(got["folders"][drafting_levers.TARGET]).read_text())


def test_each_value_of_each_switch_is_laid_out_as_the_firm_set_it(tmp_path: Path) -> None:
    for scope in ("cited", "full"):
        for marks in ("on", "off"):
            here = tmp_path / f"{scope}-{marks}"
            here.mkdir()
            got = _laid(here, Seat({"check_scope": scope, "fill_marks": marks}))
            assert got == {"check_scope": scope, "fill_marks": marks}


def test_a_job_keeps_the_values_it_was_planned_with(tmp_path: Path) -> None:
    seat = Seat({"check_scope": "full", "fill_marks": "off"})
    assert _laid(tmp_path, seat) == {"check_scope": "full", "fill_marks": "off"}
    seat.levers = {"check_scope": "cited", "fill_marks": "on"}  # the firm flips both after the job was planned
    assert _laid(tmp_path, seat) == {"check_scope": "full", "fill_marks": "off"}
    assert seat.asked == 1  # its inputs were ready: the seat is not asked again


def test_a_seat_with_no_switches_or_an_unknown_value_is_the_defaults(tmp_path: Path) -> None:
    assert _laid(tmp_path, Seat(None)) == drafting_levers.DEFAULTS  # a seat runner from before the switches
    assert drafting_levers.normal({"check_scope": "some", "fill_marks": True}) == drafting_levers.DEFAULTS
    assert drafting_levers.normal(None) == drafting_levers.DEFAULTS
