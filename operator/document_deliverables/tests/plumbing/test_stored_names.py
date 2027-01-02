"""A handed request is the same request to the system whichever names its seat wrote it in.

FALSIFIER: take the pair out of ``bin/lib/seat_names.py``, or its call out of ``ops.handed_row``.
"""

from __future__ import annotations

from typing import Any

import pytest

from document_deliverables.plumbing import firm
from document_deliverables.seat import ops
from document_deliverables.tests.plumbing.fake_seat import ROW, FakeSeat


class Renamed(FakeSeat):
    """The seat with ``said`` done to each handed row before it is answered."""

    said: Any = staticmethod(lambda row: row)

    def _op_handover_row(self, owed_id: str) -> dict[str, Any]:
        got = super()._op_handover_row(owed_id)
        return got | {"row": self.said(got["row"])}


def _before(fields: dict[str, Any]) -> dict[str, Any]:
    return {("lane" if k == "work_kind" else k): v for k, v in fields.items()}


def _all(row: dict[str, Any]) -> dict[str, Any]:
    return row | {
        "reason": "job_stopped",
        "envelope": _before(row["envelope"]),
        "tasks": [_before(t) for t in row["tasks"]],
    }


def _half(row: dict[str, Any]) -> dict[str, Any]:
    return row | {"envelope": _before(row["envelope"]), "tasks": [_before(row["tasks"][0]), *row["tasks"][1:]]}


def _read(said: Any) -> dict[str, Any]:
    seat = Renamed()
    seat.said = said
    seat.rows[ROW]["reason"], seat.rows[ROW]["envelope"]["work_kind"] = "task_stopped", "drafting"
    seat.ask(ROW, "t2", "matter-2", "demand", number="made up")
    return ops.handed_row(seat, owed_id=ROW)


@pytest.mark.parametrize("said", [_all, _half])
def test_a_handed_request_reads_the_same_in_either_spelling(said: Any) -> None:
    today = _read(lambda row: row)
    assert today["ok"] and "demand" in [t["work_kind"] for t in today["row"]["tasks"]]
    assert _read(said) == today
    assert firm.by_task(_read(said)["row"]) == firm.by_task(today["row"])


def test_a_refusal_is_the_seats_own() -> None:
    assert ops.handed_row(FakeSeat(), owed_id="01HZZZZZZZZZZZZZZZZZZZZZZ9")["error"] == "no_such_row"
