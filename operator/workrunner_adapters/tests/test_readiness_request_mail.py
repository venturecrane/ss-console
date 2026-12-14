"""A past demand or records request's words, once the seat's request index has let them go, are read from the
request email itself (readiness_rebuild ``_index``, seat_answers ``op_request_mail``). Invented ids and words.

WHY (2026-12-14): every past demand row and 5 of 6 records rows skipped ``envelope_no_request_words``. The index
nulls a request's words 7 days after it came, and only the drafting ledger keeps a copy (``request_words``).
"""

from __future__ import annotations

from typing import Any

from workrunner_adapters import readiness_rebuild, seat_answers

JOB = "01JDEMANDINVENTED000000001"
WORDS = "Please draft the policy-limits demand for our client (invented)."


class Seat:
    def __init__(self, index_text: str = "", mail: bool = True) -> None:
        self.index_text, self.mail, self.asked = index_text, mail, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(op)
        if op in ("demand_envelope", "records_envelope", "kept_envelope"):
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            return {"ok": True, "job_id": JOB, "matter_id": "11111111-2222-3333-4444-555555555555",
                    "matter_number": "24-0001", "file_to_matter_id": None, "requester": "a@firm.example",
                    "request_ref": "<req-invented@firm.example>", "message_ref": "AAMkAGI2invented",
                    "trigger": "request", "ack": "turn", "state": "delivered"}  # fmt: skip
        if op == "request_text":
            return {"ok": True, "text": self.index_text} if self.index_text else {"ok": False, "error": "no_request"}
        if op == "request_mail":
            return {"ok": True, "text": WORDS, "subject": "Demand (invented)"} if self.mail else {
                "ok": False, "error": "request_not_found"}  # fmt: skip
        return {"ok": False, "error": "no_such_op"}


def _door(seat: Seat, lane: str) -> readiness_rebuild.RebuiltEnvelope:
    return readiness_rebuild.RebuiltEnvelope(seat, JOB, {"job": JOB}, "", revise=False, lane=lane)


def test_a_demand_whose_index_words_are_gone_is_rebuilt_from_the_request_email() -> None:
    seat = Seat()
    door = _door(seat, "demand")
    got = door(readiness_rebuild.lanes()["demand"].op, {"job": JOB})
    assert door.rebuilt == "from_record" and got["job"]["request_text"] == WORDS
    assert seat.asked.count("request_mail") == 1  # read once, by the request's own reference


def test_a_records_request_gets_its_words_and_its_subject_from_the_request_email() -> None:
    door = _door(Seat(), "records")
    got = door(readiness_rebuild.lanes()["records"].op, {"job": JOB})
    assert got["job"]["request_text"] == WORDS and got["job"]["subject"] == "Demand (invented)"


def test_the_index_is_read_first_and_the_mailbox_only_when_it_has_no_words() -> None:
    seat = Seat(index_text="the words the index still holds")
    got = _door(seat, "demand")(readiness_rebuild.lanes()["demand"].op, {"job": JOB})
    assert got["job"]["request_text"] == "the words the index still holds" and "request_mail" not in seat.asked


def test_with_neither_the_rebuild_still_says_no_request_words() -> None:
    door = _door(Seat(mail=False), "demand")
    door(readiness_rebuild.lanes()["demand"].op, {"job": JOB})
    assert door.rebuilt == "no_request_words"


def test_the_seat_op_gives_the_words_and_subject_and_refuses_an_empty_answer(monkeypatch: Any) -> None:
    class Ops(seat_answers.AnswerOps):
        layout: dict[str, str] = {}

        def __init__(self, answer: dict[str, Any]) -> None:
            self.answer = answer

        def _answers(self, *args: str) -> dict[str, Any]:
            assert args[0] == "request"
            return self.answer

    good = Ops({"ok": True, "messages": [], "request": {"subject": "S", "text": WORDS}})
    assert good.op_request_mail("<r@firm.example>") == {"ok": True, "text": WORDS, "subject": "S"}
    assert Ops({"ok": False, "error": "request_not_found"}).op_request_mail("<r@x>")["error"] == "request_not_found"
    assert Ops({"ok": True, "request": {"text": "  "}}).op_request_mail("<r@x>")["ok"] is False
    assert Ops({}).op_request_mail("") == {"ok": False, "error": "bad_ref"}
