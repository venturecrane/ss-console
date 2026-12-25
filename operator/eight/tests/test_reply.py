"""The one reply, and the endings that send none. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eight import reply, save
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, ROW, FakeSeat

RECORD = {"owed_id": ROW, "form": "answer", "files": [], "answer": [], "message": "Four."}


@pytest.mark.parametrize("when", [BEFORE, AFTER])
def test_a_try_with_no_answer_is_asked_again_with_the_record_kept_first(tmp_path: Path, when: str) -> None:
    seat = FakeSeat()
    seat.fail(when, "connection_reset_error", "handover_deliver")
    with pytest.raises(save.Stop) as stopped:
        reply.deliver(tmp_path, seat, RECORD)
    assert stopped.value.code == "seat_error_connection_reset_error"
    assert json.loads((tmp_path / save.SENT).read_text()) == RECORD
    reply.deliver(tmp_path, seat, {**RECORD, "message": "Other words."})
    assert [r["message"] for r in seat.replies] == ["Four."]


def test_the_endings_that_send_nothing() -> None:
    for answered_by, form in (("", "nothing_asked"), ("m-9", "already_answered")):
        seat = FakeSeat()
        reply.quiet(seat, ROW, answered_by)
        assert seat.deliveries[ROW]["form"] == form and not seat.replies
    seat = FakeSeat()
    assert [reply.end(seat, ROW, "needs_firm_input") for _ in range(2)] == [True, False] and not seat.replies
