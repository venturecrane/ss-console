"""What was placed in the seat's /tmp for one command, when taking it away fails. Every value is invented."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from document_deliverables.plumbing import ops
from document_deliverables.plumbing import seat as real
from document_deliverables.tests.plumbing.fake_seat import ROW
from document_deliverables.tests.plumbing.test_seat import Wire, done
from document_deliverables.tests.plumbing.test_seat import seat as seat, wire as wire


def test_a_record_left_on_the_seat_is_taken_away_again_and_said(
    seat: real.RealSeat, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    seat.log = said.append
    for fails, left in ((1, False), (9, True)):
        tries, run = [0], wire.run
        said.clear()

        def broken(argv: list[str], *, held: list[int] = tries, bad: int = fails, **kw: Any) -> Any:
            held[0] += " rm -f " in argv[-1]
            return done(code=255) if " rm -f " in argv[-1] and held[0] <= bad else run(argv, **kw)

        monkeypatch.setattr(subprocess, "run", broken)
        assert (
            ops.handover_matter(seat, owed_id=ROW, number="Zebra", id="m")["error"] == "no_payload"
        )  # the call's own answer, unhidden
        monkeypatch.setattr(subprocess, "run", run)
        assert tries == [2] and any("left" in line for line in said) == left
        assert "Zebra" not in "".join(said) and ROW not in "".join(said)
