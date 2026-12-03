"""A held reply leaves SMD review once (2026-12-02).

THE FAILURE (fields only). A held files reply's review expired and the seat
wrote ``REPLY_HELD`` twice, 1 ms apart: two sweeper passes read the same
waiting row before either wrote its new status. The same race on an approve
sends the reply twice. Every value here is invented."""

from __future__ import annotations

import sqlite3
import time

import pytest

from shared import matter_file_review as rev
from tests.test_matter_file_reply import STAFF, lane  # noqa: F401 - the lane fixture


@pytest.fixture(autouse=True)
def _dirs(tmp_path, monkeypatch):
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    monkeypatch.setenv(rev.DECISIONS_DIR_ENV, str(tmp_path / "decisions"))
    sqlite3.connect(tmp_path / "audit.db").close()
    monkeypatch.setenv("SMD_AUDIT_DB_PATH", str(tmp_path / "audit.db"))
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "requests.db"))


def _held(**over):
    kw = dict(
        message_id="m-invented-1",
        to=STAFF,
        text="Words for the attorney.",
        html="",
        batches=[],
        matter_id="",
        session_id="s-invented",
    )
    kw.update(over)
    return rev.hold(**kw)


def _held_events(d1) -> list[dict]:
    return [m for a, m in d1.events() if a == "REPLY_HELD"]


def test_an_expired_row_two_passes_read_writes_one_reply_held(lane) -> None:  # noqa: F811 - the lane fixture
    """FALSIFIER: drop the claim from ``_review_one`` and both passes write the
    row and its REPLY_HELD, as on the seat."""
    mod, d1, sent, _spool, _b = lane
    _held(now=time.time() - rev.TTL_SECONDS - 5)
    (stale,) = rev.rows()  # both passes read the row while it still waits
    mod._review_one(stale)
    mod._review_one(stale)
    held = _held_events(d1)
    assert [h["reason"] for h in held] == ["matter_files_review_expired"] and sent == []
    assert rev.rows()[0]["status"] == rev.STATUS_EXPIRED


def test_a_rejected_row_two_passes_read_writes_one_reply_held(lane, monkeypatch) -> None:  # noqa: F811
    mod, d1, _sent, _spool, _b = lane
    _held()
    monkeypatch.setattr(rev, "decision", lambda r, **k: "reject")
    (stale,) = rev.rows()
    mod._review_one(stale)
    mod._review_one(stale)
    assert [h["reason"] for h in _held_events(d1)] == ["matter_files_review_rejected"]


def test_an_approved_row_two_passes_read_sends_once(lane, monkeypatch) -> None:  # noqa: F811
    mod, _d1, sent, _spool, _b = lane
    _held()
    monkeypatch.setattr(rev, "decision", lambda r, **k: "approve")
    (stale,) = rev.rows()
    mod._review_one(stale)
    mod._review_one(stale)
    assert len(sent) == 1 and rev.rows()[0]["status"] == rev.STATUS_SENT


def test_the_claim_is_one_file_beside_the_row_and_rows_ignore_it(tmp_path) -> None:
    row = _held()
    assert rev.claim_exit(row) and not rev.claim_exit(row)
    assert (rev.review_dir() / f"{row['id']}.claim").is_file()
    assert [r["id"] for r in rev.rows()] == [row["id"]]
    assert not rev.claim_exit({"id": "../escape"})


def test_a_second_register_keeps_the_one_sweeper(lane, monkeypatch, tmp_path) -> None:  # noqa: F811
    """Two sweeper threads pass over every row together; a second register
    must not start another while the first runs."""
    mod, _d1, _sent, _spool, _b = lane
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held-register.db"))
    started: list[object] = []

    class _Alive:
        def is_alive(self) -> bool:
            return True

    def start(**_kw):
        t = _Alive()
        started.append(t)
        return t

    monkeypatch.setattr(mod.sweeper, "start_sweeper_thread", start)
    monkeypatch.setattr(mod, "_SWEEPER", None, raising=False)
    mod._start_held_release()
    mod._start_held_release()
    assert len(started) == 1 and mod._SWEEPER is started[0]
