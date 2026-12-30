"""A file a handed-over request delivered, cited by a note and corrected by SMD (``handover_correct.py``,
``note_filed.py``). Real intake, delivery, ledgers and note verbs; every value is invented."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_note_send as ns
import test_note_verbs as nv
import test_reply_binding as rb
from workspace_broker import handover, handover_return, smd_owed

A, B, C = "a" * 64, "b" * 64, "c" * 64
MATTER = "0a1b2c3d-1111-4222-8333-444455556666"


@pytest.fixture
def seat(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"change_to_filed"}))
    return nv._seat(tmp_path)


def _file(sha: str = A, file_id: str = "F-1") -> dict:
    return {"file_id": file_id, "name": f"{file_id}.docx", "bytes": 10, "sha256": sha}


def _open(broker, n: int = 1, thread: str = "CONV-1") -> str:
    """A handed-over request whose email the mailbox holds in ``thread``; its row's id."""
    ref = f"<ask-{n}@firm.example>"
    nv._place(broker, "medchron", f"01PLACEHOLDER{n}", ref, thread)
    db = broker.audit_db_path
    env = {
        "lane": "drafting",
        "request_ref": ref,
        "document_class": "mediation_brief",
        "matter": {"number": "900417", "id": MATTER},
    }
    assert smd_owed.owe_drafting(db, broker.ledger.append, env, "prior_filed_by_smd") is True
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
    finally:
        conn.close()


def _deliver(broker, owed: str, *files: dict, at: str = "") -> None:
    assert handover_return.deliver(broker.audit_db_path, None, owed, "revision", list(files), [])["delivered"] is True
    if at:
        _sql(broker, "UPDATE handover_deliveries SET delivered_at = ? WHERE owed_id = ?", at, owed)


def _sql(broker, statement: str, *args) -> None:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute(statement, args)
        conn.commit()
    finally:
        conn.close()


def _kept(broker, owed: str) -> list[dict]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        got = conn.execute("SELECT files_json FROM handover_deliveries WHERE owed_id = ?", (owed,)).fetchone()
    finally:
        conn.close()
    return json.loads(got[0]) if got else []


def _correct(broker, owed: str, *files: dict, uid: int = 0, **extra) -> dict:
    named = [{k: f[k] for k in ("file_id", "bytes", "sha256")} for f in files]
    return nv._call(broker, "handover_correct", uid=uid, owed_id=owed, files=named, **extra)


def _note(broker, *shas: str) -> dict:
    return ns._send(broker, text=nv.NOTE_FACTS, filed=[{"sha256": s, "text": nv.FILED_BODY} for s in shas])


def test_a_note_may_cite_a_document_a_handed_over_request_delivered(seat) -> None:
    """THE FAULT: no seat job proved it, so every note citing one was refused. FALSIFIER: drop the hand-overs' read."""
    broker, box = seat
    _deliver(broker, _open(broker), _file())
    assert _note(broker, A)["outcome"] == "sent" and len(ns._posts(box)) == 1


def test_a_corrected_document_is_cited_at_its_new_bytes_and_no_longer_at_the_old(seat) -> None:
    broker, _ = seat
    owed = _open(broker)
    _deliver(broker, owed, _file(), _file(C, "F-2"))
    assert _note(broker, B)["code"] == "filed_unrecorded"
    assert _correct(broker, owed, {**_file(B), "bytes": 12}) == {"ok": True, "recorded": 1}
    assert _note(broker, A)["code"] == "filed_unrecorded"  # the version it replaced states what was wrong
    first, second = _kept(broker, owed)
    assert (first["sha256"], first["bytes"], first["name"]) == (B, 12, "F-1.docx")
    assert [w["sha256"] for w in first["corrected"]] == [A] and second == _file(C, "F-2")
    [row] = rb._rows(broker, "DELIVERY_CORRECTED")
    assert row["owed_id"] == owed and row["files"] == [{"file_id": "F-1", "was": A, "sha256": B}]
    assert _note(broker, B, C)["outcome"] == "sent"


def test_a_correction_recorded_again_changes_nothing_and_a_second_one_keeps_both_earlier_shas(seat) -> None:
    broker, _ = seat
    owed = _open(broker)
    _deliver(broker, owed, _file())
    _correct(broker, owed, _file(B))
    kept = _kept(broker, owed)
    assert _correct(broker, owed, _file(B)) == {"ok": True, "recorded": 0} and _kept(broker, owed) == kept
    assert len(rb._rows(broker, "DELIVERY_CORRECTED")) == 1
    _correct(broker, owed, _file(C))
    assert [w["sha256"] for w in _kept(broker, owed)[0]["corrected"]] == [A, B]


@pytest.mark.parametrize("look", [True, False])
def test_what_is_not_this_delivery_is_refused_and_nothing_changes(seat, look: bool) -> None:
    broker, _ = seat
    owed = _open(broker)
    assert _correct(broker, owed, _file(B), look=look)["error"] == "not_delivered"
    _deliver(broker, owed, _file())
    mixed = _correct(broker, owed, _file(B), _file(B, "F-9"), look=look)  # one held, one not: neither is taken
    assert mixed["error"] == "not_in_delivery" and _kept(broker, owed) == [_file()]
    assert _correct(broker, owed, look=look)["error"] == "no_files"
    assert _correct(broker, owed, {**_file(), "sha256": "x"}, look=look)["error"] == "unproven_filing"
    assert _correct(broker, "01JNOSVCHROW00000000000000", _file(B), look=look)["error"] in ("no_such_row", "bad_id")
    assert rb._rows(broker, "DELIVERY_CORRECTED") == []


