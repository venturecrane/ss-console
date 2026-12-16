"""The finish's gates (handover_finish ``finish_handover``): code's check (check.json) is required of a firm's job
request only, the other hand-over reasons finishing as before; and nothing stopping the first filing is found
before the finish's folder is made. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import handover

from workrunner_adapters import finish_from, handover_finish, handover_route, handover_staged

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
        return {"ok": True}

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


def _walled(home: Path) -> None:
    """The row is one still on the walled route it started on before every reason took four steps."""
    home.mkdir(parents=True, exist_ok=True)
    (home / handover_route.ROUTE).write_text(handover_route.WALLED + "\n")


def test_a_staged_job_stopped_row_finishes_without_a_check_file(staged) -> None:
    """FALSIFIER: require check.json of every row and a job_stopped row still on its walled route (staged by
    handover_staged.stage, which writes none) is refused forever."""
    _walled(staged[0])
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
    _walled(home)
    monkeypatch.setattr(finish_from, "before_filing", lambda *_a: "revise_delivered_changed")
    assert _finish(staged, Seat("job_stopped")) == "revise_delivered_changed"
    assert not (home / handover_staged.FINISH_HOME).exists()


def test_a_finish_never_runs_while_a_stage_holds_the_rows_lock(staged) -> None:
    """FALSIFIER: take no lock and a finish reads check.json and the staged files while a stage rewrites them."""
    import fcntl

    home, _out = staged
    _walled(home)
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


def test_a_row_still_on_its_walled_route_stages_unchecked_as_before(staged) -> None:
    _walled(staged[0])
    assert _finish(staged, Seat("could_not_reply")) == "delivered"


def test_a_row_a_person_takes_while_the_finish_is_set_up_files_nothing_then_finishes_once_it_lifts(staged) -> None:
    """FALSIFIER: ask the hold only before the finish starts and a person who takes the row meanwhile finds it
    filed and replied to under them."""
    _walled(staged[0])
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
    _walled(staged[0])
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

    from workrunner_adapters import still_ours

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

    _walled(staged[0])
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
