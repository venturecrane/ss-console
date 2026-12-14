"""A formatting revision code proved needs nothing ends on the seat answered: the unchanged files, read back by id,
recorded as the delivery with no delivery email, and one fixed line sent once in the request's thread
(seat_answered.py, 2026-12-14). Invented ids and hashes only."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import format_answer
from workrunner_adapters import seat_answered, seat_calls, seat_job
from workrunner_adapters.seat_revise import KEPT

REPO = Path(__file__).resolve().parents[3]
JOB = "job-answer-1"
SHA_A, SHA_B = "a" * 64, "b" * 64
CODES = ["format_already_caption_spacing", format_answer.END]
TEXT = "The caption's line spacing is already as you asked.\n\nThe documents are unchanged, so nothing new was filed."


class Seat:
    """A seat that answers each call as told (``answers``: op -> answer or list of answers in turn)."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        got = self.answers.get(op, {"ok": True})
        if callable(got):
            return got(args)
        if isinstance(got, list):
            return got.pop(0) if len(got) > 1 else got[0]
        return got

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]


def _read_sha(shas: dict[str, str]) -> Any:
    return lambda args: {"ok": True, "sha256": shas[args["file_id"]], "folder_id": "folder-1", "name": "x"}


def _home(tmp_path: Path) -> Path:
    home = tmp_path / JOB
    (home / "inputs").mkdir(parents=True)
    files = {
        "file-1": {"name": "Brief.docx", "base_sha256": SHA_A, "bytes": 4100, "role": "draft"},
        "file-2": {"name": "Brief - attorney notes.docx", "base_sha256": SHA_B, "bytes": 900, "role": "attorney_notes"},
    }
    (home / "inputs" / KEPT).write_text(json.dumps({"folder_id": "folder-1", "files": files}))
    kept = {"codes": CODES, "matter_id": "m-1", "message_ref": "<request@mail.firm.example>",
            "kind": "mediation_brief", "version": 3}  # fmt: skip
    (home / seat_answered.ANSWERED).write_text(json.dumps(kept))
    return home


def _answering(**more: Any) -> Seat:
    base: dict[str, Any] = {
        "read_sha": _read_sha({"file-1": SHA_A, "file-2": SHA_B}),
        "deliver": lambda a: {"ok": True, "digest": "d1"} if a["confirm"] is None else {"ok": True},
        "ask": lambda a: {"ok": True, "digest": "n1"} if a["confirm"] is None else {"ok": True, "asked": "sent"},
    }
    return Seat(**{**base, **more})


def test_an_answered_job_records_the_unchanged_files_without_the_email_and_sends_one_fixed_line(tmp_path: Path) -> None:
    home = _home(tmp_path)
    seat = _answering()
    assert seat_job.finish_delivery(seat, home, JOB) == "delivered"
    assert seat.ops() == ["read_sha", "read_sha", "stop", "deliver", "deliver", "ask", "ask"]
    delivers = [a for op, a in seat.calls if op == "deliver"]
    assert all(a["notify"] is False for a in delivers)  # recorded, no delivery email: the line below is the reply
    assert delivers[1]["confirm"] == "d1"
    record = delivers[0]["record"]
    assert record["folder_id"] == "folder-1"
    assert record["files"] == [
        {"file_id": "file-1", "name": "Brief.docx", "bytes": 4100, "sha256": SHA_A, "role": "draft", "revises": "file-1"},
        {"file_id": "file-2", "name": "Brief - attorney notes.docx", "bytes": 900, "sha256": SHA_B,
         "role": "attorney_notes", "revises": "file-2"},
    ]  # fmt: skip
    assert seat_job.record_problem(record["files"], revision=True) is None  # the recorder's own rule takes it
    asks = [a for op, a in seat.calls if op == "ask"]
    assert [a["text"] for a in asks] == [TEXT, TEXT] and asks[1]["confirm"] == "n1"
    assert asks[0]["request_ref"] == "<request@mail.firm.example>"
    assert "file" not in seat.ops() and "file_version" not in seat.ops()  # nothing filed
    assert json.loads((home / "delivered.json").read_text())["answered"] is True


