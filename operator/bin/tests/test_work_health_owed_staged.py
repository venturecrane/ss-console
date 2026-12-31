"""A hand-over row the firm's workspace STAGED for SMD's check (bin/lib/work_health_owed.py ``_staged_line``).
ONE RULE: listed while the row is open and the workspace's, a MISS past an hour, and gone however it ends.
Every value is invented."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bin.lib import work_health as wh
from bin.lib import work_health_owed as owed_wh

UTC = timezone.utc
NOW = datetime(2031, 3, 4, 18, 0, tzinfo=UTC)
CFG = wh.load_config()
SEAT = "pilot-example"
OWED = "01JOWEDSTAGEDAAAAAAAAAAAAA"


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _row(*, staged: datetime | None, taker: str = "workspace") -> dict:
    return {
        "id": OWED,
        "created_at": _stamp(NOW - timedelta(hours=2)),
        "kind": "workspace_task_stopped",
        "request_ref": "<CAstaged@mail.firm.example>",
        "detail": "invented",
        "taker": taker,
        "reason": "task_stopped",
        "deadline_at": _stamp(NOW + timedelta(hours=70)),
        "claimed_at": _stamp(NOW - timedelta(hours=2)),
        "staged_at": _stamp(staged) if staged else "",
    }


def _items(*rows: dict, closed=None) -> list[wh.Item]:
    return owed_wh.smd_owed_items(SEAT, [], CFG, NOW, closed, {"owed": list(rows), "owed_tasks": []})


def test_a_staged_row_inside_the_hour_waits_on_the_check_and_is_no_miss() -> None:
    (it,) = _items(_row(staged=NOW - timedelta(minutes=20)))
    assert it.kind == owed_wh.KIND and "staged for SMD's check" in it.what
    assert f"~/workrunner/{OWED}/staged/staged.json" in it.todo
    assert f"hand_finish save {OWED}." in it.todo  # a save cut short leaves none


def test_a_staged_row_past_the_hour_is_a_miss() -> None:
    """FALSIFIER: read as any row with the workspace, it says "nothing to do" until the seat's deadline."""
    (it,) = _items(_row(staged=NOW - timedelta(minutes=90)))
    assert it.kind == owed_wh.KIND_STAGED and it.what.startswith("MISS:") and "90 minutes ago" in it.what
    assert it.key.endswith(f"owed:{OWED}:staged")


def test_the_line_clears_on_every_ending_by_the_one_rule() -> None:
    """Delivered or closed on the seat: the open read no longer returns it. Ended back to SMD (the check
    failed, or hand_closed --end-row): no longer the workspace's. Closed in work-health-closed.yaml: gone."""
    assert _items() == []
    (back,) = _items(_row(staged=NOW - timedelta(minutes=90), taker="smd"))
    assert back.kind == owed_wh.KIND and "could not finish it; ours again" in back.what
    assert _items(_row(staged=NOW - timedelta(minutes=90)), closed={(SEAT, OWED)}) == []
