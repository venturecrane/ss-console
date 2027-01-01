"""The hourly triage's line for new emails no negotiation check has looked at (``bin/lib/work_health_proof.py``): its own
line, never mistaken for an offer left off a tab, and no client text in it. Every value here is invented."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from bin.lib import work_health as wh
from bin.lib import work_health_proof as proof

NOW = datetime(2026, 12, 31, 16, 30, tzinfo=timezone.utc)
CFG, SEAT, AT = wh.load_config(), "example-seat", NOW - timedelta(hours=2)
RAISED = "job: delivered, and its lane raised review_held: "
WAIT = "2 new emails on 1 matter left waiting 6 checks for a first look (waiting emails, not held offers)"
LEFT = "1 event left off; matter 1001"


def _rows(detail: str) -> list[dict]:
    md = {"task_id": "N1", "work_kind": "negotiation", "code": "review_held", "detail": RAISED + detail}
    ts = AT.isoformat().replace("+00:00", "Z")
    return [
        {"id": a, "ts": ts, "action_type": a, "skill_name": None, "metadata": json.dumps(md)}
        for a in ("DELIVERY_PROVEN", "DELIVERY_PROOF_FAILED")
    ]


@pytest.mark.parametrize(
    ("detail", "left", "waits"),
    [(WAIT, 0, 1), (f"{WAIT}; {LEFT}", 1, 1), (LEFT, 1, 0), (f"{LEFT}; 1 paper could not be read in full", 1, 0)],
)
def test_waiting_emails_and_held_offers_are_lines_of_their_own(detail: str, left: int, waits: int) -> None:
    """FALSIFIER: read the two as one, and a waiting email sends SMD to a tab, or hides the offer said after it."""
    items = proof.delivery_proof_items(SEAT, _rows(detail), CFG, NOW)
    offers = [i for i in items if "left off; matter 1001" in i.what]
    lines = [i for i in items if "waiting emails, not held offers" in i.what]
    assert (len(offers), len(lines), len(items)) == (left, waits, left + waits)
    for line in lines:
        assert line.what.startswith("2 new emails on 1 matter waited 6 negotiation checks") and "1001" not in line.what
    for line in offers:
        assert "waiting" not in line.what


def test_a_closed_or_old_one_is_not_listed() -> None:
    assert proof.delivery_proof_items(SEAT, _rows(WAIT), CFG, NOW, {(SEAT, "N1")}) == []
    assert proof.delivery_proof_items(SEAT, _rows(WAIT), CFG, NOW + timedelta(days=30)) == []
