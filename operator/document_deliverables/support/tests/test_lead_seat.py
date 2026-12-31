"""The workspace's half of a lead's quiet endings (lead_seat.py). The seat is a stand-in; every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.support import lead_seat

ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"


class Seat:
    def __init__(self, row: dict[str, Any], said: dict[str, Any] | None = None) -> None:
        self.row, self.said, self.calls = row, said or {"ok": True}, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        return self.row if op == "handover_row" else self.said


def test_a_row_is_closed_as_nothing_asked_on_a_seat_that_takes_it() -> None:
    seat = Seat({"ok": True, "row": {}, "supports": ["message", "nothing_asked"]})
    assert lead_seat.nothing_asked(seat, ROW) == "ok"
    assert seat.calls[-1] == ("handover_deliver", {"record": {"owed_id": ROW, "form": "nothing_asked"}})


def test_a_seat_that_does_not_know_the_form_is_never_asked_it() -> None:
    """FALSIFIER: ask an older seat and it answers ``nothing_filed``, a code that tells the lead nothing."""
    for row in ({"ok": True, "supports": ["message", "already_answered"]}, {"ok": True}):
        seat = Seat(row)
        assert lead_seat.nothing_asked(seat, ROW) == "nothing_asked_not_taken"
        assert [op for op, _a in seat.calls] == ["handover_row"]


def test_the_seats_refusal_and_a_row_it_no_longer_gives_come_back_as_their_codes() -> None:
    takes = {"ok": True, "supports": ["nothing_asked"]}
    assert lead_seat.nothing_asked(Seat(takes, {"ok": False, "error": "asks_a_question"}), ROW) == "asks_a_question"
    assert lead_seat.nothing_asked(Seat({"ok": False, "error": "already_delivered"}), ROW) == "already_delivered"


def test_a_sentence_the_seat_owes_and_did_not_send_is_never_ok() -> None:
    """FALSIFIER: the seat's ``reply`` unread, a rule taken was never said to the person who stated it."""
    takes = {"ok": True, "supports": ["nothing_asked"]}
    for said, want in (("none", "ok"), ("sent", "ok"), ("already_sent", "ok"), ("failed", "reply_failed")):
        assert lead_seat.nothing_asked(Seat(takes, {"ok": True, "reply": said}), ROW) == want


def test_a_row_whose_finish_filed_something_is_never_closed_unannounced(tmp_path: Path) -> None:
    from document_deliverables.support.finish_from import FINISH_FILED
    from document_deliverables.support.handover_staged import FINISH_HOME

    (tmp_path / FINISH_HOME).mkdir(parents=True)
    (tmp_path / FINISH_HOME / FINISH_FILED).write_text(json.dumps({"f": 1}))
    seat = Seat({"ok": True, "supports": ["nothing_asked"]})
    assert lead_seat.nothing_asked(seat, ROW, tmp_path) == "filed_needs_reply" and seat.calls == []
