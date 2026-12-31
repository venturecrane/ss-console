"""The broker's half of the whole-email hand-over (``handover.whole_email_on``, ``seat_note.py``). Invented values.

The seat's switch ``handover_options: [whole_email]`` beside ``handover_reasons`` in its lane-proofs.yaml: absent,
a handed request's answer, a read-bound ask and a seat note do exactly what they did before (nothing, for the two
new asks).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from workspace_broker import handover, task_intake, seat_note, smd_owed, stop_owners
from workspace_broker.tests.test_handover import ledger  # noqa: F401 - pytest finds the imported fixture by name

REQUEST = "<CAwhole-broker1@mail.firm.example>"
ADDED = "<CAwhole-broker2@mail.firm.example>"
NOTE = "Filed the invented email on the matter."


@pytest.fixture
def switch(tmp_path, monkeypatch):
    base = tmp_path / "proofs"
    base.mkdir()
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(base))

    def write(*options: str, reasons: tuple[str, ...] = (handover.NO_REPLY, handover.REQUEST)) -> None:
        body = "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons:\n" + "".join(f"  - {r}\n" for r in reasons)
        if options:
            body += "handover_options:\n" + "".join(f"  - {o}\n" for o in options)
        (base / "lane-proofs.yaml").write_text(body, encoding="utf-8")

    return write


def _verb(db: str, **request):
    broker = SimpleNamespace(audit_db_path=db, ledger=None)
    return smd_owed.record_verb(broker, "smd_owed_record", request, 0, None)


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def test_a_read_bound_ask_is_handed_only_with_the_option(ledger, switch) -> None:
    db, _append, pages = ledger
    ask = {"kind": smd_owed.KIND_NO_REPLY, "request_ref": REQUEST, "at": smd_owed.AT_READ_BOUND}
    switch()
    assert _verb(db, **ask) == {"ok": True, "smd_told": False, "handed": False}
    assert _rows(db) == []
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, **ask) == {"ok": True, "smd_told": False, "handed": True}
    (row,) = _rows(db)
    assert (row["reason"], row["taker"]) == (handover.NO_REPLY, handover.TAKER_WORKSPACE) and pages == []
    # The 60-second check's own ask, as before: the row is there, nothing is opened twice.
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST)["handed"] is True and len(_rows(db)) == 1


def test_off_the_60_second_check_is_unchanged(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch()
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST) == {
        "ok": True,
        "smd_told": False,
        "handed": True,
    }


def test_the_handed_answer_says_whole_email_only_when_on(switch) -> None:
    switch()
    assert "whole_email" not in task_intake.handed_answer()
    switch(handover.WHOLE_EMAIL)
    assert task_intake.handed_answer()["whole_email"] is True


def test_a_seat_note_lands_on_the_emails_row_and_a_later_one_goes_after_it(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text=NOTE) == {"ok": True, "noted": False}
    smd_owed.hand_over_no_reply(db, REQUEST)
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text=NOTE) == {"ok": True, "noted": True}
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text="later")["noted"] is True
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text="later")["noted"] is True  # once
    (row,) = _rows(db)
    assert json.loads(row["envelope_json"])[seat_note.KEY] == [{"request_ref": REQUEST, "text": f"{NOTE}\n\nlater"}]
    assert len(_rows(db)) == 1  # a note opens no row


def test_an_email_added_to_anothers_row_gets_its_note_there(ledger, switch) -> None:
    """A variation: the email is the second ask on the first email's row (``task_intake.attach``)."""
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    smd_owed.hand_over_no_reply(db, REQUEST)
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE smd_owed SET envelope_json = ?", (json.dumps({"also": [{"request_ref": ADDED}]}),))
    conn.close()
    assert seat_note.keep(db, ADDED, NOTE * 400) is True
    (row,) = _rows(db)
    (kept,) = json.loads(row["envelope_json"])[seat_note.KEY]
    assert kept["request_ref"] == ADDED and len(kept["text"]) == seat_note.TEXT_MAX


def test_a_note_lands_even_when_the_switch_went_off_mid_turn(ledger, switch) -> None:
    """The seat held the email and did not send its text: the row it was held for still gets the note."""
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST, at=smd_owed.AT_READ_BOUND)["handed"]
    switch()
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text=NOTE) == {"ok": True, "noted": True}
    (row,) = _rows(db)
    env = json.loads(row["envelope_json"])
    assert env[seat_note.KEY] == [{"request_ref": REQUEST, "text": NOTE}] and env[seat_note.OPEN_KEY] == {}
    assert not seat_note.opened(db, REQUEST)  # off, nothing new is marked open


