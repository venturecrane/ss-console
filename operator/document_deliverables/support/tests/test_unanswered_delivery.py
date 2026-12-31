"""A seat writer's call cut off before it answered (the ssh connection dropped, as while a release restarts the
Machine) is the seat out of reach, and the sitting ends ``seat_unreachable:deliver`` so the claim's RERUN runs
it again; a writer that crashed on the seat (a traceback) or refused stays the writer's own ending.

The incident (2026-12-15): a negotiation watch's dry run was cut by a seat restart, flyctl exited 1, the
workspace read it as ``deliver_exit_1`` and held the job for a person, though a dry run writes nothing. These
tests use other lanes' writers (demand, the document delivery) and made-up jobs only."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from document_deliverables.support import seat_calls, seat_take, sitting
from document_deliverables.support.seat_errors import unreached_delivery

REPO = Path(__file__).resolve().parents[4]
TASK = "01HZZZZZZZZZZZZZZZZZZZRECS"


def _seat(monkeypatch: Any, done: subprocess.CompletedProcess[bytes]) -> seat_calls.RealSeat:
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)
    monkeypatch.setattr(seat, "_root", lambda argv, stdin=b"": done)
    return seat


DROPPED = subprocess.CompletedProcess(
    ["fly"], 1, b"", b"Error: ssh shell: wait: remote command exited without exit status\n"
)
CRASHED = subprocess.CompletedProcess(["fly"], 1, b"", b"Traceback (most recent call last):\n  File x\nKeyError: 'a'\n")
REFUSED = subprocess.CompletedProcess(["fly"], 2, b"", b"refused: the record names no file\n")


def test_a_work_kind_writer_cut_off_is_the_seat_out_of_reach_and_a_crash_or_refusal_is_its_own() -> None:
    assert seat_take.written_answer(DROPPED, ("already",), "changed") == {"ok": False, "error": "seat_unreachable"}
    assert seat_take.written_answer(CRASHED, ("already",), "changed") == {"ok": False, "error": "deliver_exit_1"}
    assert seat_take.written_answer(REFUSED, ("already",), "changed") == {"ok": False, "error": "deliver_exit_2"}


def test_the_demand_and_document_writers_read_a_cut_off_call_the_same_way(monkeypatch: Any) -> None:
    demand = {"task": TASK, "filed": [["f1", "letter"]], "confirm": None}
    assert _seat(monkeypatch, DROPPED)("demand_deliver", demand) == {"ok": False, "error": "seat_unreachable"}
    assert _seat(monkeypatch, CRASHED)("demand_deliver", demand)["error"] == "deliver_exit_1"
    # The document delivery's writer, past its record's placing (which needs a seat): the answer alone.
    assert _seat(monkeypatch, DROPPED)._deliver(TASK, "/tmp/r.json", None) == {"ok": False, "error": "seat_unreachable"}
    assert _seat(monkeypatch, CRASHED)._deliver(TASK, "/tmp/r.json", None)["error"] == "deliver_exit_1"


def test_a_delivery_the_seat_never_answered_ends_as_a_seat_out_of_reach_the_claim_runs_again() -> None:
    end = unreached_delivery("deliver_seat_unreachable")
    assert end == f"{sitting.UNREACHABLE}deliver" and re.fullmatch(r"seat_unreachable:[a-z0-9_]{1,100}", end)
    for own in ("deliver_exit_1", "deliver_tab_changed", "delivered", "could_not_tab_changed", "seat_unreachable:x"):
        assert unreached_delivery(own) == own
