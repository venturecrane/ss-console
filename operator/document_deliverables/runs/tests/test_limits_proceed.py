"""A store under the seat's ``limits.mode: proceed`` (Captain, 2026-12-08: "we are lifting all of the limits
for now. track them so we can price/charge for them"): the task's cap and the month's allowance refuse no
reservation, and a run given no ceiling is still given one cap's worth past the cap. The same plans without
it stop at the limit, as before. The task's spend stays on its rows, where the seat reads what it passed.
The harness is the batches one (three paid runs of 250 micros each)."""

from __future__ import annotations

from pathlib import Path

from document_deliverables.runs.core import spend, store
from document_deliverables.runs.tests.test_work_batches import _kind, _run


def test_past_the_tasks_cap_the_task_stops_without_the_setting(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, cap=500, attempts=1)
    out = _run(tmp_path)
    assert out["state"] != "finished" and "cost_limit_reached" in out["events"], out


def test_past_the_tasks_cap_the_task_finishes_under_the_setting_and_its_spend_is_kept(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, cap=500, attempts=1)
    out = _run(tmp_path, {"proceed": True})
    assert out["state"] == "finished" and out["spent"] == 750, out


def test_past_the_months_allowance_the_task_stops_without_the_setting(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, attempts=1)
    out = _run(tmp_path, {"allowance": 600})
    assert out["state"] != "finished" and "cost_limit_reached" in out["events"], out


def test_past_the_months_allowance_the_task_finishes_under_the_setting(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, attempts=1)
    out = _run(tmp_path, {"allowance": 600, "proceed": True})
    assert out["state"] == "finished" and out["spent"] == 750, out


def test_a_store_made_before_the_setting_binds(tmp_path: Path) -> None:
    st = store.Store(tmp_path / "state.db")
    try:
        assert spend.proceeds(st.conn) is False
        spend.set_proceed(st, True)
        assert spend.proceeds(st.conn) is True
        spend.set_proceed(st, False)
        assert spend.proceeds(st.conn) is False
    finally:
        st.conn.close()
