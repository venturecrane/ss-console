"""A pause that lands while the seat is already at work, over the real broker: a handed request's one reply (its row, spool,
binding, claim and mailbox send) and the negotiation watch's entry (its kind, ledger and notices). Every value is
invented."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from records_testkit import MATTER, FakeSmokeball, pdf
from test_negotiation_give_way import Watch, cut_short, emails, queued
from workspace_broker import handed
from workspace_broker.tests import test_handed_attach_reply as mail

from tasks import handed_seat, work_kind_proof, smd_stop, workspace_write as ww
from tasks.negotiation import enter_apply

ENV = "SMD_STICKY_STOP_DB_PATH"


def level(db: Path, name: str) -> None:
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
    con.execute("INSERT INTO sticky_stop_state VALUES ('example-seat', 'one', ?, '2031-03-04')", (name,))
    con.commit()
    con.close()


# -- the one reply -----------------------------------------------------------------------------------------------------


class Request:
    """A request with three papers to send: root's command on the real broker, a mailbox that keeps what went.
    ``then``: what happens on the seat as an action is answered."""

    def __init__(self, tmp: Path) -> None:
        self.box, self.file, self.db = mail.DraftBox(), FakeSmokeball(), tmp / "stop.db"
        self.broker, self.owed = mail._seat(tmp, self.box)
        self.acts: list[str] = []
        self.then: dict[str, Callable[[], None]] = {}
        assert self.ask({"action": "handed_matter", "owed_id": self.owed, "id": MATTER, "number": "900201"})["ok"]
        blobs = [pdf(1), pdf(2), pdf(3)]
        papers = [
            {"file_id": self.file.add(n, f"Visit {n}", b), "pages": "", "sha256": hashlib.sha256(b).hexdigest()}
            for n, b in enumerate(blobs, 1)
        ]
        self.path = tmp / "deliver.json"
        record = {"owed_id": self.owed, "form": "answer", "files": [], "answer": [], "message": mail.WORDS}
        self.path.write_text(json.dumps({**record, "attach": papers}))

    def ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.acts.append(payload["action"])
        got = self.broker.handle(payload, **mail.ROOT)
        self.then.pop(payload["action"], lambda: None)()
        return got

    def deliver(self) -> dict[str, Any]:
        self.acts.clear()
        return handed_seat.run(["deliver", str(self.path)], self.ask, client_of=lambda: self.file)

    def pause(self) -> None:
        level(self.db, "HARD_STOP")

    def resume(self) -> None:
        level(self.db, "OK")

    def open(self) -> bool:
        return mail._open(self.broker) == 1


@pytest.fixture
def asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Request:
    monkeypatch.setenv("SMD_BROKER_ATTACHMENT_SPOOL", str(tmp_path / "attachment-spool"))
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"could_not_reply"}))
    monkeypatch.setenv(ENV, str(tmp_path / "stop.db"))
    return Request(tmp_path)


SENT = {"ok": True, "delivered": True, "already": False, "reply": "sent"}


def one_email_with_three_papers(asked: Request) -> None:
    (went,) = asked.box.went
    assert len(went["papers"]) == 3 and asked.box.replies() == []
    assert asked.deliver() | {"already": True} == {**SENT, "delivered": False, "already": True, "reply": "already_sent"}
    assert len(asked.box.went) == 1


def test_not_paused_the_reply_goes_as_today(asked: Request) -> None:
    assert asked.deliver() == SENT
    one_email_with_three_papers(asked)


def test_a_paused_seat_reads_and_spools_no_paper_and_after_resume_one_email_carries_all(asked: Request) -> None:
    asked.pause()
    assert asked.deliver() == {"ok": False, "error": "seat_paused"}
    assert asked.acts == [] and asked.file.downloads == [] and asked.open() and asked.box.went == []
    asked.resume()
    assert asked.deliver() == SENT
    one_email_with_three_papers(asked)


def test_a_two_day_pause_that_lands_while_the_papers_are_made_ready_loses_none(asked: Request, tmp_path) -> None:
    """FALSIFIER: look only before the send, and the row closes on papers its spool keeps one day: a pause longer
    than that ends with SMD (``papers_refused``) and the client never gets them."""
    asked.then["attachment_put"] = asked.pause
    assert asked.deliver() == {"ok": False, "error": "seat_paused"}
    assert "handed_deliver" not in asked.acts and asked.open() and asked.box.went == []
    then = time.time() - 2 * 24 * 3600
    for kept in (tmp_path / "attachment-spool").iterdir():
        os.utime(kept, (then, then))
    asked.resume()
    assert asked.deliver() == SENT
    one_email_with_three_papers(asked)


def test_a_pause_as_the_row_closes_sends_nothing_until_resume_then_one_email(asked: Request) -> None:
    """The row is closed and its reply is not sent: the state a mail outage leaves, over the real claim."""
    asked.then["handed_deliver"] = asked.pause
    assert asked.deliver() == {**SENT, "reply": "failed"}
    assert not asked.open() and "task_note_send" not in asked.acts and asked.box.went == []
    assert asked.deliver() == {"ok": False, "error": "seat_paused"} and asked.acts == []
    asked.resume()
    assert asked.deliver() == {**SENT, "delivered": False, "already": True}
    one_email_with_three_papers(asked)


# -- the negotiation watch's entry -------------------------------------------------------------------------------------


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Watch:
    monkeypatch.setenv(ENV, str(tmp_path / "sticky.db"))  # the kit's kind reads the same file
    return Watch(tmp_path, monkeypatch)


def pause(seat: Watch, on: bool = True) -> None:
    level(seat.tmp / "sticky.db", "HARD_STOP" if on else "OK")


def test_a_begun_entry_waits_with_the_pauses_code_and_its_confirm_finishes_it_once(seat, capsys, monkeypatch) -> None:
    old, rec, dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    pause(seat)
    code, said = seat.enter(old, rec, capsys, dry=dry)
    assert (code, said["retry"], said["code"]) == (ww.PARTWAY, True, work_kind_proof.SEAT_PAUSED)
    assert len(seat.sb.writes) == 1 and seat.notices(old) == []
    pause(seat, False)
    assert seat.enter(old, rec, capsys, dry=dry)[0] == ww.DONE
    assert len(seat.sb.writes) == 2 and len(emails(seat, old)) == 2


def test_an_entry_the_seat_refuses_midway_for_the_pause_carries_the_same_code(seat, capsys, monkeypatch) -> None:
    """The pause lands between two offers, so the connector refuses the second (``write_record.SeatPaused``).
    FALSIFIER: answer it as any other retry, and the caller does not know to wait."""
    from smokeball_connector.write_record import SeatPaused

    old, rec, dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    write = seat.sb.add_negotiation_rows

    def refused(*_a: Any, **_k: Any) -> None:
        pause(seat)
        raise SeatPaused("refused: nothing was sent")

    monkeypatch.setattr(seat.sb, "add_negotiation_rows", refused)
    code, said = seat.enter(old, rec, capsys, dry=dry)
    assert (code, said["retry"], said["code"]) == (ww.PARTWAY, True, work_kind_proof.SEAT_PAUSED)
    monkeypatch.setattr(seat.sb, "add_negotiation_rows", write)
    pause(seat, False)
    assert seat.enter(old, rec, capsys, dry=dry)[0] == ww.DONE
    assert len(seat.sb.writes) == 2 and len(emails(seat, old)) == 2


def test_a_retry_that_is_not_the_pauses_names_no_code(seat, capsys, monkeypatch) -> None:
    old, rec, dry, _down = cut_short(seat, capsys, monkeypatch)
    code, said = seat.enter(old, rec, capsys, dry=dry)
    assert code == ww.PARTWAY and said["retry"] is True and "code" not in said


def test_smds_stop_of_a_task_is_a_refusal_paused_or_not(seat, capsys, monkeypatch) -> None:
    old, rec, dry, _down = cut_short(seat, capsys, monkeypatch)
    monkeypatch.setattr(smd_stop, "read", lambda _dir: {"by": "smd"})
    pause(seat)
    code, said = seat.enter(old, rec, capsys, dry=dry)
    assert code == ww.REFUSED and "SMD stopped" in said["refused"]


def test_the_seats_own_finish_waits_out_a_pause_and_the_first_tick_after_resume_finishes_it_once(
    seat, capsys, monkeypatch
) -> None:
    """``negotiation_work_kind._finish``: under a pause nothing is entered and nobody emailed. FALSIFIER: try the finish
    while paused, and the slot's ask (``FINISH``) is used up, so the run waits after resume for another slot."""
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    pause(seat)
    assert seat.fire(8)["accepted"] is False
    for _ in range(3):
        seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "running" and len(seat.sb.writes) == 1 and seat.notices(old) == []
    assert ww.busy(seat.work_kind._daemon_state(old)) and queued(seat) == []
    assert seat.row(old)["reason"] == enter_apply.FINISH
    pause(seat, False)
    for _ in range(3):
        seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(seat.sb.writes) == 2 and len(emails(seat, old)) == 2
    assert len(queued(seat)) == 1