def test_a_seat_note_needs_an_email_id(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    with pytest.raises(ValueError):
        _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref="not an id", text=NOTE)


def test_the_validator_takes_the_option_and_refuses_an_unknown_one(tmp_path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runners" / "tasks"))
    from tasks import work_kind_proof

    good = tmp_path / "good.yaml"
    good.write_text(
        "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons: [request, no_reply]\nhandover_options:\n  - whole_email\n",
        encoding="utf-8",
    )
    assert work_kind_proof.validate(good) == []
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema: 1\nlanes: {}\nrevoked: []\nhandover_options:\n  - every_email\n", encoding="utf-8")
    assert work_kind_proof.validate(bad) == ["handover_options must be a list of ['tasks', 'whole_email']"]


# --- the seat's turn still open --------------------------------------------------------------------------------------

ANSWER = [{"sentence": "The invented letter is dated March 4.", "file_name": "Letter.pdf", "page": 1}]


def _open_row(db: str, switch) -> str:
    """A turn reading past the bound hands its email over under the option: the row waits on the seat's turn."""
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST, at=smd_owed.AT_READ_BOUND)["handed"]
    (row,) = _rows(db)
    return str(row["id"])


def test_a_handed_email_waits_on_the_seats_turn_until_it_ends(ledger, switch) -> None:
    from workspace_broker import handover_return

    db, _append, _pages = ledger
    owed = _open_row(db, switch)
    assert handover_return.read_row(db, owed)["seat_turn_open"] is True
    with pytest.raises(handover_return.Refused) as refused:
        handover_return.deliver(db, None, owed, "answer", [], ANSWER)
    assert refused.value.code == seat_note.STILL_OPEN
    # The turn ends with no note at all: the row stops waiting, and the reply goes.
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text="")["noted"] is True
    assert handover_return.read_row(db, owed)["seat_turn_open"] is False
    assert seat_note.KEY not in json.loads(_rows(db)[0]["envelope_json"])
    assert handover_return.deliver(db, None, owed, "answer", [], ANSWER)["delivered"] is True


def test_a_turn_that_never_ends_holds_the_reply_no_longer_than_the_bound(ledger, switch) -> None:
    """A gateway restart loses the turn: no note ever comes, and the bound releases the reply."""
    from datetime import datetime, timezone

    from workspace_broker import handover_return

    db, _append, _pages = ledger
    owed = _open_row(db, switch)
    env = json.loads(_rows(db)[0]["envelope_json"])
    began = datetime.fromisoformat(env[seat_note.OPEN_KEY][REQUEST])
    assert seat_note.still_open(env, began + seat_note.TURN_LIMIT - _second())
    assert not seat_note.still_open(env, began + seat_note.TURN_LIMIT)
    past = (datetime.now(timezone.utc) - seat_note.TURN_LIMIT - _second()).isoformat()
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE smd_owed SET envelope_json = ?", (json.dumps({seat_note.OPEN_KEY: {REQUEST: past}}),))
    conn.close()
    assert handover_return.deliver(db, None, owed, "answer", [], ANSWER)["delivered"] is True


def test_off_nothing_waits_on_a_turn(ledger, switch) -> None:
    from workspace_broker import handover_return

    db, _append, _pages = ledger
    switch()
    smd_owed.hand_over_no_reply(db, REQUEST)
    (row,) = _rows(db)
    assert seat_note.OPEN_KEY not in json.loads(row["envelope_json"] or "{}")
    assert handover_return.read_row(db, str(row["id"]))["seat_turn_open"] is False
    assert handover_return.deliver(db, None, str(row["id"]), "answer", [], ANSWER)["delivered"] is True


def _second():
    from datetime import timedelta

    return timedelta(seconds=1)


# --- the option needs both reasons it hands over by ------------------------------------------------------------------


