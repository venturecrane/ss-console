"""The broker's half of the whole-email hand-over (``handover.whole_email_on``, ``seat_note.py``). Invented values.

The seat's switch ``handover_options: [whole_email]`` beside ``handover_reasons`` in its lane-proofs.yaml: absent,
a handed request's answer, a read-bound ask and a seat note do exactly what they did before (nothing, for the two
new asks).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from workspace_broker import handover, job_intake, seat_note, smd_owed
from workspace_broker.tests.test_handover import ledger  # noqa: F401 - pytest finds the imported fixture by name

REQUEST = "<CAwhole-broker1@mail.firm.example>"
ADDED = "<CAwhole-broker2@mail.firm.example>"
NOTE = "Filed the invented email on the matter."


@pytest.fixture
def switch(tmp_path, monkeypatch):
    base = tmp_path / "proofs"
    base.mkdir()
    monkeypatch.setenv("SMD_LANE_PROOFS_DIR", str(base))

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
    assert "whole_email" not in job_intake.handed_answer()
    switch(handover.WHOLE_EMAIL)
    assert job_intake.handed_answer()["whole_email"] is True


def test_a_seat_note_lands_on_the_emails_row_first_kept(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text=NOTE) == {"ok": True, "noted": False}
    smd_owed.hand_over_no_reply(db, REQUEST)
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text=NOTE) == {"ok": True, "noted": True}
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text="later")["noted"] is True
    (row,) = _rows(db)
    assert json.loads(row["envelope_json"])[seat_note.KEY] == [{"request_ref": REQUEST, "text": NOTE}]
    assert len(_rows(db)) == 1  # a note opens no row


def test_an_email_added_to_anothers_row_gets_its_note_there(ledger, switch) -> None:
    """A variation: the email is the second ask on the first email's row (``job_intake.attach``)."""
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


def test_off_a_seat_note_keeps_nothing(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch()
    smd_owed.hand_over_no_reply(db, REQUEST)
    assert _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref=REQUEST, text=NOTE) == {"ok": True, "noted": False}
    (row,) = _rows(db)
    assert seat_note.KEY not in json.loads(row["envelope_json"] or "{}")


def test_a_seat_note_needs_an_email_id(ledger, switch) -> None:
    db, _append, _pages = ledger
    switch(handover.WHOLE_EMAIL)
    with pytest.raises(ValueError):
        _verb(db, kind=smd_owed.KIND_SEAT_NOTE, request_ref="not-an-id", text=NOTE)


def test_the_validator_takes_the_option_and_refuses_an_unknown_one(tmp_path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runners" / "jobs"))
    from jobs import lane_proof

    good = tmp_path / "good.yaml"
    good.write_text("schema: 1\nlanes: {}\nrevoked: []\nhandover_options:\n  - whole_email\n", encoding="utf-8")
    assert lane_proof.validate(good) == []
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema: 1\nlanes: {}\nrevoked: []\nhandover_options:\n  - every_email\n", encoding="utf-8")
    assert lane_proof.validate(bad) == ["handover_options must be a list of ['whole_email']"]
