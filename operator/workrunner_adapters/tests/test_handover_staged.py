"""A STAGED hand-over (handover_staged.py): every step runs, nothing is filed and no reply is sent, and the
finish (handover_finish.py, through finish_from.py lane ``handover``) files it once and replies once. Through
the REAL runner on ``as_asked`` with test_handover_job's fake seat and scripted agent; every value is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner.standins.worker import StandinWorker
from workrunner_adapters import finish_from, hand_closed, handover_job, handover_route, handover_staged
from workrunner_adapters.tests.test_handover_job import ANSWER, OWED, REVISION, FakeSeat, _agent


class RowSeat(FakeSeat):
    """The fake seat as root's ``jobs.handover_seat`` answers for one row through its life: staged, delivered
    (closed), its one reply sent at most once per row, and read back by sha on the matter.

    ``replies``: the outcome of each reply ask in turn, as ``job_note_send`` answers; ``sent`` once it went."""

    def __init__(self, base: str = "", replies: tuple[str, ...] = ("sent",)) -> None:
        super().__init__(delivered=True)
        self.base, self.replies = base, list(replies)
        self.closed, self.reply_went, self.sends, self.staged = False, False, 0, 0

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "read_sha":
            self.ops.append(op)
            return {"ok": True, "sha256": self.base, "folder_id": "fo-1"}
        if op == "handover_answered":  # no reply went out in the thread after the claim
            return {"ok": True, "answered": False}
        if op == "answer_thread":  # no new email from the firm since the reply was staged
            return {"ok": True, "requester": "a@firm.example", "messages": []}
        if op == "handover_stage":
            self.ops.append(op)
            self.staged += 1
            return {"ok": True, "staged": self.staged == 1}
        if op == "handover_row" and self.closed:
            self.ops.append(op)
            return {"ok": False, "error": "already_delivered"}
        if op == "handover_deliver":
            self.ops.append(op)
            already, self.closed = self.closed, True
            self.record = self.record or args["record"]
            if self.reply_went:
                return {"ok": True, "delivered": False, "already": already, "reply": "already_sent"}
            outcome = self.replies.pop(0) if self.replies else "sent"
            self.reply_went = outcome == "sent"
            self.sends += int(self.reply_went)
            return {"ok": True, "delivered": not already, "already": already, "reply": outcome}
        return super().__call__(op, args)


def _base(out: Path) -> str:
    return str(json.loads((out / "dry-manifest.json").read_text())["filings"][0]["base_sha256"])


@pytest.fixture(autouse=True)
def _inbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    inbox = tmp_path / "inbox"
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(inbox))
    return inbox


def _run(tmp: Path, seat: FakeSeat, results: dict[str, Any], mode: str | None = None) -> str:
    """The walled route's run, as a row under way before every reason took four steps runs it (handover_route)."""
    kw = {} if mode is None else {"file_mode": mode}
    home = tmp / "workrunner" / OWED
    home.mkdir(parents=True, exist_ok=True)
    (home / handover_route.ROUTE).write_text(handover_route.WALLED + "\n")
    return handover_job.run_job(
        OWED,
        home_root=tmp / "workrunner",
        seat=seat,
        make_worker=lambda: StandinWorker(_agent(results)),
        pack="law_ca",
        cap_usd=20.0,
        **kw,
    )


def _out(tmp: Path) -> Path:
    return tmp / "workrunner" / OWED / "staged"


def _staged(tmp: Path) -> dict[str, Any]:
    return json.loads((_out(tmp) / "staged.json").read_text())


def _finish(tmp: Path, seat: FakeSeat) -> str:
    return finish_from.finish(OWED, out=_out(tmp), home_root=tmp / "workrunner", seat=seat, claims=tmp / "claims")


def test_a_staged_revision_holds_its_filing_and_never_files_or_replies(tmp_path: Path, _inbox: Path) -> None:
    """FALSIFIER: live, this run files one new version and records the delivery (the seat sends the reply).
    run_job's own default is staged: no file_mode is given here."""
    seat = RowSeat()
    assert _run(tmp_path, seat, REVISION) == handover_staged.ENDING
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    assert seat.record is None and seat.ended == "" and seat.staged == 1
    staged = _staged(tmp_path)
    (held,) = staged["files"]
    assert held["kind"] == "version" and held["target"] == "fi-0" and len(held["sha256"]) == 64
    assert staged["record"]["form"] == "revision" and "new version" in staged["reply"]
    assert staged["seat_marked_staged"] is True
    (kept,) = (_out(tmp_path) / "filed").iterdir()
    assert hashlib.sha256(kept.read_bytes()).hexdigest() == held["sha256"]
    assert not (tmp_path / "workrunner" / OWED / "delivered.json").exists()
    (task,) = _inbox.glob(f"pending-*-{OWED}.md")
    assert "--finish-from" in task.read_text() and staged["finish"] in task.read_text()
    # Offered again: nothing runs, nothing is sent, and no second task is left.
    again = RowSeat()
    assert _run(tmp_path, again, REVISION) == handover_staged.ENDING
    assert again.ops == [] and len(list(_inbox.glob("pending-*.md"))) == 1


