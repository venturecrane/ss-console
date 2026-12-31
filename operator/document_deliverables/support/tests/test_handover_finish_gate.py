"""The finish's gates (handover_finish ``finish_handover``): code's check (check.json) is required of every row, for
the very bytes staged; and nothing stopping the first filing is found before the finish's folder is made. Every
value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import handover

from document_deliverables.support import finish_from, handover_finish, handover_staged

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
            row = {"id": OWED, "reason": self.reason, "matter_id": "m-77"}
            return {"ok": True, "row": row, "supports": ["message"]}
        if op == "file":
            return {"ok": True, "folder_id": "fo-1", "file_id": "fi-1", "name": args["name"], "bytes": 5, "sha256": SHA}
        if op == "handover_deliver":
            return {"ok": True, "reply": "sent"}
        if op == "handover_answered":
            return self.answered(args)
        if op == "matter_folders":  # each folder named is made (matter_folders.py)
            return {"ok": True, "folders": [], "files": []}
        return {"ok": True, "folder_id": "fo-1"}

    def answered(self, args: dict[str, Any]) -> dict[str, Any]:
        """No reply went out in the row's thread after its claim."""
        return {"ok": True, "answered": False} if not args.get("reclaim") else {"ok": True}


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


def _checked(home: Path) -> None:
    """Code's check passed the very bytes staged."""
    home.mkdir(parents=True, exist_ok=True)
    (home / handover_finish.CHECK_JSON).write_text(json.dumps({"ok": True, "sha256": [SHA]}))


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
    _checked(home)
    monkeypatch.setattr(finish_from, "before_filing", lambda *_a: "revise_delivered_changed")
    assert _finish(staged, Seat("job_stopped")) == "revise_delivered_changed"
    assert not (home / handover_staged.FINISH_HOME).exists()


def test_a_finish_never_runs_while_a_stage_holds_the_rows_lock(staged) -> None:
    """FALSIFIER: take no lock and a finish reads check.json and the staged files while a stage rewrites them."""
    import fcntl

    home, _out = staged
    _checked(home)
    seat = Seat("job_stopped")
    with open(home / handover_finish.STAGE_LOCK, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # a stage writing its result
        assert _finish(staged, seat) == "finish_stage_running"
        assert seat.ops == [] and not (home / handover_staged.FINISH_HOME).exists()
    assert _finish(staged, seat) == "delivered"  # released: the finish goes on


@pytest.mark.parametrize("reason", sorted(handover.REASONS))
def test_every_reasons_row_files_only_what_codes_check_passed(staged, reason) -> None:
    """FALSIFIER (origin/main): require the check of ``request`` rows only and a could_not_reply row (a "Let me
    look into that" reply, now on the four-step route) files a result code never checked."""
    home, _out = staged
    seat = Seat(reason)
    assert _finish(staged, seat) == "finish_not_checked" and "file" not in seat.ops
    (home / handover_finish.CHECK_JSON).write_text(json.dumps({"ok": True, "sha256": [SHA]}))
    assert _finish(staged, seat) == "delivered"


def test_a_row_a_person_takes_while_the_finish_is_set_up_files_nothing_then_finishes_once_it_lifts(staged) -> None:
    """FALSIFIER: ask the hold only before the finish starts and a person who takes the row meanwhile finds it
    filed and replied to under them."""
    _checked(staged[0])
    seat = Seat("job_stopped")
    assert (
        handover_finish.finish_handover(
            OWED, out=staged[1], home=staged[0], seat=seat, claims=staged[0].parent / "claims", held=lambda: True
        )
        == handover_finish.HELD
    )
    assert "file" not in seat.ops and "handover_deliver" not in seat.ops
    assert not (staged[0] / handover_finish.FINISH_HOME).exists()  # no finish begun: nothing to resume half done
    assert _finish(staged, seat) == "delivered" and seat.ops.count("file") == 1


def test_a_row_taken_between_its_filing_and_its_reply_is_filed_once_and_replied_once_the_hold_lifts(staged) -> None:
    """FALSIFIER: reply under a person who took the row after the filing, or file again once their hold lifts."""
    _checked(staged[0])
    seat, asked = Seat("job_stopped"), []

    def held() -> bool:  # free at the first filing, taken by the reply
        asked.append(1)
        return len(asked) > 1

    kw = {"out": staged[1], "home": staged[0], "seat": seat, "claims": staged[0].parent / "claims"}
    assert handover_finish.finish_handover(OWED, held=held, **kw) == handover_finish.HELD
    assert seat.ops.count("file") == 1 and "handover_deliver" not in seat.ops
    assert handover_finish.finish_handover(OWED, held=held, **kw) == handover_finish.HELD  # still held: no reply
    assert handover_finish.finish_handover(OWED, held=lambda: False, **kw) == "delivered"
    assert seat.ops.count("file") == 1 and seat.ops.count("handover_deliver") == 1


def test_only_the_monitors_finish_asks_the_hold_and_a_broken_check_is_a_hold(tmp_path: Path, monkeypatch) -> None:
    """A person's own finish (seat_job --finish-from, run from their task) never asks: their hold is theirs.
    FALSIFIER: ask it on every finish and the person who holds the row can never file it."""
    import argparse

    from document_deliverables.support import still_ours

    home = tmp_path / "ops" / "workrunner"
    (tmp_path / "ops" / "work" / "inv" / "seat" / OWED).mkdir(parents=True)
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "inv")
    hand = argparse.Namespace(unless_held=False, home=str(home), job_id=OWED)
    assert finish_from._hold(hand) is None
    monitor = finish_from._hold(argparse.Namespace(unless_held=True, home=str(home), job_id=OWED))
    assert monitor is not None and monitor() is True
    monkeypatch.setattr(still_ours, "held_by_person", lambda *_a: 1 / 0)
    assert monitor() is True


