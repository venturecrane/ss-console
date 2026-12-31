"""The hourly checks and the miss collector read a Record entry the same under its older name and today's."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from bin.lib import (
    work_kinds,
    miss_derive,
    miss_signature,
    work_health,
    work_health_proof,
    work_health_runs,
    work_health_sources,
)

T0 = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
TASK = "01KTJ0BX0000000000000000AA"
HAPPENED = ("SUBMITTED", "LANE_HELD", "RUNNING", "PROGRESS", "HELD", "RESUME_REQUESTED", "RUNNING", "DELIVERED")


def _rows(prefix: str, now: bool, happened: tuple[str, ...] = HAPPENED) -> list[dict]:
    out = []
    for n, what in enumerate(happened):
        old, new = work_kinds.both_actions(f"{prefix}_JOB_{what}")
        reason = {"LANE_HELD": "lane_unproven: some-key", "HELD": "audit: a check"}.get(what)
        md = {"task_id": TASK, "matter_number": "1", **({"reason": reason} if reason else {})}
        out.append(
            {
                "id": str(n),
                "ts": (T0 + timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "action_type": new if now else old,
                "metadata": json.dumps(md),
            }
        )
    return out


def _read(rows: list[dict]) -> dict:
    ledger = work_health_proof._proof_ledger(rows)
    return {
        "jobs": work_health.tasks_from_rows(rows),
        "runs": work_health_runs.runs_from_rows(rows),
        "ended": (ledger.ended, ledger.ended_bad),
        "answered": work_health_sources.answered_after(rows, T0),
        "misses": miss_derive.Deriver(miss_signature.load()).feed(rows).misses(),
    }


@pytest.mark.parametrize("prefix", sorted(work_health.WORK_KIND_PREFIXES))
def test_a_task_reads_the_same_under_either_name_and_split_across_both(prefix):
    old, new = _rows(prefix, now=False), _rows(prefix, now=True)
    want = _read(old)
    assert want["jobs"] and want["ended"][0] and want["answered"] and want["misses"]
    assert _read(new) == want
    for cut in range(1, len(old)):  # the seat changed names while the task was open
        assert _read(old[:cut] + new[cut:]) == want


@pytest.mark.parametrize("name", ["REPLY_SENT", "JOB_DELIVERED", "RECORDS_JOB_DELIVERED", "DELIVERY_PROVEN", "", None])
def test_an_entry_about_no_watched_task_is_none(name):
    assert work_health.task_entry({"action_type": name}) is None
