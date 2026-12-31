"""A handed request row the firm's workspace STAGED for SMD's check (handover_settle.py ``stage``): the row stays open
and the workspace's, and its deadline moves to the staged one, so the seat's 3-hour clock never ends a finished
result that only waits on the check. Every value is invented."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from workspace_broker import handover, handover_return, handover_settle, smd_owed
from workspace_broker.tests.test_handover_return import _open, _row, db, switched  # noqa: F401 - fixtures pytest uses by name
from workspace_broker.tests.test_reply_binding import FakeMailbox, _broker


def _ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def test_a_staged_row_keeps_its_owner_and_its_deadline_moves_to_the_staged_one(db, switched) -> None:
    path, append, pages = db
    switched("change_to_filed")
    owed = _open(path, append)
    before = _row(path, owed)
    got = handover_settle.stage(path, owed)
    after = _row(path, owed)
    assert got["staged"] is True and after["staged_at"] and after["taker"] == handover.TAKER_WORKSPACE
    assert after["closed_at"] is None
    moved = _ts(after["deadline_at"]) - _ts(after["staged_at"])
    # The two stamps are written separately, so they may differ by a few milliseconds.
    assert abs(moved - handover.STAGED_DEADLINE) < timedelta(seconds=1) and _ts(after["deadline_at"]) > _ts(
        before["deadline_at"]
    )
    # Staged once: a second mark changes nothing.
    assert handover_settle.stage(path, owed)["staged"] is False and _row(path, owed) == after


def test_the_seats_sweep_does_not_end_a_staged_row_at_the_old_deadline(db, switched) -> None:
    """FALSIFIER: without the move, the sweep past three hours ends the row could-not and pages."""
    path, append, pages = db
    switched("change_to_filed")
    owed = _open(path, append)
    handover_settle.stage(path, owed)
    four_hours = datetime.now(timezone.utc) + timedelta(hours=4)
    assert handover.sweep(path, append, now=four_hours) == []
    assert _row(path, owed)["taker"] == handover.TAKER_WORKSPACE
    past = datetime.now(timezone.utc) + handover.STAGED_DEADLINE + timedelta(minutes=1)
    assert handover.sweep(path, append, now=past) == [owed]


def test_a_row_closed_or_back_with_smd_is_never_staged(db, switched) -> None:
    path, append, _ = db
    switched("change_to_filed")
    owed = _open(path, append)
    assert handover.end_could_not(path, append, owed, "outside_the_file") is True
    with pytest.raises(handover_return.Refused) as refused:
        handover_settle.stage(path, owed)
    assert refused.value.code == "not_the_workspaces" and _row(path, owed)["staged_at"] == ""


def test_the_stage_verb_is_root_only_and_the_open_read_carries_it(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"change_to_filed"}))
    broker = _broker(tmp_path, FakeMailbox())
    owed = _open(str(broker.audit_db_path), lambda r: "row")
    got = broker.handle({"action": "handed_stage", "owed_id": owed}, peer_pid=1, peer_uid=0)
    assert got["ok"] is True and got["staged"] is True
    with pytest.raises(PermissionError):
        broker.handle({"action": "handed_stage", "owed_id": owed}, peer_pid=42, peer_uid=1000)
    (row,) = [r for r in smd_owed.open_items(str(broker.audit_db_path))["owed"] if r["id"] == owed]
    assert row["staged_at"] == got["staged_at"]
