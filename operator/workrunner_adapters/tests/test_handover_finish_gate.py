"""The finish's gates (handover_finish ``finish_handover``): code's check (check.json) is required of a firm's job
request only, the other hand-over reasons finishing as before; and nothing stopping the first filing is found
before the finish's folder is made. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import finish_from, handover_finish, handover_staged

OWED = "01JF1N1SHGATE0000000000000"
SHA = "e" * 64
MANIFEST = {
    "matter_id": "m-77",
    "filings": [{"kind": "new", "name": "Invented Letter.docx", "sha256": SHA, "bytes": 5, "kept": "letter.docx",
                 "dry_file_id": "held-1", "folder_name": "Invented Folder"}],
}  # fmt: skip


class Seat:
    def __init__(self, reason: str) -> None:
        self.reason, self.ops = reason, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_row":
            return {"ok": True, "row": {"id": OWED, "reason": self.reason, "matter_id": "m-77"}}
        if op == "file":
            return {"ok": True, "folder_id": "fo-1", "file_id": "fi-1", "name": args["name"], "bytes": 5, "sha256": SHA}
        if op == "handover_deliver":
            return {"ok": True, "reply": "sent"}
        return {"ok": True}


@pytest.fixture
def staged(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(tmp_path / "inbox"))
    home, out = tmp_path / OWED, tmp_path / OWED / "staged"
    (out / "filed").mkdir(parents=True)
    (out / "filed" / "letter.docx").write_bytes(b"inven")
    (out / "record.json").write_text(json.dumps({"files": [{"file_id": "held-1", "name": "Invented Letter.docx"}]}))
    monkeypatch.setattr(finish_from, "check_outputs", lambda _o, _out: json.loads(json.dumps(MANIFEST)))
    return home, out


def _finish(staged: tuple[Path, Path], seat: Seat) -> str:
    home, out = staged
    return handover_finish.finish_handover(OWED, out=out, home=home, seat=seat, claims=home.parent / "claims")


def test_a_staged_job_stopped_row_finishes_without_a_check_file(staged) -> None:
    """FALSIFIER: require check.json of every row and a job_stopped row (staged by handover_staged.stage, which
    writes none) is refused forever."""
    seat = Seat("job_stopped")
    assert _finish(staged, seat) == "delivered"
    assert seat.ops.count("file") == 1 and seat.ops.count("handover_deliver") == 1


def test_a_request_row_files_only_what_codes_check_passed(staged) -> None:
    home, _out = staged
    seat = Seat("request")
    assert _finish(staged, seat) == "finish_not_checked" and "file" not in seat.ops
    (home / handover_finish.CHECK_JSON).write_text(json.dumps({"ok": True, "sha256": ["f" * 64]}))
    assert _finish(staged, seat) == "finish_not_checked"  # passed other bytes than these
    (home / handover_finish.CHECK_JSON).write_text(json.dumps({"ok": True, "sha256": [SHA]}))
    assert _finish(staged, seat) == "delivered"


def test_a_refusal_before_the_first_filing_begins_no_finish(staged, monkeypatch) -> None:
    """FALSIFIER: make finish/ before before_filing and the stage step reads the row as finish_begun forever."""
    home, _out = staged
    monkeypatch.setattr(finish_from, "before_filing", lambda *_a: "revise_delivered_changed")
    assert _finish(staged, Seat("job_stopped")) == "revise_delivered_changed"
    assert not (home / handover_staged.FINISH_HOME).exists()


def test_a_finish_never_runs_while_a_stage_holds_the_rows_lock(staged) -> None:
    """FALSIFIER: take no lock and a finish reads check.json and the staged files while a stage rewrites them."""
    import fcntl

    home, _out = staged
    home.mkdir(parents=True, exist_ok=True)
    seat = Seat("job_stopped")
    with open(home / handover_finish.STAGE_LOCK, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # a stage writing its result
        assert _finish(staged, seat) == "finish_stage_running"
        assert seat.ops == [] and not (home / handover_staged.FINISH_HOME).exists()
    assert _finish(staged, seat) == "delivered"  # released: the finish goes on
