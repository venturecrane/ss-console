"""Nothing sits unseen (#4658 review, from the client seat): an open owed row with no owner pages SMD once and
changes nothing else (``workspace_broker/owed_owner.py``). Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from workspace_broker import handover, owed_owner, smd_owed


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset())  # today's path: the row has no owner
    pages: list[dict] = []

    def append(row: dict) -> str:
        pages.append(json.loads(row["metadata"]))
        return f"row{len(pages)}"

    return str(tmp_path / "audit.db"), append, pages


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


def _age(path: str, owed: str, by: timedelta) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            at = handover.stamp(datetime.now(timezone.utc) - by)
            conn.execute("UPDATE smd_owed SET created_at = ? WHERE id = ?", (at, owed))
    finally:
        conn.close()


def test_a_row_of_a_stop_never_seen_before_is_noticed_once_and_left_as_it_is(db) -> None:
    """FALSIFIER: notice only a listed stop and this row sits with no taker, no job and no reply, unseen."""
    path, append, pages = db
    row = _record(path, append, "<CAnew1@mail.firm.example>")
    assert owed_owner.notice(path, append) == []  # inside the unclaimed clock
    _age(path, row["id"], timedelta(hours=2))
    before = len(pages)
    assert owed_owner.notice(path, append) == [row["id"]]
    assert len(pages) == before + 1
    assert pages[-1]["detail"] == "owed row with no owner: drafting_refused:a_stop_never_seen_before"
    assert owed_owner.notice(path, append) == []  # once
    after = _row(path, "<CAnew1@mail.firm.example>")
    assert (after["taker"], after["reason"], after["closed_at"]) == ("", "", None)  # notice only


def test_an_old_row_is_never_paged_in_a_burst_and_smds_own_tasks_are_left_out(db) -> None:
    path, append, pages = db
    old = _record(path, append, "<CAold@mail.firm.example>")
    _age(path, old["id"], timedelta(days=5))
    task = _record(path, append, "<CAtask@mail.firm.example>", kind=smd_owed.KIND_RULE, code=smd_owed.KIND_RULE)
    _age(path, task["id"], timedelta(hours=2))
    before = len(pages)
    assert owed_owner.notice(path, append) == [] and len(pages) == before  # the triage lists the old one instead


def test_a_page_that_did_not_land_is_tried_again(db) -> None:
    path, append, _ = db
    row = _record(path, append, "<CAretry@mail.firm.example>")
    _age(path, row["id"], timedelta(hours=2))
    assert owed_owner.notice(path, lambda r: None) == []
    assert owed_owner.notice(path, append) == [row["id"]]
