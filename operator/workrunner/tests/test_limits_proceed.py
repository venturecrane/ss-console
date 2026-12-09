"""A store under the seat's ``limits: proceed`` (Captain, 2026-12-08: "we are lifting all of the limits for
now. track them so we can price/charge for them"): the job's cap and the month's allowance refuse no
reservation, a run given no ceiling is still given one cap's worth past the cap, and what the job went past
is read off its rows (``spend.crossed``). The same plans without it stop at the limit, as before. The
harness is the batches one (three paid runs of 250 micros each)."""

from __future__ import annotations

from pathlib import Path

from workrunner.core import spend, store
from workrunner.tests.test_work_batches import _kind, _run


def test_past_the_jobs_cap_the_job_stops_without_the_setting(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, cap=500, attempts=1)
    out = _run(tmp_path)
    assert out["state"] != "finished" and "cost_limit_reached" in out["events"], out
    assert out["crossed"]["over_cap_micros"] == 0


def test_past_the_jobs_cap_the_job_finishes_under_the_setting_and_the_overage_is_read(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, cap=500, attempts=1)
    out = _run(tmp_path, {"proceed": True})
    assert out["state"] == "finished", out
    assert out["spent"] == 750 and out["crossed"] == {"over_cap_micros": 250, "over_month_micros": 0}


def test_past_the_months_allowance_the_job_stops_without_the_setting(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, attempts=1)
    out = _run(tmp_path, {"allowance": 600})
    assert out["state"] != "finished" and "cost_limit_reached" in out["events"], out


def test_past_the_months_allowance_the_job_finishes_under_the_setting_and_the_overage_is_read(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0, attempts=1)
    out = _run(tmp_path, {"allowance": 600, "proceed": True})
    assert out["state"] == "finished", out
    assert out["crossed"] == {"over_cap_micros": 0, "over_month_micros": 150}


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
