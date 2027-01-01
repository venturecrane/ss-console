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


def test_a_rejected_row_keeps_the_cause_smd_named(lane, monkeypatch) -> None:  # noqa: F811
    """FALSIFIER: the sweeper finished a rejected row with no cause, so the
    records task it answered could not say which miss it was."""
    mod, d1, sent, _spool, _b = lane
    _held()
    monkeypatch.setattr(rev, "decision", lambda r, **k: "reject")
    monkeypatch.setattr(rev, "reject_reason", lambda _d, r: "wrong_pages")
    (row,) = rev.rows()
    mod._review_one(row)
    (done,) = rev.rows()
    assert sent == [] and (done["status"], done["reject_reason"]) == (
        rev.STATUS_REJECTED,
        "wrong_pages",
    )
    assert [h.get("reject_reason") for h in _held_events(d1)] == ["wrong_pages"]


def test_a_cause_that_cannot_be_read_never_strands_the_claim(lane, monkeypatch) -> None:  # noqa: F811
    """FALSIFIER (review c): the cause was read after the exit claim, so an
    error reading it left the claim with no new status and the row never left
    review. Now ``reject_reason`` never raises: an error is no cause."""
    mod, d1, sent, _spool, _b = lane
    row = _held()
    monkeypatch.setattr(rev, "decision", lambda r, **k: "reject")

    from records_contract import review_row

    def broken():
        raise RuntimeError("unreadable (invented)")

    monkeypatch.setattr(review_row, "decisions_dir", broken)
    mod._review_one(rev.rows()[0])
    (done,) = rev.rows()
    assert sent == [] and (done["status"], done.get("reject_reason") or "") == (
        rev.STATUS_REJECTED,
        "",
    )
    assert row["id"] == done["id"]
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


@pytest.mark.parametrize("word", ["", "reject", "approve"])
def test_a_status_write_that_raises_drops_the_claim(lane, monkeypatch, word) -> None:  # noqa: F811
    """The claim is taken, then the row's status write raises (a full disk, a
    permission): the claim goes with the error, so the next pass can still act
    on the row. FALSIFIER: call plain ``finish`` in ``_review_one`` and the
    claim stays, and the row never leaves review."""
    mod, d1, sent, _spool, _b = lane
    row = _held(now=time.time() - rev.TTL_SECONDS - 5) if not word else _held()
    if word:
        monkeypatch.setattr(rev, "decision", lambda r, **k: word)
    real = rev.write_row
    calls = {"n": 0}

    def flaky(r, d=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full (invented)")
        return real(r, d)

    monkeypatch.setattr(rev, "write_row", flaky)
    (stale,) = rev.rows()
    with pytest.raises(OSError):
        mod._review_one(stale)
    assert not (rev.review_dir() / f"{row['id']}.claim").exists()
    assert rev.rows()[0]["status"] == rev.STATUS_REVIEW and sent == []
    mod._review_one(rev.rows()[0])
    want = {"": rev.STATUS_EXPIRED, "reject": rev.STATUS_REJECTED, "approve": rev.STATUS_SENT}[word]
    assert rev.rows()[0]["status"] == want and len(sent) == (1 if word == "approve" else 0)
    assert len(_held_events(d1)) == (0 if word == "approve" else 1)


def _boot(mod, monkeypatch, tmp_path, *, alive: bool = False) -> list[dict]:
    """Register the held-reply release with a fake sweeper; returns the pages."""
    pages: list[dict] = []
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held-boot.db"))
    monkeypatch.setattr(mod, "_notify_hold", lambda **kw: pages.append(kw))
    monkeypatch.setattr(mod.sweeper, "start_sweeper_thread", lambda **_kw: object())

    class _Thread:
        def is_alive(self) -> bool:
            return alive

    monkeypatch.setattr(mod, "_SWEEPER", _Thread() if alive else None, raising=False)
    mod._start_held_release()
    return pages


def test_a_claimed_review_row_at_boot_is_failed_paged_and_not_sent(
    lane,  # noqa: F811
    monkeypatch,
    tmp_path,
) -> None:
    """A process died between a row's exit claim and its new status: at the
    next boot the row is failed and paged, never left waiting forever and
    never sent. FALSIFIER: drop ``fail_claimed_on_boot`` from register and the
    row stays in review with no page."""
    mod, d1, sent, _spool, _b = lane
    claimed, untouched = _held(message_id="m-claimed"), _held(message_id="m-waiting")
    assert rev.claim_exit(claimed)
    pages = _boot(mod, monkeypatch, tmp_path)
    by_id = {r["id"]: r["status"] for r in rev.rows()}
    assert by_id == {claimed["id"]: rev.STATUS_FAILED, untouched["id"]: rev.STATUS_REVIEW}
    assert [(p["reason"], p["pending"]) for p in pages] == [("hold_interrupted", 1)]
    mod._review_one(next(r for r in rev.rows() if r["id"] == claimed["id"]))
    assert sent == [] and _held_events(d1) == []


def test_a_second_register_leaves_a_live_sweepers_claim_alone(lane, monkeypatch, tmp_path) -> None:  # noqa: F811
    """While a sweeper runs, a claim may be a pass in flight, not a death."""
    mod, _d1, _sent, _spool, _b = lane
    row = _held()
    assert rev.claim_exit(row)
    assert _boot(mod, monkeypatch, tmp_path, alive=True) == []
    assert rev.rows()[0]["status"] == rev.STATUS_REVIEW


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
