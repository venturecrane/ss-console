"""A seat writer's call cut off before it answered (the ssh connection dropped, as while a release restarts the
Machine) is the seat out of reach, and the sitting ends ``seat_unreachable:deliver`` so the claim's RERUN runs
it again; a writer that crashed on the seat (a traceback) or refused stays the writer's own ending.

The incident (2026-12-15): a negotiation watch's dry run was cut by a seat restart, flyctl exited 1, the
workspace read it as ``deliver_exit_1`` and held the job for a person, though a dry run writes nothing. These
tests use other lanes' writers (records, demand, the document delivery) and made-up jobs only."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from workrunner_adapters import seat_calls, seat_records
from workrunner_adapters.seat_errors import unreached_delivery

REPO = Path(__file__).resolve().parents[3]
CLAIM = REPO / "operator" / "ops-machine" / "bin" / "ops-finisher-claim"
JOB = "01HZZZZZZZZZZZZZZZZZZZRECS"


def _seat(monkeypatch: Any, done: subprocess.CompletedProcess[bytes]) -> seat_calls.RealSeat:
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)
    monkeypatch.setattr(seat, "_root", lambda argv, stdin=b"": done)
    return seat


DROPPED = subprocess.CompletedProcess(
    ["fly"], 1, b"", b"Error: ssh shell: wait: remote command exited without exit status\n"
)
CRASHED = subprocess.CompletedProcess(["fly"], 1, b"", b"Traceback (most recent call last):\n  File x\nKeyError: 'a'\n")
REFUSED = subprocess.CompletedProcess(["fly"], 2, b"", b"refused: the record names no file\n")


def test_a_records_writer_cut_off_is_the_seat_out_of_reach_and_a_crash_or_refusal_is_its_own() -> None:
    assert seat_records.written_answer(DROPPED, ("already",), "changed") == {"ok": False, "error": "seat_unreachable"}
    assert seat_records.written_answer(CRASHED, ("already",), "changed") == {"ok": False, "error": "deliver_exit_1"}
    assert seat_records.written_answer(REFUSED, ("already",), "changed") == {"ok": False, "error": "deliver_exit_2"}


def test_the_demand_and_document_writers_read_a_cut_off_call_the_same_way(monkeypatch: Any) -> None:
    demand = {"job": JOB, "filed": [["f1", "letter"]], "confirm": None}
    assert _seat(monkeypatch, DROPPED)("demand_deliver", demand) == {"ok": False, "error": "seat_unreachable"}
    assert _seat(monkeypatch, CRASHED)("demand_deliver", demand)["error"] == "deliver_exit_1"
    # The document delivery's writer, past its record's placing (which needs a seat): the answer alone.
    assert _seat(monkeypatch, DROPPED)._deliver(JOB, "/tmp/r.json", None) == {"ok": False, "error": "seat_unreachable"}
    assert _seat(monkeypatch, CRASHED)._deliver(JOB, "/tmp/r.json", None)["error"] == "deliver_exit_1"


def test_a_delivery_the_seat_never_answered_ends_as_the_claims_rerun_reads_it() -> None:
    rerun = re.search(r"^RERUN='(.+)'$", CLAIM.read_text(), re.M)
    assert rerun is not None
    end = unreached_delivery("deliver_seat_unreachable")
    assert end == "seat_unreachable:deliver" and re.fullmatch(rerun.group(1), end)
    for own in ("deliver_exit_1", "deliver_tab_changed", "delivered", "could_not_tab_changed", "seat_unreachable:x"):
        assert unreached_delivery(own) == own
