"""A handed request is the same request to the system whichever names its seat wrote it in.

FALSIFIER: take the pair out of ``bin/lib/seat_names.py``, or its call out of ``ops.handover_row``.
"""

from __future__ import annotations

from typing import Any

import pytest

from document_deliverables.plumbing import cost, ops
from document_deliverables.tests.plumbing.fake_seat import ROW, FakeSeat


class Renamed(FakeSeat):
    """The seat with ``said`` done to each handed row before it is answered."""

    said: Any = staticmethod(lambda row: row)

    def _op_handover_row(self, owed_id: str) -> dict[str, Any]:
        got = super()._op_handover_row(owed_id)
        return got | {"row": self.said(got["row"])}


def _new(fields: dict[str, Any]) -> dict[str, Any]:
    return {("work_kind" if k == "lane" else k): v for k, v in fields.items()}


def _all(row: dict[str, Any]) -> dict[str, Any]:
    return row | {"reason": "task_stopped", "envelope": _new(row["envelope"]), "tasks": [_new(t) for t in row["tasks"]]}


def _half(row: dict[str, Any]) -> dict[str, Any]:
    return row | {"envelope": _new(row["envelope"]), "tasks": [_new(row["tasks"][0]), *row["tasks"][1:]]}


def _read(said: Any) -> dict[str, Any]:
    seat = Renamed()
    seat.said = said
    seat.rows[ROW]["reason"], seat.rows[ROW]["envelope"]["lane"] = "job_stopped", "drafting"
    seat.ask(ROW, "t2", "matter-2", "demand", number="made up")
    return ops.handover_row(seat, owed_id=ROW)


@pytest.mark.parametrize("said", [_all, _half])
def test_a_handed_request_reads_the_same_in_either_spelling(said: Any) -> None:
    today = _read(lambda row: row)
    assert today["ok"] and "demand" in [t["lane"] for t in today["row"]["tasks"]]
    assert _read(said) == today
    assert cost.by_task(_read(said)["row"]) == cost.by_task(today["row"])


def test_a_refusal_is_the_seats_own() -> None:
    assert ops.handover_row(FakeSeat(), owed_id="01HZZZZZZZZZZZZZZZZZZZZZZ9")["error"] == "no_such_row"
