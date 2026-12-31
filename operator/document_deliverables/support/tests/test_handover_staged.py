"""A STAGED hand-over result (handover_staged.py): every filing held, nothing filed and no reply sent, and the finish
(handover_finish.py, through finish_from.py lane ``handover``) files it once and replies once. The result is staged
as the lead's is (handover_from_worker ``stage_result``: held through ``StagedSeat``, staged by ``stage``, code's
check written for the very bytes held); test_handover_job's fake seat answers. Every value is invented."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.runs.core import store
from document_deliverables.support import finish_from, hand_closed, handover_finish, handover_job, handover_staged
from document_deliverables.support.tests.test_handover_job import OWED, FakeSeat

BASE = hashlib.sha256(docs.responses()).hexdigest()
ANSWERED = [{"sentence": "The deposition is set for March 4, 2025 at 10:00 a.m.", "page": 2, "file_name": "Notice.txt"}]


class RowSeat(FakeSeat):
    """The fake seat as root's ``tasks.handover_seat`` answers for one row through its life: staged, delivered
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


def _stage(tmp: Path, seat: FakeSeat, form: str = "revision") -> str:
    """The lead's result staged: a revision holds one new version of the delivered file (a filing already held on
    disk is found again, never filed twice), an answer holds nothing. Code's check names the bytes held."""
    home = tmp / "workrunner" / OWED
    home.mkdir(parents=True, exist_ok=True)
    held = handover_staged.hold(seat, home)
    if form == "revision" and not held.filings:
        doc = home / "Responses.docx"
        doc.write_bytes(docs.responses() + b"revised")
        held("file_version", {"matter_id": "m-1", "file_id": "fi-0", "base_sha256": BASE, "path": str(doc)})

    def deliver(s: Any, _home: Path, owed: str) -> str:
        files = [{"file_id": f["dry_file_id"], "name": "Responses.docx", "bytes": f["bytes"], "sha256": f["sha256"],
                  "revises": f["file_id"]} for f in held.filings]  # fmt: skip
        record = {"owed_id": owed, "form": form, "files": files, "answer": [] if files else ANSWERED}
        return f"deliver_{s('handover_deliver', {'record': record}).get('error')}"

    def could_not(_s: Any, _home: Path, _owed: str, code: str, why: str) -> str:
        return f"not_staged:{code}:{why}"

    end = handover_staged.stage(held, home, OWED, "m-1", deliver, could_not)
    check = {"ok": True, "sha256": sorted(f["sha256"] for f in held.filings)}
    (home / handover_finish.CHECK_JSON).write_text(json.dumps(check))
    return end


def _out(tmp: Path) -> Path:
    return tmp / "workrunner" / OWED / "staged"


def _staged(tmp: Path) -> dict[str, Any]:
    return json.loads((_out(tmp) / "staged.json").read_text())


def _finish(tmp: Path, seat: FakeSeat) -> str:
    return finish_from.finish(OWED, out=_out(tmp), home_root=tmp / "workrunner", seat=seat, claims=tmp / "claims")


def test_the_kept_command_runs_the_finish_by_the_checkouts_launcher(tmp_path: Path) -> None:
    """Read later, by a person, on whatever commit the checkout is by then. FALSIFIER: write a module or a venv in it."""
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    kept = _staged(tmp_path)["finish"]
    assert not re.search(r"\.venv| -m |PYTHONPATH|document_deliverables", kept)
    words = shlex.split(kept)
    assert words[0] == words[words.index("--repo") + 1] + "/operator/ops-machine/run"
    words[0] = str(Path(__file__).resolve().parents[3] / "ops-machine" / "run")
    python = tmp_path / "python"
    python.write_text('#!/bin/sh\necho "$@"\n')
    python.chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "OPS_PY": str(python)}
    ran = subprocess.run(words, capture_output=True, text=True, env=env, check=True)  # noqa: S603 - this tree's launcher
    assert ran.stdout.startswith(
        f"-m document_deliverables.support.seat_job {OWED} --finish-from {_out(tmp_path)} --seat-app "
    )


