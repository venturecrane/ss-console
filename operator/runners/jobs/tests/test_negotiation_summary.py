"""The summary at the top of a Negotiation Details tab stays true after a row
is written: only a summary the Operator wrote is rewritten, from the tab as it
now stands; a firm-written one is never touched. Every name, number and date
is invented.

The defect this defends (2026-10-10, the first live run): a carrier's tender
went in beneath a summary that went on saying "our demand ... has no response
in the file"."""

from __future__ import annotations

import pytest

from jobs.negotiation import summary as S

HEAD = "Entered 10/9/26 from the offer letters and emails saved in this file."
OURS = f"{HEAD} Latest: our $1,000,000 demand of 7/28/26 has no response in the file."
DEMAND = {"row": 0, "demand_amount": "1000000", "demand_date": "2026-07-28", "note": "Our 998 offer, per 'x' letter"}
TENDER = {
    "row": 1,
    "offer_amount": "956000",
    "offer_date": "2026-09-23",
    "note": "Example Mutual, via counsel Pat Doe policy-limits tender; answers our 998 offer of 7/28/26; from 'y' email",
}


# ---- the pure rule ---------------------------------------------------------------------------
def test_a_newer_offer_replaces_no_response():
    assert S.refreshed(OURS, [DEMAND, TENDER]) == f"{HEAD} Latest: offer of $956,000 (9/23/26)."


def test_a_newer_figure_of_ours_is_named_as_unanswered():
    counter = {"row": 2, "demand_amount": "975000", "demand_date": "2026-10-02"}
    assert S.latest([DEMAND, TENDER, counter]) == (
        "Latest: offer of $956,000 (9/23/26); our $975,000 figure of 10/2/26 has no response in the file."
    )
    answer = {"row": 3, "offer_date": "2026-10-09"}
    assert S.latest([DEMAND, TENDER, counter, answer]) == "Latest: offer (amount not stated) (10/9/26)."


@pytest.mark.parametrize(
    "firm", ["Attorney: carrier at limits, client deciding.", "Entered by staff; see file.", "", None]
)
def test_a_summary_without_the_operator_marker_is_never_rewritten(firm):
    """FALSIFIER: drop the marker match and the firm's own summary is replaced."""
    assert S.refreshed(firm, [DEMAND, TENDER]) is None


def test_a_summary_already_current_is_left_alone():
    assert S.refreshed(f"{HEAD} Latest: offer of $956,000 (9/23/26).", [DEMAND, TENDER]) is None
