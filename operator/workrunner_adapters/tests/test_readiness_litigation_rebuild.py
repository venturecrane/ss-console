"""A past litigation job's envelope rebuilt from its ledger row (readiness_rebuild ``_litigation``). Invented values.

WHY (2026-12-14): all 8 litigation seat ledger rows skipped the readiness replay ``envelope_not_rebuilt:litigation``.
The ledger keeps what the broker resolved at submit (trigger, requester, reference, the resolved scope, where it
filed, the report); the library matter's number is the firm's authored config; a scheduled list's words are fixed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_rebuild, readiness_sweep
from workspace_broker.litigation_verbs import SCHEDULED_TEXT

JOB = "01JLITIGATIONINVENTED00001"
LIBRARY = "LIB-0001"
FILE_TO = "11111111-2222-3333-4444-555555555555"


class Seat:
    def __init__(self, repo: Path, row: dict[str, Any], words: str = "") -> None:
        self.repo, self.slug, self.row, self.words, self.asked = repo, "example-firm", row, words, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append((op, args))
        if op in ("litigation_envelope", "kept_envelope"):
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            return {"ok": True, "job_id": JOB, **self.row}
        if op == "request_text":
            return {"ok": True, "text": self.words} if self.words else {"ok": False, "error": "no_request"}
        if op == "litigation_inputs":
            return {"ok": True, "job": {"kind": "litigation"}}
        return {"ok": False, "error": "no_such_op"}


def _repo(tmp_path: Path, number: str | None = LIBRARY) -> Path:
    firm = tmp_path / "repo" / "operator" / "customers" / "example-firm"
    firm.mkdir(parents=True)
    lib = f"self_initiation:\n  document_library:\n    operator_matter:\n      number: {number}\n" if number else ""
    (firm / "customer.yaml").write_text(lib + "slug: example-firm\n")
    return tmp_path / "repo"


def _row(**over: Any) -> dict[str, Any]:
    return {"trigger": "scheduled", "requester": "admin@firm.example", "request_ref": "scheduled:2026-12-01",
            "scope_json": '{"all": true}', "file_to_matter_id": FILE_TO, "folder_name": "Status Lists",
            "report": None, "reassign_json": None, "asked_json": "{}", "state": "delivered",
            **over}  # fmt: skip


def _rebuild(seat: Seat) -> tuple[readiness_rebuild.RebuiltEnvelope, dict[str, Any]]:
    door = readiness_rebuild.RebuiltEnvelope(seat, JOB, {"job": JOB}, "", revise=False, lane="litigation")
    return door, door("litigation_envelope", {"job": JOB})


def test_a_scheduled_status_list_is_rebuilt_with_its_fixed_words_and_the_firms_library(tmp_path: Path) -> None:
    door, got = _rebuild(Seat(_repo(tmp_path), _row()))
    assert door.rebuilt == "from_record", door.rebuilt
    job = got["job"]
    assert job["kind"] == "litigation" and job["job_id"] == JOB and job["request_text"] == SCHEDULED_TEXT
    assert (job["file_to_matter_number"], job["file_to_matter_id"]) == (LIBRARY, FILE_TO)
    assert job["scope"] == {"all": True} and "litigation" in readiness_sweep.rebuilt_lanes()


def test_a_requested_deadlines_report_takes_its_words_and_what_was_asked_from_the_row(tmp_path: Path) -> None:
    row = _row(trigger="request", request_ref="<req-invented@firm.example>", report="deadlines",
               asked_json='{"workbooks": ["statute"]}')  # fmt: skip
    door, got = _rebuild(Seat(_repo(tmp_path), row, words="Please send the deadlines report for discovery."))
    assert door.rebuilt == "from_record", door.rebuilt
    assert got["job"]["report"] == "deadlines" and got["job"]["workbooks"] == ["statute"]


def test_a_requested_court_paper_list_keeps_its_columns(tmp_path: Path) -> None:
    row = _row(trigger="request", request_ref="<req-invented@firm.example>", asked_json='{"columns": "court"}')
    door, got = _rebuild(Seat(_repo(tmp_path), row, words="Send me the list."))
    assert door.rebuilt == "from_record" and got["job"]["columns"] == "court", door.rebuilt


@pytest.mark.parametrize(
    ("row", "number", "code"),
    [
        (_row(report="discovery12"), LIBRARY, "envelope_scheduled_text_unrecorded"),
        (_row(asked_json='{"columns": "court"}'), LIBRARY, "envelope_scheduled_text_unrecorded"),
        (
            _row(trigger="request", request_ref="<r@firm.example>", asked_json=None),
            LIBRARY,
            "envelope_report_unrecorded",
        ),
        (_row(), None, "envelope_library_unauthored"),
        (_row(scope_json="not json"), LIBRARY, "envelope_invalid"),
    ],
    ids=[
        "scheduled-words-smd-wrote",
        "scheduled-columns-smd-wrote",
        "a-request-before-the-row-kept-it",
        "no-library",
        "bad-scope",
    ],
)
def test_what_the_row_cannot_say_is_named_never_guessed(tmp_path: Path, row: dict, number: str | None,
                                                        code: str) -> None:  # fmt: skip
    door, got = _rebuild(Seat(_repo(tmp_path, number), row, words="Send me the list."))
    assert door.rebuilt == code and got == {"ok": False, "error": code}


def test_the_rebuilt_envelope_reaches_the_seats_dry_inputs_read(tmp_path: Path) -> None:
    seat = Seat(_repo(tmp_path), _row())
    door, got = _rebuild(seat)
    assert door("litigation_inputs", {"job": JOB, "with_state": True})["ok"]
    ((op, args),) = [a for a in seat.asked if a[0] == "litigation_inputs"]
    assert args == {"job": JOB, "with_state": True, "dry": True, "envelope": got["job"]}