def test_a_staged_revision_holds_its_filing_and_never_files_or_replies(tmp_path: Path) -> None:
    """FALSIFIER: pass ``file_version`` or ``handover_deliver`` through and staging files and replies."""
    seat = RowSeat()
    assert _stage(tmp_path, seat) == handover_staged.ENDING
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    assert seat.record is None and seat.ended == "" and seat.staged == 1
    staged = _staged(tmp_path)
    (held,) = staged["files"]
    assert held["kind"] == "version" and held["target"] == "fi-0" and len(held["sha256"]) == 64
    assert staged["record"]["form"] == "revision" and "new version" in staged["reply"]
    assert staged["seat_marked_staged"] is True and "--finish-from" in staged["finish"]
    (kept,) = (_out(tmp_path) / "filed").iterdir()
    assert hashlib.sha256(kept.read_bytes()).hexdigest() == held["sha256"]
    assert not (tmp_path / "workrunner" / OWED / "delivered.json").exists()
    # Claimed again: nothing is read or laid out, and nothing is sent.
    again = RowSeat()
    assert handover_job.run_job(OWED, home_root=tmp_path / "workrunner", seat=again) == handover_staged.ENDING
    assert again.ops == []


def test_a_staged_answer_keeps_the_reply_code_would_send_and_sends_nothing(tmp_path: Path) -> None:
    seat = FakeSeat()
    assert _stage(tmp_path, seat, "answer") == handover_staged.ENDING
    assert "handover_deliver" not in seat.ops and seat.record is None
    staged = _staged(tmp_path)
    assert staged["files"] == [] and "March 4, 2025" in staged["reply"]
    assert staged["seat_marked_staged"] is False  # a seat without the stage verb: its own deadline stands