def test_a_staged_answer_keeps_the_reply_code_would_send_and_sends_nothing(tmp_path: Path) -> None:
    seat = FakeSeat()
    assert _run(tmp_path, seat, ANSWER, handover_staged.STAGED) == handover_staged.ENDING
    assert "handover_deliver" not in seat.ops and seat.record is None
    staged = _staged(tmp_path)
    assert staged["files"] == [] and "March 4, 2025" in staged["reply"]
    assert staged["seat_marked_staged"] is False  # a seat without the stage verb: its own deadline stands


def test_live_files_and_delivers_as_today(tmp_path: Path) -> None:
    seat = FakeSeat(delivered=True)
    assert _run(tmp_path, seat, REVISION, handover_staged.LIVE) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 1
    assert not _out(tmp_path).exists()


def test_a_run_resumed_after_a_crash_keeps_its_held_filing_and_the_finish_files_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #4663: the held filings lived in memory, so a run cut short after its filing and resumed staged
    an empty manifest, and the finish replied "filed" for a file it never filed."""

    def killed(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("killed")

    real = handover_staged.stage
    monkeypatch.setattr(handover_staged, "stage", killed)
    with pytest.raises(RuntimeError):
        _run(tmp_path, RowSeat(), REVISION)
    monkeypatch.setattr(handover_staged, "stage", real)
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    (held,) = json.loads((_out(tmp_path) / "dry-manifest.json").read_text())["filings"]
    assert held["dry_file_id"] == "fi-0"
    seat = RowSeat(_base(_out(tmp_path)))
    assert _finish(tmp_path, seat) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 1 and seat.sends == 1


def test_a_row_started_staged_stays_staged_when_the_switch_flips_to_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #4663, round 2: a run cut short while staged and resumed after handover.file became live
    delivered a record naming held filings that were never filed. The mode is the row's, pinned on its first run."""

    def killed(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("killed")

    real = handover_staged.stage
    monkeypatch.setattr(handover_staged, "stage", killed)
    with pytest.raises(RuntimeError):
        _run(tmp_path, RowSeat(), REVISION, handover_staged.STAGED)
    monkeypatch.setattr(handover_staged, "stage", real)
    seat = RowSeat()
    assert _run(tmp_path, seat, REVISION, handover_staged.LIVE) == handover_staged.ENDING
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    # A row that started live stays live, whatever the switch says later.
    other = tmp_path / "other"
    assert _run(other, FakeSeat(delivered=True), REVISION, handover_staged.LIVE) == "delivered"
    assert (other / "workrunner" / OWED / handover_staged.PIN).read_text().strip() == "live"


def test_held_ids_are_stable_across_a_resume_and_never_a_restarted_counter(tmp_path: Path) -> None:
    """The partial-crash variant: two seats over one home (a run and its resume) hold two new documents. Each
    keeps its own id, and holding the first again answers the same id."""
    out, doc = tmp_path / "staged", tmp_path / "a.docx"
    doc.write_bytes(b"first")
    first = handover_staged.StagedSeat(FakeSeat(), out)
    a = first("file", {"matter_id": "m-1", "folder_id": "", "folder_name": "F", "name": "A.docx", "path": str(doc)})
    doc.write_bytes(b"second")
    resumed = handover_staged.StagedSeat(FakeSeat(), out)
    b = resumed("file", {"matter_id": "m-1", "folder_id": "dry-folder", "folder_name": "F", "name": "B.docx",
                         "path": str(doc)})  # fmt: skip
    assert a["file_id"] != b["file_id"] and all(x["file_id"].startswith(handover_staged.HELD_PREFIX) for x in (a, b))
    assert [f["dry_file_id"] for f in resumed.filings] == [a["file_id"], b["file_id"]]
    doc.write_bytes(b"first")
    again = handover_staged.StagedSeat(FakeSeat(), out)
    assert again("file", {"matter_id": "m-1", "folder_id": "", "folder_name": "F", "name": "A.docx",
                          "path": str(doc)})["file_id"] == a["file_id"]  # fmt: skip
    assert len(again.filings) == 2 and not any("folder_id" in f for f in again.filings)


def test_the_finish_refuses_a_record_naming_a_document_it_does_not_hold_and_pages(tmp_path: Path) -> None:
    """The invariant: the reply names only what this finish filed and read back, or what is proven on the matter."""
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    out = _out(tmp_path)
    record = json.loads((out / "record.json").read_text())
    record["files"].append({"file_id": "staged-000000000000000000000000", "name": "Other.docx", "bytes": 5,
                            "sha256": "0" * 64})  # fmt: skip
    (out / "record.json").write_text(json.dumps(record))
    manifest = json.loads((out / "dry-manifest.json").read_text())
    manifest["record_sha256"] = hashlib.sha256((out / "record.json").read_bytes()).hexdigest()
    (out / "dry-manifest.json").write_text(json.dumps(manifest))
    seat = RowSeat(_base(out))
    assert _finish(tmp_path, seat) == "finish_refused:record_and_held_differ"
    assert seat.ended == "work_not_finished"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)


