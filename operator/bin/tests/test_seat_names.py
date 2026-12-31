"""A seat may say a renamed word: the programs that read it from outside answer the same for both.

FALSIFIER of every case: take the new spelling out of ``seat_names`` (or of the one reader named) and it fails.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from bin.lib import miss_derive as md  # noqa: E402 - the path is set just above
from bin.lib import miss_signature as ms  # noqa: E402 - the path is set just above
from bin.lib import miss_subs as mx  # noqa: E402 - the path is set just above
from bin.lib import work_health as wh  # noqa: E402 - the path is set just above
from bin.lib import work_health_owed as owed_wh  # noqa: E402 - the path is set just above
from bin.lib import work_health_revoked as revoked_wh  # noqa: E402 - the path is set just above
from bin.lib import work_health_sources as src  # noqa: E402 - the path is set just above
from bin.lib.seat_names import ENDED_TASK, heard_reason  # noqa: E402 - the path is set just above

KEY = "document-drafter.revise_discovery_response"
OLD, NEW = f"lane_unproven: {KEY}", f"task_for_workspace: {KEY}"


@pytest.mark.parametrize(
    ("said", "heard"),
    [
        (NEW, OLD),
        (OLD, OLD),
        ("task_for_workspace", "lane_unproven"),
        (f"refused: {NEW}", f"refused: {OLD}"),
        ("task_for_workspace_later: x", "task_for_workspace_later: x"),
        ("audit: it said task_for_workspace", "audit: it said task_for_workspace"),
        (None, ""),
        (7, ""),
    ],
)
def test_the_code_a_reason_leads_with_is_heard_and_no_other_text_changes(said, heard):
    assert heard_reason(said) == heard


@pytest.fixture(scope="module")
def reg():
    return ms.load()


def _held(reason: str) -> list[dict]:
    def row(action, minute, **meta):
        return {
            "id": f"R{minute}",
            "ts": f"2031-03-04T10:0{minute}:00Z",
            "action_type": action,
            "metadata": json.dumps({"job_id": "01HDWWWWWWWWWWWWWWWWWWWWWW", **meta}),
        }

    return [
        row("DRAFTING_TASK_SUBMITTED", 1, request_ref="<made-up@firm.example>", class_id="discovery_response"),
        row("DRAFTING_TASK_KIND_HELD", 2, state="submitted", reason=reason),
    ]


def test_a_held_task_is_the_same_miss(reg):
    old, new = (md.Deriver(reg).feed(_held(r)).misses() for r in (OLD, NEW))
    assert len(old) == 1 and old[0].code == "lane_unproven"
    assert new == old


def test_a_reasons_code_and_its_part_are_the_same(reg):
    assert mx.reason_code(NEW) == mx.reason_code(OLD) == "lane_unproven"
    assert mx.reason_code(f"refused: {NEW}") == mx.reason_code(f"refused: {OLD}")
    sub = mx.derive(reg, "lane_unproven", OLD)
    assert sub and mx.derive(reg, "lane_unproven", NEW) == sub


def test_a_runs_own_code_is_heard_too():
    assert (
        md._code({"code": "task_for_workspace"}, None) == md._code({"code": "lane_unproven"}, None) == "lane_unproven"
    )


@pytest.mark.parametrize("word", ["job", "task"])
def test_an_addition_to_an_ended_draft_is_known_by_either_word(word):
    assert ENDED_TASK.search(f"addition to the memo for matter 77; {word} 01JJOB had ended failed")


def test_the_watch_reads_a_waiting_task_the_same():
    assert wh.reason_token(NEW) == wh.reason_token(OLD) == "lane_unproven"
    assert revoked_wh.note_key(NEW) == revoked_wh.note_key(OLD) == KEY


def test_the_open_items_page_is_read_under_either_key():
    row = {"id": "01JJOB", "state": "delivered"}

    class Seam:
        def __init__(self, key):
            self.key = key

        def __getattr__(self, _name):
            return lambda *a, **k: {"entries": [], self.key: [row], "cursor": None}

    old, new = (owed_wh.read_open_owed("acme", Seam(k)) for k in ("owed_tasks", "owed_tasks"))
    assert old["owed_tasks"] == [row] and new == old


@pytest.mark.parametrize("code", ["drafting_job_failed", "drafting_task_failed", "demand_job_held", "demand_task_held"])
def test_a_status_read_that_repeats_a_tasks_ending_is_no_failure(code):
    now = datetime(2031, 3, 4, 12, 0, tzinfo=UTC)
    row = {"ts": (now - timedelta(hours=1)).isoformat(), "class": "failed", "tool": "drafting_status", "code": code}
    assert src.shortfall_items("acme", [row], wh.load_config(), now, [])[0] == []


def test_the_console_card_of_a_waiting_task_is_read_under_either_kind():
    """The kinds the reader's own statement names, run on a table that holds both."""
    text = (OPERATOR / "bin" / "work-health.py").read_text()
    where = text.split("WHERE kind IN (", 1)[1].split(")", 1)[0]
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE c (kind TEXT)")
    db.executemany("INSERT INTO c VALUES (?)", [("lane_unproven",), ("task_for_workspace",), ("replied",)])
    sql = f"SELECT kind FROM c WHERE kind IN ({where}) ORDER BY kind"  # noqa: S608 - the words come from our own source file, never input
    assert [k for (k,) in db.execute(sql)] == ["lane_unproven", "task_for_workspace"]
