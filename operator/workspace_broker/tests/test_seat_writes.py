"""What the Operator already did on a request's matter reaches the workspace from the seat's write record
(``seat_writes.py``), driven through one real broker: its write-record verb, its rows and the workspace's own read of
one. Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from document_deliverables.plumbing import Row
from document_deliverables.coordinator import thread
from workspace_broker import handed_return, seat_note, seat_writes, smd_owed
from core.recorder import verbs as audit_verbs
from workspace_broker.tests import broker_kit

EMAIL, EMAIL_2 = "AAMkINVENTED-one=", "AAMkINVENTED-two="
M_A, M_B = "7f3c1e2a-0b4d-4e5f-9a8b-1c2d3e4f5a6b", "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"


class Seat:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp, self.n = tmp_path, 0
        self.broker = broker_kit._broker(tmp_path)

    def arrives(self, email: str) -> None:
        row = {
            "action_type": "INBOUND_RECEIVED",
            "actor": "agent",
            "metadata": json.dumps({"vendor_message_id": email}),
        }
        self.broker.ledger.append(row)

    def writes(self, method: str, path: str, *, status: object = 200, by: str = "operator", **more: object) -> None:
        """One write as the connector records it: its intent, and its outcome unless ``status`` is "lost"."""
        self.n += 1
        matter = path.split("/")[2] if path.startswith("/matters/") else None
        base = {"action_type": "SMOKEBALL_WRITE", "write_id": f"{self.n:032x}", "actor": by, "method": method}
        base |= {"path": path, "matter_id": more.pop("matter_id", matter), "folder_id": more.pop("folder_id", None)}
        rows = [{**base, "phase": "intent"}]
        if status != "lost":
            rows.append({**base, "phase": "result", "status": status, **more})
        for row in rows:
            assert broker_kit._call(self.broker, action="smokeball_write_append", row=row)["ok"] is True

    def copies(self, matter: str, file_id: str, folder: str, *, sent: object = 200) -> None:
        files = f"/matters/{matter}/documents/files"
        self.writes("POST", files, returned_id=file_id, folder_id=folder)
        self.writes("PUT", f"{files}/{file_id}/content", status=sent)

    def looks_into(self, email: str, matter: str | None) -> str:
        """The row the turn's own "let me look into that" opens, its matter the seat's guess; its id."""
        ask = {"kind": smd_owed.KIND_NOT_FULFILLED, "request_ref": email, "code": "looking_into"}
        ask |= {"matter": {"id": matter, "number": ""}} if matter else {}
        assert broker_kit._call(self.broker, action="smd_owed_record", **ask)["smd_told"] is True
        conn = sqlite3.connect(self.broker.audit_db_path)
        try:
            return conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (email,)).fetchone()[0]
        finally:
            conn.close()

    def told(self, owed: str) -> str:
        """The note as the Lead's own thread lays it out."""
        raw = handed_return.read_row(self.broker.audit_db_path, owed)
        return thread.notes(Row(owed, raw["request_ref"], "", "", raw=raw))


