"""Nothing sits and nothing is dropped (#4658 review, from the client seat): every open owed row gets an owner,
and a row answered since it opened is closed (``workspace_broker/owed_owner.py``). Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from workspace_broker import handover, owed_owner, smd_owed

LATER = timedelta(hours=2)


@pytest.fixture
def db(tmp_path):
    pages: list[dict] = []

    def append(row: dict) -> str:
        pages.append(json.loads(row["metadata"]))
        return f"row{len(pages)}"

    return str(tmp_path / "audit.db"), append, pages


def _switch(monkeypatch, *reasons: str) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset(reasons))


def _row(path: str, ref: str) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone())
    finally:
        conn.close()


def _record(path: str, append, ref: str, kind: str = "drafting_refused", code: str = "a_stop_never_seen_before"):
    assert smd_owed.record(path, append, kind, ref, "invented detail", refusal_code=code) is True
    return _row(path, ref)


NONE = {"workspace": [], "hand_work": [], "smd": []}


def _target(monkeypatch, *listed: str) -> None:
    """The seat's one setting (lane-proofs.yaml ``ownerless_rows_to``), as authored."""
    from workspace_broker import lane_takers

    real = lane_takers.authored_list
    monkeypatch.setattr(
        lane_takers, "authored_list", lambda key: list(listed) if key == owed_owner.TARGET_KEY else real(key)
    )


def test_a_row_of_a_stop_never_seen_before_is_taken_by_the_hand_process_never_left(db, monkeypatch) -> None:
    """By default an ownerless row the workspace may take goes to the HAND-WORK path: paged, and one inbox task on
    the workspace for the person who runs the hand process, never the automatic hand-over while its second reader
    is not trusted alone. FALSIFIER: give an owner only to a listed stop and this row sits with no taker, no job
    and no reply; default it to the automatic hand-over and it files on its own."""
    path, append, pages = db
    _switch(monkeypatch, handover.UNFAMILIAR_REQUEST)
    _target(monkeypatch)
    row = _record(path, append, "<CAnew1@mail.firm.example>")
    assert row["taker"] == "" and row["reason"] == ""  # recorded the old way: nobody has it yet
    now = datetime.now(timezone.utc)
    assert owed_owner.adopt(path, append, now) == NONE  # inside the unclaimed clock
    before = len(pages)
    got = owed_owner.adopt(path, append, now + LATER)
    assert got == {**NONE, "hand_work": [row["id"]]}
    taken = _row(path, "<CAnew1@mail.firm.example>")
    assert (taken["taker"], taken["reason"]) == ("hand_work", "")
    assert len(pages) == before + 1 and "the hand process has it" in pages[-1]["detail"]


def test_the_one_setting_flips_the_default_to_the_automatic_hand_over_without_code(db, monkeypatch) -> None:
    path, append, pages = db
    _switch(monkeypatch, handover.UNFAMILIAR_REQUEST)
    _target(monkeypatch, "workspace")
    row = _record(path, append, "<CAnew2@mail.firm.example>")
    before = len(pages)
    got = owed_owner.adopt(path, append, datetime.now(timezone.utc) + LATER)
    assert got == {**NONE, "workspace": [row["id"]]}
    taken = _row(path, "<CAnew2@mail.firm.example>")
    assert (taken["taker"], taken["reason"]) == ("workspace", handover.UNFAMILIAR_REQUEST) and taken["deadline_at"]
    assert len(pages) == before  # its own deadline pages, as any hand-over's


def test_a_named_exception_or_a_reason_switched_off_goes_to_smd_with_a_page(db, monkeypatch) -> None:
    """Only the named exceptions (a declined spend here) and a reason the seat's switch has off are SMD's, paged."""
    path, append, pages = db
    _switch(monkeypatch, handover.UNFAMILIAR_REQUEST)
    _target(monkeypatch, "workspace")
    declined = _record(path, append, "<CAdeclined@mail.firm.example>", code="cost_declined")
    _switch(monkeypatch)  # the switch off: nothing goes to the workspace
    off = _record(path, append, "<CAoff@mail.firm.example>")
    before = len(pages)
    got = owed_owner.adopt(path, append, datetime.now(timezone.utc) + LATER)
    assert sorted(got["smd"]) == sorted([declined["id"], off["id"]]) and got["workspace"] == got["hand_work"] == []
    assert {_row(path, r)["taker"] for r in ("<CAdeclined@mail.firm.example>", "<CAoff@mail.firm.example>")} == {"smd"}
    assert len(pages) == before + 2 and all("no owner" in str(p.get("detail")) for p in pages[before:])
    assert owed_owner.adopt(path, append, datetime.now(timezone.utc) + LATER) == NONE


def test_smds_own_tasks_and_rows_with_an_owner_are_left_as_they_are(db, monkeypatch) -> None:
    path, append, _ = db
    _switch(monkeypatch, handover.UNFAMILIAR_REQUEST)
    task = _record(path, append, "<CAtask@mail.firm.example>", kind=smd_owed.KIND_RULE, code=smd_owed.KIND_RULE)
    assert owed_owner.adopt(path, append, datetime.now(timezone.utc) + LATER) == NONE
    assert _row(path, "<CAtask@mail.firm.example>")["taker"] == "" and task["kind"] == smd_owed.KIND_RULE


def _note(path: str, ref: str, sent: str) -> None:
    """A note sent to the email, as the note lane records it (its real table, invented values)."""
    from workspace_broker.tests.test_handover_return import _lane_job, _set

    _lane_job(path, "note_jobs", "01JNQTE0000000000000000000", ref)
    _set(path, "note_jobs", "id", "01JNQTE0000000000000000000", reply_sent_at=sent)


def _reply(path: str, ref: str, ts: str) -> None:
    from workspace_broker.audit_ledger import CREATE_TABLE_SQL

    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(CREATE_TABLE_SQL)
            conn.execute(
                "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?, ?, 'REPLY_SENT', 'x', ?)",
                (f"r-{ref}-{ts}", ts, json.dumps({"in_reply_to": ref})),
            )
    finally:
        conn.close()


def test_a_row_its_own_email_was_answered_for_later_is_closed(db, monkeypatch) -> None:
    """A later note to its own email, or a second reply this mailbox sent to it (the first is the row's own
    acknowledgment), closes the row. FALSIFIER: close on the acknowledgment alone and every owed row closes as it
    opens."""
    path, append, _ = db
    _switch(monkeypatch)
    noted = _record(path, append, "<CAnoted@mail.firm.example>", kind="reply_not_fulfilled", code="looking_into")
    twice = _record(path, append, "<CAtwice@mail.firm.example>", kind="reply_not_fulfilled", code="looking_into")
    once = _record(path, append, "<CAonce@mail.firm.example>", kind="reply_not_fulfilled", code="looking_into")
    later = handover.stamp(datetime.now(timezone.utc) + timedelta(minutes=5))
    _note(path, "<CAnoted@mail.firm.example>", later)
    for ts in (later, handover.stamp(datetime.now(timezone.utc) + timedelta(minutes=9))):
        _reply(path, "<CAtwice@mail.firm.example>", ts)
    _reply(path, "<CAonce@mail.firm.example>", later)  # its acknowledgment only
    closed = owed_owner.close_answered(path)
    assert sorted(closed) == sorted([noted["id"], twice["id"]])
    assert _row(path, "<CAnoted@mail.firm.example>")["closed_why"] == "answered_later:note"
    assert _row(path, "<CAonce@mail.firm.example>")["closed_at"] is None and once["id"] not in closed
