"""What was placed in the seat's /tmp for one command, when taking it away fails. Every value is invented."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from eight.plumbing import ops
from eight.plumbing import seat as real
from eight.tests.plumbing.fake_seat import ROW
from eight.tests.plumbing.test_seat import Wire, done
from eight.tests.plumbing.test_seat import seat as seat, wire as wire


def test_words_left_on_the_seat_are_taken_away_again_and_said(
    seat: real.RealSeat, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    seat.log = said.append
    record = {"owed_id": ROW, "form": "answer", "files": [], "message": "Invented words."}
    for fails, left in ((1, False), (9, True)):
        tries, run = [0], wire.run
        said.clear()

        def broken(argv: list[str], *, held: list[int] = tries, bad: int = fails, **kw: Any) -> Any:
            held[0] += " rm -f " in argv[-1]
            return done(code=255) if " rm -f " in argv[-1] and held[0] <= bad else run(argv, **kw)

        monkeypatch.setattr(subprocess, "run", broken)
        assert ops.handover_deliver(seat, record=record)["error"] == "no_payload"  # the call's own answer, unhidden
        monkeypatch.setattr(subprocess, "run", run)
        assert tries == [2] and any("left" in line for line in said) == left
        assert "Invented" not in "".join(said) and ROW not in "".join(said)