def test_stage_never_drops_a_held_document_from_a_manifest_already_written(tmp_path: Path) -> None:
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    out = _out(tmp_path)
    manifest = json.loads((out / "dry-manifest.json").read_text())
    manifest["filings"].append({**manifest["filings"][0], "dry_file_id": "staged-111111111111111111111111"})
    (out / "dry-manifest.json").write_text(json.dumps(manifest))
    (out / "staged.json").unlink()  # a run cut short between its manifest and its result
    seat = RowSeat()
    assert _run(tmp_path, seat, REVISION) == "could_not:work_not_finished"
    assert json.loads((out / "dry-manifest.json").read_text()) == manifest


def test_the_finish_files_once_and_replies_once(tmp_path: Path, _inbox: Path) -> None:
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    seat = RowSeat(_base(_out(tmp_path)))
    assert _finish(tmp_path, seat) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 1 and seat.sends == 1
    (filed,) = seat.record["files"]
    assert filed["file_id"] == "fi-0" and filed["sha256"] == _staged(tmp_path)["files"][0]["sha256"]
    assert list(_inbox.glob("pending-*.md")) == [] and len(list(_inbox.glob("closed-pending-*.md"))) == 1
    again = RowSeat(_base(_out(tmp_path)))
    assert _finish(tmp_path, again) == "already_delivered" and again.ops == []


def test_a_reply_that_did_not_go_is_asked_again_once_on_the_closed_row(tmp_path: Path) -> None:
    """Review of #4663: the row closes before the reply is asked for, so a rerun refused at handover_row could never
    ask again. The rerun asks the seat with the same record; the seat sends the row's reply once."""
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    seat = RowSeat(_base(_out(tmp_path)), replies=("failed", "sent"))
    assert _finish(tmp_path, seat) == "reply_failed"
    assert seat.closed and seat.sends == 0 and seat.ops.count("file_version") == 1
    assert _finish(tmp_path, seat) == "delivered"
    assert seat.sends == 1 and seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 2
    assert "handover_row" not in seat.ops[seat.ops.index("handover_deliver") :]
    assert _finish(tmp_path, seat) == "already_delivered" and seat.sends == 1


def test_the_finish_refuses_changed_outputs_and_an_open_claim(tmp_path: Path) -> None:
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    claims = tmp_path / "claims"
    claims.mkdir()
    (claims / f"{OWED}.json").write_text(json.dumps({"state": "running"}))
    seat = RowSeat(_base(_out(tmp_path)))
    assert _finish(tmp_path, seat) == "finish_claim_open:running"
    (claims / f"{OWED}.json").write_text(json.dumps({"state": "done"}))
    (held,) = list((_out(tmp_path) / "filed").iterdir())
    held.write_bytes(b"changed")
    assert _finish(tmp_path, seat) == "finish_filed_changed"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)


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


def test_a_row_delivered_by_hand_is_closed_on_the_workspace(tmp_path: Path, _inbox: Path) -> None:
    """hand_closed: the could-not run's own open help request cancelled and its waiting task set aside; run
    twice, nothing is left to close."""
    out = _run(tmp_path, FakeSeat(), {"outcome": "could_not", "could_not": {"code": "legal_judgment_needed"}}, "live")
    assert out == "could_not:legal_judgment_needed"
    _inbox.mkdir(parents=True, exist_ok=True)
    (_inbox / f"pending-20310304T100000-{OWED}.md").write_text("task\n")
    root = tmp_path / "workrunner"
    got = hand_closed.close(OWED, home_root=root, inbox=_inbox, why="delivered_by_hand")
    assert got == {"help": 1, "tasks": 1, "row": "not_asked"}
    assert list(_inbox.glob("pending-*.md")) == [] and (_inbox / f"closed-pending-20310304T100000-{OWED}.md").exists()
    assert json.loads((root / OWED / "closed.json").read_text())["why"] == "delivered_by_hand"
    again = hand_closed.close(OWED, home_root=root, inbox=_inbox, why="delivered_by_hand")
    assert again == {"help": 0, "tasks": 0, "row": "not_asked"}


def test_a_staged_row_that_failed_its_check_is_ended_back_to_smd_by_hand_closed(tmp_path: Path) -> None:
    assert _run(tmp_path, RowSeat(), REVISION) == handover_staged.ENDING
    seat = RowSeat()
    got = hand_closed.close(OWED, home_root=tmp_path / "workrunner", inbox=tmp_path / "inbox", why="check_failed",
                            seat=seat, end_code="check_blocked")  # fmt: skip
    assert got["row"] == "ended" and seat.ended == "check_blocked" and got["tasks"] == 1
    closed = RowSeat()
    closed.closed = True
    again = hand_closed.close(OWED, home_root=tmp_path / "workrunner", inbox=tmp_path / "inbox", why="check_failed",
                              seat=closed, end_code="check_blocked")  # fmt: skip
    assert again["row"] == "left:already_delivered" and closed.ended == ""