@pytest.mark.parametrize(
    ("read_sha", "ending"),
    [
        (lambda a: {"ok": False, "error": "not_readable"}, "answer_read_back_failed"),
        (lambda a: {"ok": True, "sha256": "c" * 64}, "answer_file_changed"),
        (lambda a: {"ok": True, "sha256": None}, "answer_read_back_failed"),
    ],
)
def test_a_file_not_read_back_as_the_revision_read_it_is_never_recorded(
    tmp_path: Path, read_sha: Any, ending: str
) -> None:
    seat = _answering(read_sha=read_sha)
    assert seat_job.finish_delivery(seat, _home(tmp_path), JOB) == ending
    assert set(seat.ops()) == {"read_sha"}  # no stop, no record, no line


@pytest.mark.parametrize(
    ("live", "ending", "sends"),
    [
        ({"ok": False, "error": "note_refused"}, "answer_note_refused", 2),
        ({"ok": True, "asked": "unknown"}, "answer_unknown", 1),  # attempted: never sent again
        ({"ok": True, "asked": "already_sent"}, "delivered", 1),
    ],
)
def test_a_line_not_sent_ends_for_smd_with_its_outcome(
    tmp_path: Path, live: dict[str, Any], ending: str, sends: int
) -> None:
    seat = _answering(ask=lambda a: {"ok": True, "digest": "n1"} if a["confirm"] is None else live)
    assert seat_job.finish_delivery(seat, _home(tmp_path), JOB) == ending
    assert [a["confirm"] for op, a in seat.calls if op == "ask"] == [None, *["n1"] * sends]


def test_a_refused_record_ends_with_the_recorders_code_and_sends_nothing(tmp_path: Path) -> None:
    seat = _answering(deliver=lambda a: {"ok": False, "error": "deliver_exit_2"})
    assert seat_job.finish_delivery(seat, _home(tmp_path), JOB) == "deliver_deliver_exit_2"
    assert "ask" not in seat.ops()


def test_a_job_with_filings_delivers_as_before_with_the_email(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    (home / "filed.json").write_text(json.dumps({"0": {"file_id": "new-1", "name": "Brief.docx", "sha256": SHA_A,
                                                       "bytes": 1, "role": "draft", "folder_id": "folder-1"}}))  # fmt: skip
    seat = _answering()
    seat_job.finish_delivery(seat, home, JOB)
    assert "ask" not in seat.ops() and all("notify" not in a for op, a in seat.calls if op == "deliver")


def test_the_answer_is_read_from_the_finished_jobs_check_result() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE step_results (job_id INTEGER, step TEXT, generation INTEGER, result_json TEXT)")
    assert seat_answered.codes_of(conn, 1) == []
    conn.execute("INSERT INTO step_results VALUES (1, 'check', 0, ?)", (json.dumps({"documents": []}),))
    assert seat_answered.codes_of(conn, 1) == []
    conn.execute("INSERT INTO step_results VALUES (1, 'check', 1, ?)", (json.dumps({format_answer.KEY: CODES}),))
    assert seat_answered.codes_of(conn, 1) == CODES


def test_a_code_with_no_fixed_sentence_is_never_sent(tmp_path: Path) -> None:
    home = _home(tmp_path)
    kept = json.loads((home / seat_answered.ANSWERED).read_text())
    (home / seat_answered.ANSWERED).write_text(json.dumps({**kept, "codes": ["format_already_made_up"]}))
    seat = _answering()
    assert seat_job.finish_delivery(seat, home, JOB) == "answer_unknown_code"
    assert seat.calls == []


def test_the_recorder_is_asked_for_the_email_unless_told_not_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """op_deliver's ``notify`` defaults on: every caller before this one is unchanged."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    argvs: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        argvs.append(argv)
        return subprocess.CompletedProcess(argv, 0, b'{"digest": "d1"}', b"")

    monkeypatch.setattr(seat, "_root", root)
    seat("deliver", {"job": JOB, "record": {"folder_id": "f"}, "confirm": None})
    seat("deliver", {"job": JOB, "record": {"folder_id": "f"}, "confirm": None, "notify": False})
    runs = [a for a in argvs if "jobs.drafting.deliver_by_smd" in a]
    assert "--notify" in runs[0] and "--notify" not in runs[1]


def test_the_runner_keeps_the_answer_with_the_thread_to_send_it_in(tmp_path: Path) -> None:
    job = {"job_id": JOB, "matter_id": "m-1", "message_ref": "<request@mail.firm.example>"}
    seat_answered.keep(tmp_path, CODES, job, "mediation_brief")
    kept = json.loads((tmp_path / seat_answered.ANSWERED).read_text())
    assert kept["codes"] == CODES and kept["message_ref"] == job["message_ref"] and kept["matter_id"] == "m-1"
    assert kept["kind"] == "mediation_brief" and kept["version"]
