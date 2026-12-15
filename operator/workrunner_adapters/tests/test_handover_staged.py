"""A STAGED hand-over (handover_staged.py): every step runs, nothing is filed and no reply is sent, and the
finish (finish_from.py, lane ``handover``) files it once and replies once. Through the REAL runner on
``as_asked`` with test_handover_job's fake seat and scripted agent; every value is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner.standins.worker import StandinWorker
from workrunner_adapters import finish_from, hand_closed, handover_job, handover_staged
from workrunner_adapters.tests.test_handover_job import ANSWER, OWED, REVISION, FakeSeat, _agent


class FinishSeat(FakeSeat):
    """The fake seat with a delivered file that reads back as the bytes the staged run read it at."""

    def __init__(self, base: str) -> None:
        super().__init__(delivered=True)
        self.base = base

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "read_sha":
            self.ops.append(op)
            return {"ok": True, "sha256": self.base, "folder_id": "fo-1"}
        return super().__call__(op, args)


def _base(out: Path) -> str:
    return str(json.loads((out / "dry-manifest.json").read_text())["filings"][0]["base_sha256"])


@pytest.fixture(autouse=True)
def _inbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    inbox = tmp_path / "inbox"
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(inbox))
    return inbox


def _run(tmp: Path, seat: FakeSeat, results: dict[str, Any], mode: str) -> str:
    return handover_job.run_job(
        OWED,
        home_root=tmp / "workrunner",
        seat=seat,
        make_worker=lambda: StandinWorker(_agent(results)),
        pack="law_ca",
        cap_usd=20.0,
        file_mode=mode,
    )


def _staged(tmp: Path) -> dict[str, Any]:
    return json.loads((tmp / "workrunner" / OWED / "staged" / "staged.json").read_text())


def test_a_staged_revision_holds_its_filing_and_never_files_or_replies(tmp_path: Path, _inbox: Path) -> None:
    """FALSIFIER: live, this run files one new version and records the delivery (the seat sends the reply)."""
    seat = FakeSeat(delivered=True)
    assert _run(tmp_path, seat, REVISION, handover_staged.STAGED) == handover_staged.ENDING
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    assert seat.record is None and seat.ended == ""
    staged = _staged(tmp_path)
    (held,) = staged["files"]
    assert held["kind"] == "version" and held["target"] == "fi-0" and len(held["sha256"]) == 64
    assert staged["record"]["form"] == "revision" and "new version" in staged["reply"]
    kept = tmp_path / "workrunner" / OWED / "staged" / "filed" / held["name"]
    assert hashlib.sha256(kept.read_bytes()).hexdigest() == held["sha256"]
    assert not (tmp_path / "workrunner" / OWED / "delivered.json").exists()
    (task,) = _inbox.glob(f"pending-*-{OWED}.md")
    assert "--finish-from" in task.read_text() and staged["finish"] in task.read_text()
    # Offered again: nothing runs, nothing is sent, and no second task is left.
    again = FakeSeat(delivered=True)
    assert _run(tmp_path, again, REVISION, handover_staged.STAGED) == handover_staged.ENDING
    assert again.ops == [] and len(list(_inbox.glob("pending-*.md"))) == 1


def test_a_staged_answer_keeps_the_reply_code_would_send_and_sends_nothing(tmp_path: Path) -> None:
    seat = FakeSeat()
    assert _run(tmp_path, seat, ANSWER, handover_staged.STAGED) == handover_staged.ENDING
    assert "handover_deliver" not in seat.ops and seat.record is None
    staged = _staged(tmp_path)
    assert staged["files"] == [] and "March 4, 2025" in staged["reply"]


def test_live_files_and_delivers_as_today(tmp_path: Path) -> None:
    seat = FakeSeat(delivered=True)
    assert _run(tmp_path, seat, REVISION, handover_staged.LIVE) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 1
    assert not (tmp_path / "workrunner" / OWED / "staged").exists()


def _registry(tmp: Path, handover: Any) -> Path:
    d = tmp / "repo" / "operator" / "ops-machine"
    d.mkdir(parents=True, exist_ok=True)
    entry: dict[str, Any] = {"seat_app": "hermes-example"}
    if handover is not None:
        entry["handover"] = handover
    (d / "workspaces.json").write_text(json.dumps({"workspaces": {"example": entry}}))
    return tmp / "repo"


@pytest.mark.parametrize(
    ("handover", "mode"),
    [
        (None, "staged"),
        ({"reasons": ["job_stopped"]}, "staged"),
        ({"file": "staged"}, "staged"),
        ({"file": "Live"}, "staged"),
        ({"file": "live"}, "live"),
    ],
)
def test_only_an_explicit_live_files_and_a_missing_key_is_staged(tmp_path: Path, handover: Any, mode: str) -> None:
    assert handover_staged.file_mode(_registry(tmp_path, handover), "hermes-example") == mode
    assert handover_staged.file_mode(_registry(tmp_path, {"file": "live"}), "hermes-other") == "staged"
    assert handover_staged.file_mode(tmp_path / "nowhere", "hermes-example") == "staged"


def test_the_shipped_registry_stages_the_firm_workspace() -> None:
    repo = Path(__file__).resolve().parents[3]
    assert handover_staged.file_mode(repo, "hermes-ashton-price") == "staged"


def test_the_finish_files_once_and_replies_once(tmp_path: Path) -> None:
    assert _run(tmp_path, FakeSeat(delivered=True), REVISION, handover_staged.STAGED) == handover_staged.ENDING
    out, root = tmp_path / "workrunner" / OWED / "staged", tmp_path / "workrunner"
    seat = FinishSeat(_base(out))
    claims = tmp_path / "claims"
    assert finish_from.finish(OWED, out=out, home_root=root, seat=seat, claims=claims) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 1
    assert seat.record is not None
    (filed,) = seat.record["files"]
    assert filed["file_id"] == "fi-0" and filed["sha256"] == _staged(tmp_path)["files"][0]["sha256"]
    again = FinishSeat(_base(out))
    assert finish_from.finish(OWED, out=out, home_root=root, seat=again, claims=claims) == "already_delivered"
    assert again.ops == []


def test_the_finish_refuses_changed_outputs_and_an_open_claim(tmp_path: Path) -> None:
    assert _run(tmp_path, FakeSeat(delivered=True), REVISION, handover_staged.STAGED) == handover_staged.ENDING
    out, root = tmp_path / "workrunner" / OWED / "staged", tmp_path / "workrunner"
    claims = tmp_path / "claims"
    claims.mkdir()
    (claims / f"{OWED}.json").write_text(json.dumps({"state": "running"}))
    seat = FinishSeat(_base(out))
    assert finish_from.finish(OWED, out=out, home_root=root, seat=seat, claims=claims) == "finish_claim_open:running"
    (claims / f"{OWED}.json").write_text(json.dumps({"state": "done"}))
    (held,) = list((out / "filed").iterdir())
    held.write_bytes(b"changed")
    assert finish_from.finish(OWED, out=out, home_root=root, seat=seat, claims=claims) == "finish_filed_changed"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)


def test_a_row_delivered_by_hand_is_closed_on_the_workspace(tmp_path: Path, _inbox: Path) -> None:
    """hand_closed: the could-not run's own open help request cancelled and its waiting task set aside; run
    twice, nothing is left to close."""
    out = _run(tmp_path, FakeSeat(), {"outcome": "could_not", "could_not": {"code": "legal_judgment_needed"}}, "live")
    assert out == "could_not:legal_judgment_needed"
    _inbox.mkdir(parents=True, exist_ok=True)
    (_inbox / f"pending-20310304T100000-{OWED}.md").write_text("task\n")
    root = tmp_path / "workrunner"
    assert hand_closed.close(OWED, home_root=root, inbox=_inbox, why="delivered_by_hand") == {"help": 1, "tasks": 1}
    assert list(_inbox.glob("pending-*.md")) == [] and (_inbox / f"closed-pending-20310304T100000-{OWED}.md").exists()
    assert json.loads((root / OWED / "closed.json").read_text())["why"] == "delivered_by_hand"
    assert hand_closed.close(OWED, home_root=root, inbox=_inbox, why="delivered_by_hand") == {"help": 0, "tasks": 0}