def test_a_stage_resumed_after_a_crash_keeps_its_held_filing_and_the_finish_files_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #4663: the held filings lived in memory, so a run cut short after its filing and resumed staged
    an empty manifest, and the finish replied "filed" for a file it never filed."""

    def killed(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("killed")

    real = handover_staged.stage
    monkeypatch.setattr(handover_staged, "stage", killed)
    with pytest.raises(RuntimeError):
        _stage(tmp_path, RowSeat())
    monkeypatch.setattr(handover_staged, "stage", real)
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    (held,) = json.loads((_out(tmp_path) / "dry-manifest.json").read_text())["filings"]
    assert held["dry_file_id"] == "fi-0"
    seat = RowSeat(_base(_out(tmp_path)))
    assert _finish(tmp_path, seat) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 1 and seat.sends == 1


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
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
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
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    out = _out(tmp_path)
    manifest = json.loads((out / "dry-manifest.json").read_text())
    manifest["filings"].append({**manifest["filings"][0], "dry_file_id": "staged-111111111111111111111111"})
    (out / "dry-manifest.json").write_text(json.dumps(manifest))
    (out / "staged.json").unlink()  # a stage cut short between its manifest and its result
    assert _stage(tmp_path, RowSeat()).startswith("not_staged:work_not_finished:")
    assert json.loads((out / "dry-manifest.json").read_text()) == manifest


def test_the_finish_files_once_and_replies_once(tmp_path: Path, _inbox: Path) -> None:
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    _inbox.mkdir(parents=True, exist_ok=True)
    (_inbox / f"pending-20310304T100000-{OWED}.md").write_text("task\n")  # the lead's task (ops-workrunner-run)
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
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    seat = RowSeat(_base(_out(tmp_path)), replies=("failed", "sent"))
    assert _finish(tmp_path, seat) == "reply_failed"
    assert seat.closed and seat.sends == 0 and seat.ops.count("file_version") == 1
    assert _finish(tmp_path, seat) == "delivered"
    assert seat.sends == 1 and seat.ops.count("file_version") == 1 and seat.ops.count("handover_deliver") == 2
    assert "handover_row" not in seat.ops[seat.ops.index("handover_deliver") :]
    assert _finish(tmp_path, seat) == "already_delivered" and seat.sends == 1


def test_the_finish_refuses_changed_outputs_and_an_open_claim(tmp_path: Path) -> None:
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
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


def _open_help(home: Path) -> None:
    """A run's open help request, as a recipe job's runner leaves it (document_deliverables/runs/core/help.py)."""
    (home / "state").mkdir(parents=True, exist_ok=True)
    st = store.Store(home / "state" / "state.db")
    try:
        with st.tx() as conn:
            conn.execute(
                "INSERT INTO jobs (kind, kind_version, routine_id, inputs_json, inputs_hash, state, max_attempts, "
                "created_at, updated_at) VALUES ('memo', 1, 'r', '{}', 'h', 'waiting_help', 1, 0, 0)"
            )
            conn.execute(
                "INSERT INTO help_requests (job_id, generation, stop_code, mode, state, deadline, opened_at) "
                "VALUES (1, 1, 'legal_judgment_needed', 'clear', 'open', 0, 0)"
            )
    finally:
        st.conn.close()


def test_a_row_delivered_by_hand_is_closed_on_the_workspace(tmp_path: Path, _inbox: Path) -> None:
    """hand_closed: the run's own open help request cancelled and its waiting task set aside; run twice, nothing
    is left to close."""
    root = tmp_path / "workrunner"
    _open_help(root / OWED)
    _inbox.mkdir(parents=True, exist_ok=True)
    (_inbox / f"pending-20310304T100000-{OWED}.md").write_text("task\n")
    got = hand_closed.close(OWED, home_root=root, inbox=_inbox, why="delivered_by_hand")
    assert got == {"help": 1, "tasks": 1, "row": "not_asked"}
    assert list(_inbox.glob("pending-*.md")) == [] and (_inbox / f"closed-pending-20310304T100000-{OWED}.md").exists()
    assert json.loads((root / OWED / "closed.json").read_text())["why"] == "delivered_by_hand"
    with sqlite3.connect(root / OWED / "state" / "state.db") as conn:
        assert conn.execute("SELECT state FROM help_requests").fetchone()[0] == "cancelled"
    again = hand_closed.close(OWED, home_root=root, inbox=_inbox, why="delivered_by_hand")
    assert again == {"help": 0, "tasks": 0, "row": "not_asked"}


def test_a_staged_row_that_failed_its_check_is_ended_back_to_smd_by_hand_closed(tmp_path: Path, _inbox: Path) -> None:
    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    _inbox.mkdir(parents=True, exist_ok=True)
    (_inbox / f"pending-20310304T100000-{OWED}.md").write_text("task\n")
    seat = RowSeat()
    got = hand_closed.close(OWED, home_root=tmp_path / "workrunner", inbox=_inbox, why="check_failed",
                            seat=seat, end_code="check_blocked")  # fmt: skip
    assert got["row"] == "ended" and seat.ended == "check_blocked" and got["tasks"] == 1
    closed = RowSeat()
    closed.closed = True
    again = hand_closed.close(OWED, home_root=tmp_path / "workrunner", inbox=_inbox, why="check_failed",
                              seat=closed, end_code="check_blocked")  # fmt: skip
    assert again["row"] == "left:already_delivered" and closed.ended == ""


def test_preferences_are_asked_only_once_the_delivery_is_kept_and_a_seat_that_hangs_changes_nothing(
    tmp_path: Path, _inbox: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: asked before keep_as_delivered, a seat call of up to 900 s held the row open and undelivered."""
    from document_deliverables.support import result_preferences

    assert _stage(tmp_path, RowSeat()) == handover_staged.ENDING
    _inbox.mkdir(parents=True, exist_ok=True)
    (_inbox / f"pending-20310304T100000-{OWED}.md").write_text("task\n")
    home = tmp_path / "workrunner" / OWED
    seen: list[tuple[bool, bool, int]] = []

    def asked(_seat: Any, h: Path, owed: str, **_: Any) -> list:
        seen.append(((h / ".DELIVERED").exists(), (h / "delivered.json").exists(), len(list(_inbox.glob("closed-*")))))
        raise RuntimeError("the seat hung")  # after_delivery never raises; even if it did, the delivery stands

    real = result_preferences.after_delivery
    monkeypatch.setattr(result_preferences, "after_delivery", asked)
    seat = RowSeat(_base(_out(tmp_path)))
    with pytest.raises(RuntimeError):
        _finish(tmp_path, seat)
    assert seen == [(True, True, 1)], "every piece of delivery bookkeeping is done before it is asked"
    monkeypatch.setattr(result_preferences, "after_delivery", real)
    assert _finish(tmp_path, RowSeat(_base(_out(tmp_path)))) == "already_delivered"
    assert json.loads((home / "delivered.json").read_text())["owed_id"] == OWED