def through_the_connector(seat, monkeypatch, before: Callable[[], None] = lambda: None) -> list[str | None]:
    """The kit's Smokeball behind the connector's own two questions, asked of this process: is the seat paused, and
    who is writing. An unnamed writer gets what ``layout_tools`` answers for one. Answers who wrote, in order."""
    from smokeball_connector import write_record

    write, who = seat.sb.add_negotiation_rows, []

    def rows(*a: Any, **k: Any) -> Any:
        before()
        write_record.refuse_paused_write("PATCH", "/layouts")
        who.append(write_record.resolve_actor())
        return write(*a, **k) if who[-1] else {"status": "refused", "written": False}

    monkeypatch.delenv(write_record.ACTOR_ENV, raising=False)
    monkeypatch.setattr(seat.sb, "add_negotiation_rows", rows)
    return who


def test_the_seats_own_finish_names_itself_so_its_offer_is_entered(seat, capsys, monkeypatch) -> None:
    """FALSIFIER: name nobody, as the daemon's environment does, and the offer is given up as "not entered"."""
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    who = through_the_connector(seat, monkeypatch)
    assert seat.fire(8)["accepted"] is False
    seat.work_kind._later_slot_came()
    assert who == [ww.FINISHER] and "SMD_DIRECT_WRITE_ACTOR" not in os.environ
    assert len(seat.sb.writes) == 2 and len(emails(seat, old)) == 2
    assert not any("Not entered" in str(n) for n in seat.notices(old))


def test_a_pause_that_lands_inside_the_seats_own_finish_keeps_the_slots_ask(seat, capsys, monkeypatch) -> None:
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    then = [lambda: pause(seat)]
    through_the_connector(seat, monkeypatch, lambda: then.pop()() if then else None)
    assert seat.fire(8)["accepted"] is False
    seat.work_kind._later_slot_came()
    assert len(seat.sb.writes) == 1 and seat.notices(old) == [] and seat.row(old)["reason"] == enter_apply.FINISH
    pause(seat, False)
    seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(seat.sb.writes) == 2 and len(emails(seat, old)) == 2
    assert len(queued(seat)) == 1
