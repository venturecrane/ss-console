"""When a delivered run's proof block pages SMD (``offer_check.proof``)."""

from __future__ import annotations

from collections import Counter

import pytest

from jobs.negotiation import offer_check


@pytest.mark.parametrize(("events", "alerts"), [(0, []), (1, ["review_held"]), (7, ["review_held"])])
def test_a_run_that_left_real_events_off_the_tab_pages_smd_once_for_the_run(events: int, alerts: list[str]) -> None:
    got = offer_check.proof(Counter(events_for_smd=events, rows_written=1), {})
    assert list(got["alerts"]) == alerts