def test_the_look_names_the_matter_and_writes_nothing_and_only_root_may_ask(seat) -> None:
    broker, _ = seat
    owed = _open(broker)
    _deliver(broker, owed, _file(), _file(C, "F-2"))
    out = _correct(broker, owed, _file(B), look=True)
    assert out["row"]["matter_id"] == MATTER and out["files"] == [_file()] == _kept(broker, owed)[:1]
    with pytest.raises(PermissionError):
        _correct(broker, owed, _file(B), uid=10000)
    assert _kept(broker, owed)[0] == _file()


def test_a_delivery_in_another_thread_vouches_for_nothing_corrected_or_not(seat) -> None:
    broker, _ = seat
    owed = _open(broker, thread="CONV-OTHER")
    _deliver(broker, owed, _file())
    _correct(broker, owed, _file(B))
    assert _note(broker, B)["code"] == "filed_unrecorded" and nv._notes(broker) == []
    here = _open(broker, 2)
    _deliver(broker, here, _file(B))  # the same bytes, delivered in this thread too
    assert _note(broker, B)["outcome"] == "sent"


def test_a_version_a_later_request_replaced_is_no_longer_cited(seat) -> None:
    """One thread, one file, two deliveries. The replaced version states what the firm no longer has. FALSIFIER: take
    a sha from any delivery in the thread and A is sent."""
    broker, _ = seat
    _deliver(broker, _open(broker, 1), _file(B), at="2026-12-02T00:00:00Z")  # the newest is not the last row read
    _deliver(broker, _open(broker, 2), _file(A), _file(C, "F-2"), at="2026-12-01T00:00:00Z")
    assert _note(broker, A)["code"] == "filed_unrecorded" and nv._notes(broker) == []
    assert _note(broker, B, C)["outcome"] == "sent"  # F-2 has no later version, so its earlier delivery stands


@pytest.mark.parametrize("through", [0, 1])
def test_a_correction_through_either_delivery_replaces_the_version_both_recorded(seat, through: int) -> None:
    broker, _ = seat
    rows = [_open(broker, 1), _open(broker, 2)]
    for owed in rows:
        _deliver(broker, owed, _file(A), at="2026-12-01T00:00:00Z")
    assert _correct(broker, rows[through], _file(B))["recorded"] == 1
    assert _note(broker, A)["code"] == "filed_unrecorded" and nv._notes(broker) == []
    assert _note(broker, B)["outcome"] == "sent"


@pytest.mark.parametrize("here_first", [True, False])
def test_the_same_bytes_delivered_in_two_threads_vouch_in_each(seat, here_first: bool) -> None:
    """The later delivery replaced nothing: it is the bytes that are compared, never the rows."""
    broker, _ = seat
    here, there = ("2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z")[:: 1 if here_first else -1]
    _deliver(broker, _open(broker, 1), _file(A), at=here)
    _deliver(broker, _open(broker, 2, thread="CONV-OTHER"), _file(A), at=there)
    assert _note(broker, A)["outcome"] == "sent"


@pytest.mark.parametrize("order", [(A, B), (B, A)])
def test_two_versions_recorded_at_one_time_both_vouch_whichever_is_read_first(seat, order) -> None:
    broker, _ = seat
    for n, sha in enumerate(order, 1):
        _deliver(broker, _open(broker, n), _file(sha), at="2026-12-01T00:00:00Z")
    assert _note(broker, A, B)["outcome"] == "sent"


def test_a_mailbox_that_cannot_place_the_request_is_its_own_refusal(seat) -> None:
    broker, box = seat
    _deliver(broker, _open(broker), _file())
    box.requests_fail = True
    assert _note(broker, A)["code"] == "filed_unreadable" and nv._notes(broker) == []


def test_a_seat_with_no_hand_over_table_or_an_unreadable_record_keeps_the_old_proofs(seat) -> None:
    broker, _ = seat
    assert _note(broker, nv.SHA_B)["code"] == "filed_unrecorded"  # no table: not filed, never an error
    nv._prove(broker, nv.SHA_A)
    ns._drafting_columns(broker)
    _deliver(broker, _open(broker), _file(B))
    _sql(broker, "UPDATE handover_deliveries SET files_json = '{'")
    assert _note(broker, B)["code"] == "filed_unrecorded"
    assert _note(broker, nv.SHA_A)["outcome"] == "sent"


def test_the_matters_next_request_starts_from_the_corrected_bytes(seat) -> None:
    """Two requests delivered one file; SMD corrected it through the EARLIER one's delivery. The file's newest bytes
    stand for it. FALSIFIER: order by the delivery alone and the next request starts from what was corrected."""
    broker, _ = seat
    first, second = _open(broker), _open(broker, 2)
    _deliver(broker, first, _file(), at="2026-12-01T00:00:00Z")
    _deliver(broker, second, _file(C), _file(C, "F-2"), at="2026-12-02T00:00:00Z")
    env = {"lane": "drafting", "matter": {"id": MATTER}}

    def starts() -> dict[str, tuple[str, int]]:
        got = handover_return._delivered_files(broker.audit_db_path, env, "mediation_brief", "next")
        return {f["file_id"]: (f["sha256"], f["size"]) for f in got}

    assert starts() == {"F-1": (C, 10), "F-2": (C, 10)}
    _correct(broker, first, {**_file(B), "bytes": 12})
    assert starts() == {"F-1": (B, 12), "F-2": (C, 10)}
    third = _open(broker, 3)
    _deliver(broker, third, _file("f" * 64), at="2999-01-01T00:00:00Z")  # a later revision stands again
    assert starts()["F-1"][0] == "f" * 64