@pytest.fixture
def seat(tmp_path, monkeypatch) -> Seat:
    (tmp_path / "proofs").mkdir()
    (tmp_path / "proofs" / "kind-proofs.yaml").write_text(
        "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons: [request, no_reply, could_not_reply]\n"
        "handed_options: [whole_email]\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(tmp_path / "proofs"))
    monkeypatch.setattr(audit_verbs, "peer_parent_pid", lambda _pid: 42)  # the gateway's child
    found = Seat(tmp_path / "broker")
    found.arrives(EMAIL)
    return found


def test_copies_before_the_look_into_reply_are_told_with_their_folder(seat: Seat) -> None:
    seat.copies(M_A, "f-7", "d-2")
    owed = seat.looks_into(EMAIL, M_A)
    done = f"{seat_writes.DONE.format(matter=M_A)}\n- put file f-7 in folder d-2"
    assert seat.told(owed) == f"Email: {EMAIL}\n\n{done}"
    seat.copies(M_A, "f-9", "d-2")  # and one that lands after the row was first read
    assert seat.told(owed).endswith("- put file f-7 in folder d-2\n- put file f-9 in folder d-2")


def test_a_restart_between_the_act_and_the_read_loses_nothing(seat: Seat) -> None:
    seat.copies(M_A, "f-7", "d-2")
    owed = seat.looks_into(EMAIL, M_A)
    before = seat.told(owed)
    seat.broker = broker_kit._broker(seat.tmp)
    assert "f-7" in before and seat.told(owed) == before


def test_a_write_that_failed_is_not_told(seat: Seat) -> None:
    seat.writes("PATCH", f"/matters/{M_A}/documents/files/f-3", status=403, folder_id="d-2", error="refused")
    owed = seat.looks_into(EMAIL, M_A)
    assert seat.told(owed) == f"Email: {EMAIL}\n\n{seat_writes.NOTHING.format(matter=M_A)}"


def test_a_refused_submit_wrote_nothing_and_a_note_that_claims_one_stands_beside_that(seat: Seat) -> None:
    """A refused submit sends the client's system nothing, so the record holds nothing to list as done."""
    owed = seat.looks_into(EMAIL, M_A)
    assert seat_note.keep(seat.broker.audit_db_path, EMAIL, "The papers are in the binder.") is True
    told = seat.told(owed)
    assert "The papers are in the binder." in told and told.endswith(seat_writes.NOTHING.format(matter=M_A))


@pytest.mark.parametrize("status", ["lost", None, 502])
def test_a_write_with_no_known_outcome_is_said_to_be_unknown(seat: Seat, status: object) -> None:
    seat.writes("POST", f"/matters/{M_A}/memos", status=status)
    owed = seat.looks_into(EMAIL, M_A)
    assert seat.told(owed).endswith(f"{seat_writes.UNKNOWN.format(matter=M_A)}\n- made memos")


def test_both_workspace_readers_leave_an_act_of_unknown_outcome_to_be_done() -> None:
    """The words printed beside a note forbid redoing what it lists; what the note calls "yours" is not forbidden."""
    from document_deliverables.support import tool_says

    assert "yours" in seat_writes.UNKNOWN
    for words in (thread.NOTE_WORDS, tool_says.SEAT_NOTE_HEAD):
        assert "unless the note says one is yours" in words[0]


@pytest.mark.parametrize("sent", ["lost", None, 403])
def test_a_copy_whose_bytes_never_landed_is_not_said_to_be_there(seat: Seat, sent: object) -> None:
    """The vendor made the file's record; its bytes are a second write."""
    seat.copies(M_A, "f-7", "d-2", sent=sent)
    told = seat.told(seat.looks_into(EMAIL, M_A))
    assert seat_writes.DONE.format(matter=M_A) not in told
    assert told.endswith(f"{seat_writes.UNKNOWN.format(matter=M_A)}\n- put file f-7 in folder d-2")


def test_two_emails_at_once_on_different_matters_each_get_their_own(seat: Seat) -> None:
    seat.arrives(EMAIL_2)
    seat.copies(M_A, "f-a", "d-1")
    seat.copies(M_B, "f-b", "d-2")
    one, two = seat.looks_into(EMAIL, M_A), seat.looks_into(EMAIL_2, M_B)
    assert "f-a" in seat.told(one) and "f-b" not in seat.told(one)
    assert "f-b" in seat.told(two) and "f-a" not in seat.told(two)


def test_only_the_operators_writes_since_the_email_arrived_are_told(seat: Seat) -> None:
    """Not SMD's or the workspace's, and not what was there before the email."""
    conn = sqlite3.connect(seat.broker.audit_db_path)
    with conn:
        conn.execute("UPDATE audit_log SET ts = '2031-01-02T00:00:00.000Z'")  # the email arrives later than the copy
    conn.close()
    seat.copies(M_A, "f-old", "d-1")
    seat.writes("PATCH", f"/matters/{M_A}/documents/files/f-ours", by="workspace", folder_id="d-1")
    assert seat.told(seat.looks_into(EMAIL, M_A)).endswith(seat_writes.NOTHING.format(matter=M_A))


def test_a_move_a_task_and_a_new_folder_are_told_as_what_they_are(seat: Seat) -> None:
    """Kinds the miss did not have; the task's matter is the one its body named."""
    seat.writes("POST", f"/matters/{M_A}/documents/folders", returned_id="d-9")
    seat.writes("PATCH", f"/matters/{M_A}/documents/files/f-3", folder_id="d-9", status=202)
    seat.writes("POST", "/tasks", matter_id=M_A, returned_id="t-1")
    lines = seat.told(seat.looks_into(EMAIL, M_A)).split("\n- ")[1:]
    assert lines == ["made documents/folders, id d-9", "changed file f-3, now in folder d-9", "made tasks, id t-1"]


def test_an_email_with_no_record_of_arriving_is_said_so_never_read_as_nothing_done(seat: Seat) -> None:
    seat.copies(M_A, "f-7", "d-2")
    assert seat.told(seat.looks_into(EMAIL_2, M_A)).endswith(seat_writes.UNREAD)


def test_a_row_with_no_matter_yet_is_told_nothing_and_the_row_keeps_no_account(seat: Seat) -> None:
    seat.copies(M_A, "f-7", "d-2")
    assert seat.told(seat.looks_into(EMAIL, None)) == ""
    seat.arrives(EMAIL_2)
    owed = seat.looks_into(EMAIL_2, M_A)
    seat.told(owed)
    conn = sqlite3.connect(seat.broker.audit_db_path)
    kept = conn.execute("SELECT envelope_json FROM smd_owed WHERE id = ?", (owed,)).fetchone()[0]
    conn.close()
    assert seat_note.KEY not in json.loads(kept)


def test_a_look_into_rows_turn_holds_the_workspaces_reply_until_it_ends(seat: Seat) -> None:
    """The seat's word names the row as the row does: by the transport's id, which is no RFC id."""
    owed = seat.looks_into(EMAIL, M_A)
    db = seat.broker.audit_db_path
    assert handed_return.read_row(db, owed)["seat_turn_open"] is False
    assert broker_kit._call(seat.broker, action="smd_owed_record", kind="seat_turn", request_ref=EMAIL)["open"] is True
    assert handed_return.read_row(db, owed)["seat_turn_open"] is True
    ended = {"action": "smd_owed_record", "kind": "seat_note", "request_ref": EMAIL, "text": ""}
    assert broker_kit._call(seat.broker, **ended)["noted"] is True
    assert handed_return.read_row(db, owed)["seat_turn_open"] is False
