"""When a delivered run's proof block pages SMD (``offer_check.proof``)."""

from __future__ import annotations

from collections import Counter

import pytest

from tasks.negotiation import offer_check


@pytest.mark.parametrize(("events", "alerts"), [(0, []), (1, ["review_held"]), (7, ["review_held"])])
def test_a_run_that_left_real_events_off_the_tab_pages_smd_once_for_the_run(events: int, alerts: list[str]) -> None:
    got = offer_check.proof(Counter(events_for_smd=events, rows_written=1))
    assert list(got["alerts"]) == alerts


@pytest.mark.parametrize(
    ("events", "papers", "said"),
    [
        (2, 0, "2 events left off; matter 1001"),
        (1, 1, "0 events left off; matter 1001; 1 paper could not be read in full"),
        (5, 3, "2 events left off; matter 1001; 3 papers could not be read in full"),
    ],
)
def test_papers_that_could_not_be_read_are_counted_apart_from_events(events: int, papers: int, said: str) -> None:
    got = offer_check.proof(Counter(events_for_smd=events, papers_for_smd=papers), {"1001": events})
    assert got["alert_details"] == {"review_held": said}