@pytest.mark.parametrize("reasons", [["no_reply"], ["request"], []])
def test_the_validator_refuses_the_whole_email_without_both_its_reasons(tmp_path, reasons) -> None:
    """Without ``request`` a lane submit after the bound's hand-over would run the job on the seat while the lead
    does the email too (paid twice, two replies); without ``no_reply`` the bound has no row to open."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runners" / "tasks"))
    from tasks import work_kind_proof

    path = tmp_path / "lane-proofs.yaml"
    path.write_text(
        f"schema: 1\nlanes: {{}}\nrevoked: []\nhandover_reasons: {json.dumps(reasons)}\nhandover_options: [whole_email]\n",
        encoding="utf-8",
    )
    (problem,) = work_kind_proof.validate(path)
    assert "whole_email needs no_reply and request in handover_reasons" in problem
    assert work_kind_proof.WHOLE_EMAIL_NEEDS == handover.WHOLE_EMAIL_NEEDS


@pytest.mark.parametrize("reasons", [(handover.NO_REPLY,), (handover.REQUEST,), ()])
def test_a_hand_edited_file_without_both_reasons_reads_as_off(switch, reasons) -> None:
    switch(handover.WHOLE_EMAIL, reasons=reasons)
    assert not handover.whole_email_on()
    assert "whole_email" not in task_intake.handed_answer()
    switch(handover.WHOLE_EMAIL)
    assert handover.whole_email_on()


# --- a note never writes over another change to the row ---------------------------------------------------------------


def test_an_email_added_while_the_note_is_written_stays_on_the_row(ledger, switch, monkeypatch) -> None:
    """``task_intake._add`` on another connection while the note's transaction is open waits for it, then adds."""
    import threading

    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    smd_owed.hand_over_no_reply(db, REQUEST)
    real, added = task_intake._holds, []
    other = task_intake.Asked(
        ref=ADDED, sender="x@firm.example", words="w", matter_id="", matter_number="", document_class=""
    )

    def holds(row, ref):
        if not added:
            worker = threading.Thread(
                target=lambda: added.append(task_intake._add(db, row["id"], other, {"request_text": "second ask"}))
            )
            added.append(worker)
            worker.start()
            worker.join(0.5)  # the other writer gets every chance to write before this one does
        return real(row, ref)

    monkeypatch.setattr(task_intake, "_holds", holds)
    assert seat_note.keep(db, REQUEST, NOTE)
    added[0].join(10)
    assert added[1:] == [True]
    (row,) = _rows(db)
    env = json.loads(row["envelope_json"])
    assert env[seat_note.KEY] == [{"request_ref": REQUEST, "text": NOTE}]
    assert [a["request_ref"] for a in env[task_intake.ALSO]] == [ADDED]


def test_a_note_written_while_the_lead_sets_the_matter_stays_on_the_row(ledger, switch, monkeypatch) -> None:
    from workspace_broker import handover_return, handover_settle

    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    smd_owed.hand_over_no_reply(db, REQUEST)
    (row,) = _rows(db)
    real = handover_return.read_open

    def read_then_note(path, owed):
        got = real(path, owed)
        assert seat_note.keep(db, REQUEST, NOTE)  # the seat's turn ends between the lead's read and its write
        return got

    monkeypatch.setattr(handover_return, "read_open", read_then_note)
    mid = "4c1d9e2a-7b3f-4a5e-9d6c-1f2e3a4b5c6d"
    assert handover_settle.set_matter(db, row["id"], mid, "31-0042")["set"] is True
    env = json.loads(_rows(db)[0]["envelope_json"])
    assert env[seat_note.KEY] == [{"request_ref": REQUEST, "text": NOTE}] and env["matter"]["id"] == mid


# --- the seat's own word: the open mark, and an email the seat answered itself --------------------------------------


def _open(db: str) -> dict:
    return json.loads(_rows(db)[0]["envelope_json"] or "{}").get(seat_note.OPEN_KEY) or {}


def test_only_the_seats_word_marks_a_work_kinds_hand_over_open(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST)["handed"] is True  # a row, unmarked
    assert _open(db) == {}
    assert _verb(db, kind=smd_owed.KIND_SEAT_TURN, request_ref=REQUEST) == {"ok": True, "open": True}
    assert REQUEST in _open(db)
    assert _verb(db, kind=smd_owed.KIND_SEAT_TURN, request_ref=ADDED) == {"ok": True, "open": False}  # no row