def test_a_seat_folder_made_after_the_monitor_looked_stops_its_finish_and_the_persons_own_finish_still_files(
    staged, tmp_path: Path, monkeypatch
) -> None:
    """tend()'s top check passed; then a person makes ~/work/<slug>/seat/<row>/ before the finish runs. The
    monitor's finish (--unless-held) files and sends nothing; the person's own finish (no flag) files it.
    FALSIFIER: ask the hold only at tend()'s top, or on every finish, and one of the two files wrongly."""
    import argparse

    _checked(staged[0])
    (staged[1] / finish_from.FINISH).write_text(json.dumps({"lane": "handover"}))  # a staged hand-over's manifest
    home = staged[0].parent  # ~/workrunner: the rows' homes
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "inv")
    (home.parent / "work" / "inv" / "seat" / OWED).mkdir(parents=True)
    kw = {"out": staged[1], "home_root": home, "claims": home / "claims"}
    flagged = argparse.Namespace(unless_held=True, home=str(home), job_id=OWED)
    seat = Seat("job_stopped")
    assert finish_from.finish(OWED, seat=seat, held=finish_from._hold(flagged), **kw) == handover_finish.HELD
    assert "file" not in seat.ops and "handover_deliver" not in seat.ops
    hand = argparse.Namespace(unless_held=False, home=str(home), job_id=OWED)
    assert finish_from.finish(OWED, seat=seat, held=finish_from._hold(hand), **kw) == "delivered"
    assert seat.ops.count("file") == 1 and seat.ops.count("handover_deliver") == 1


def test_a_retried_reply_sends_the_chronology_debit_as_read_now(staged, monkeypatch) -> None:
    """Filed once and refused the reply: the next try reads the chronology's debit from the row's home again, so a
    record staged before its reads were corrected goes corrected; a debit that cannot be read sends nothing.
    FALSIFIER: replay the staged chronology and a delivery the seat refused once is refused on every retry."""
    from document_deliverables.support import handover_job

    home, out = staged
    _checked(home)
    sent: list[dict[str, Any]] = []
    stale = {"covered": {"covered": ["f-1"], "uncovered": [], "pulled": 1},
             "read": [{"file_id": "f-1", "pages": [1]}, {"file_id": "filed-x", "pages": [1]}]}  # fmt: skip
    (out / "record.json").write_text(json.dumps(
        {"files": [{"file_id": "held-1", "name": "Invented Letter.docx"}], "chronology": stale}))  # fmt: skip

    class Refusing(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "handover_deliver":
                sent.append(args["record"]["chronology"])
                ok = {r["file_id"] for r in args["record"]["chronology"]["read"]} <= set(
                    args["record"]["chronology"]["covered"]["covered"])  # fmt: skip
                return {"ok": True, "reply": "sent"} if ok else {"ok": False, "error": "chronology_bad_record"}
            return super().__call__(op, args)

    seat = Refusing("request")
    monkeypatch.setattr(handover_job, "chronology_now", lambda _h: "chronology_unread")
    assert _finish(staged, seat) == "deliver_chronology_unread" and sent == []  # filed; the debit unread: no send
    fixed = {"covered": {"covered": ["f-1"], "uncovered": [], "pulled": 1}, "read": [{"file_id": "f-1", "pages": [1]}]}
    monkeypatch.setattr(handover_job, "chronology_now", lambda _h: fixed)
    assert _finish(staged, seat) == "delivered" and sent == [fixed]
    assert seat.ops.count("file") == 1  # filed once, across both tries


class Refusing(Seat):
    """The practice system refuses the filing before any byte is sent (seat_doorway NOTHING_SENT)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "file":
            self.ops.append(op)
            return {"ok": False, "error": "delivered_file_gone"}
        if op == "handover_row" and getattr(self, "unread", False):
            return {"ok": False, "error": "unread"}
        return super().__call__(op, args)


def test_a_finish_that_reached_nothing_lets_the_leads_newer_result_be_staged(staged) -> None:
    """2026-12-18: the first filing was refused unsent, the firm wrote twice more and the lead redid the work, and
    every newer result met ``finish_begun``. FALSIFIER (origin/main): the stage step returns finish_begun."""
    from document_deliverables.support import handover_from_worker

    home, _out = staged
    _checked(home)
    seat = Refusing("request")
    assert _finish(staged, seat) == "file_delivered_file_gone" and "file" in seat.ops
    assert handover_from_worker.nothing_reached(home / handover_staged.FINISH_HOME)
    seat.unread = True  # the fresh stage's first read, refused: it shows the stage went on past the old finish
    assert handover_from_worker._stage_locked(seat, home, OWED, {"form": "answer"}, "law_ca") == "handover_row_unread"
    assert not (home / handover_staged.FINISH_HOME).exists()


def test_a_finish_that_filed_anything_keeps_its_staging(staged) -> None:
    from document_deliverables.support import handover_from_worker

    home, _out = staged
    _checked(home)
    assert _finish(staged, Seat("request")) == "delivered"
    finish = home / handover_staged.FINISH_HOME
    assert not handover_from_worker.nothing_reached(finish)
    (finish / finish_from.FINISH_FILED).write_text(json.dumps({"0": {"in_flight": True}}))
    for p in finish.iterdir():
        if p.name != finish_from.FINISH_FILED:
            p.unlink() if p.is_file() else None
    assert not handover_from_worker.nothing_reached(finish)  # one filing may have landed: a person looks
    assert handover_from_worker._stage_locked(Seat("request"), home, OWED, {"form": "answer"}, "law_ca") != (
        "handover_row_unread"
    )
