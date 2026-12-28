"""A past request's words, once the seat's request index has let them go, are read from the
request email itself (readiness_rebuild ``_index``, seat_answers ``op_request_mail``). Invented ids and words.

WHY (2026-12-14): every past row of a lane that keeps no copy of the words skipped ``envelope_no_request_words``. The index
nulls a request's words 7 days after it came, and only the drafting ledger keeps a copy (``request_words``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_rebuild, seat_answers

JOB = "01JLISTINVENTED0000000001A"
WORDS = "Please send the litigation status list for our open cases (invented)."
LANE = "litigation"


class Seat:
    def __init__(self, repo: Path, index_text: str = "", mail: bool = True) -> None:
        firm = repo / "operator" / "customers" / "example-firm"
        firm.mkdir(parents=True)
        (firm / "customer.yaml").write_text(
            "self_initiation:\n  document_library:\n    operator_matter:\n      number: LIB-0001\n"
        )
        self.repo, self.slug = repo, "example-firm"
        self.index_text, self.mail, self.asked = index_text, mail, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(op)
        if op in ("litigation_envelope", "kept_envelope"):
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            return {"ok": True, "job_id": JOB, "trigger": "request", "requester": "a@firm.example",
                    "request_ref": "<req-invented@firm.example>", "scope_json": '{"all": true}', "report": None,
                    "file_to_matter_id": "11111111-2222-3333-4444-555555555555", "folder_name": "Status Lists",
                    "reassign_json": None, "asked_json": "{}", "state": "delivered"}  # fmt: skip
        if op == "request_text":
            return {"ok": True, "text": self.index_text} if self.index_text else {"ok": False, "error": "no_request"}
        if op == "request_mail":
            return {"ok": True, "text": WORDS, "subject": "Status list (invented)"} if self.mail else {
                "ok": False, "error": "request_not_found"}  # fmt: skip
        return {"ok": False, "error": "no_such_op"}


def _door(seat: Seat) -> readiness_rebuild.RebuiltEnvelope:
    return readiness_rebuild.RebuiltEnvelope(seat, JOB, {"job": JOB}, "", revise=False, lane=LANE)


def test_a_request_whose_index_words_are_gone_is_rebuilt_from_the_request_email(tmp_path: Path) -> None:
    seat = Seat(tmp_path)
    door = _door(seat)
    got = door(readiness_rebuild.lanes()[LANE].op, {"job": JOB})
    assert door.rebuilt == "from_record" and got["job"]["request_text"] == WORDS
    assert seat.asked.count("request_mail") == 1  # read once, by the request's own reference


def test_the_index_is_read_first_and_the_mailbox_only_when_it_has_no_words(tmp_path: Path) -> None:
    seat = Seat(tmp_path, index_text="the words the index still holds")
    got = _door(seat)(readiness_rebuild.lanes()[LANE].op, {"job": JOB})
    assert got["job"]["request_text"] == "the words the index still holds" and "request_mail" not in seat.asked


def test_with_neither_the_rebuild_still_says_no_request_words(tmp_path: Path) -> None:
    door = _door(Seat(tmp_path, mail=False))
    door(readiness_rebuild.lanes()[LANE].op, {"job": JOB})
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