def test_the_seat_answered_closes_only_the_row_the_bound_opened(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    ask = {"kind": smd_owed.KIND_NO_REPLY, "request_ref": REQUEST, "at": smd_owed.AT_READ_BOUND}
    assert _verb(db, **ask)["handed"] is True
    assert _verb(db, kind=smd_owed.KIND_SEAT_ANSWERED, request_ref=REQUEST) == {"ok": True}
    (row,) = _rows(db)
    assert row["closed_why"] == seat_note.ANSWERED_WHY and row["closed_at"]
    env = json.loads(row["envelope_json"])
    assert env[seat_note.OPEN_KEY] == {} and env[seat_note.BOUND_KEY] == REQUEST
    assert env[seat_note.ANSWERED_REASON_KEY] == handover.NO_REPLY and row["reason"] == ""  # kept, out of the index
    # The email stays answered: the bound never opens it again.
    assert _verb(db, **ask)["handed"] is False and len(_rows(db)) == 1


@pytest.mark.parametrize("later", ["alarm", "job"])
def test_a_later_stop_of_an_email_the_seat_answered_is_handed_over(ledger, switch, later) -> None:
    """The answered row is the record, not a hold: the no-reply alarm or a job's stop on the same email opens a row."""
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL, reasons=(handover.NO_REPLY, handover.REQUEST, handover.TASK_STOPPED))
    ask = {"kind": smd_owed.KIND_NO_REPLY, "request_ref": REQUEST, "at": smd_owed.AT_READ_BOUND}
    assert _verb(db, **ask)["handed"] is True
    assert _verb(db, kind=smd_owed.KIND_SEAT_ANSWERED, request_ref=REQUEST) == {"ok": True}
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    assert handover.held_for(conn, REQUEST) is False
    conn.close()
    if later == "alarm":
        assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST)["handed"] is True
    else:
        code = sorted(stop_owners.WORKSPACE_STOPS)[0]
        task = {"id": "job-inv-1", "request_ref": REQUEST, "reason": code, "document_class": "invented"}
        assert handover.on_task_ended(db, task) is True
    closed, opened = _rows(db)
    assert closed["closed_why"] == seat_note.ANSWERED_WHY
    assert not opened["closed_at"] and opened["reason"] and opened["taker"] == handover.TAKER_WORKSPACE
    assert seat_note.BOUND_KEY not in json.loads(opened["envelope_json"] or "{}")  # not the bound's: never closed by it


def test_the_seats_answer_before_the_slow_offer_commits_opens_nothing(ledger, switch) -> None:
    """The threaded broker: seat_answered lands while the offer is still on its way, and the offer then opens no row."""
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_SEAT_ANSWERED, request_ref=REQUEST) == {"ok": False}  # no row yet
    ask = {"kind": smd_owed.KIND_NO_REPLY, "request_ref": REQUEST, "at": smd_owed.AT_READ_BOUND}
    assert _verb(db, **ask)["handed"] is False
    assert _rows(db) == []
    # Only the bound's offer reads the mark: a no-reply alarm of the same email still hands it over.
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST)["handed"] is True and len(_rows(db)) == 1


def test_the_offer_takes_its_lock_before_it_reads_the_mark(ledger, switch, monkeypatch) -> None:
    """The mark is read inside the offer's own write transaction: an answer written while the offer waits on the
    lock is seen, never missed between the read and the insert."""
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    real = seat_note.answered_first
    seen = []

    def reading(conn, ref, now=None):
        seen.append(conn.in_transaction)
        return real(conn, ref, now)

    monkeypatch.setattr(seat_note, "answered_first", reading)
    ask = {"kind": smd_owed.KIND_NO_REPLY, "request_ref": REQUEST, "at": smd_owed.AT_READ_BOUND}
    assert _verb(db, **ask)["handed"] is True
    assert seen == [True]
    env = json.loads(_rows(db)[0]["envelope_json"])
    assert env[seat_note.BOUND_KEY] == REQUEST and REQUEST in env[seat_note.OPEN_KEY]


def test_an_answered_mark_lives_a_bounded_time_in_a_bounded_store(ledger, switch, monkeypatch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    old = datetime.now(timezone.utc) - seat_note.MARK_LIFE - timedelta(minutes=1)
    assert seat_note._mark(db, REQUEST, now=old)
    conn = sqlite3.connect(db)
    assert not seat_note.answered_first(conn, REQUEST)  # too old to hold the offer
    conn.close()
    monkeypatch.setattr(seat_note, "MARKS_MAX", 3)
    for n in range(5):
        assert seat_note._mark(db, f"<CAwhole-mark{n}@mail.firm.example>")
    conn = sqlite3.connect(db)
    refs = {r[0] for r in conn.execute("SELECT request_ref FROM seat_answered_marks")}
    conn.close()
    assert len(refs) == 3 and REQUEST not in refs


def test_the_seat_answered_keeps_a_rows_other_work(ledger, switch) -> None:
    """A row a lane's request opened (its document work) keeps it; only the email's turn mark is cleared."""
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_NO_REPLY, request_ref=REQUEST)["handed"] is True
    _verb(db, kind=smd_owed.KIND_SEAT_TURN, request_ref=REQUEST)
    assert _verb(db, kind=smd_owed.KIND_SEAT_ANSWERED, request_ref=REQUEST) == {"ok": True}
    (row,) = _rows(db)
    assert not row["closed_at"] and _open(db) == {}
