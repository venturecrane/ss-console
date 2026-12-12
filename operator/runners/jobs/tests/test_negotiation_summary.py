"""The summary at the top of a Negotiation Details tab stays true after a run
writes a row: only a summary the Operator wrote is rewritten, from the tab as it
now stands; a firm-written one is never touched; a summary that does not read
back is reported in the firm's notice. Every name, number and date is invented.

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
def test_a_newer_offer_replaces_no_response_with_who_and_when():
    assert S.refreshed(OURS, [DEMAND, TENDER]) == f"{HEAD} Latest: Example Mutual $956,000 (9/23/26)."


def test_an_offer_the_document_showed_accepted_says_so():
    new = S.refreshed(OURS, [DEMAND, TENDER], {1: "2026-09-23"})
    assert new == f"{HEAD} Latest: Example Mutual $956,000 (9/23/26), accepted 9/23/26."


def test_a_newer_counter_of_ours_is_named_as_unanswered():
    rows = [
        {
            "row": 0,
            "offer_amount": "25000",
            "offer_date": "2026-09-03",
            "note": "Our counter; Acme / Beta offer, per 'z'",
        },
        {"row": 1, "demand_amount": "500000", "demand_date": "2026-10-02", "note": "Our counter, per 'w' email"},
    ]
    assert S.latest(rows) == (
        "Latest: Acme / Beta $25,000 (9/3/26); our $500,000 counter of 10/2/26 has no response in the file."
    )


def test_a_carriers_answer_to_that_counter_is_the_latest():
    rows = [
        {"row": 0, "demand_amount": "500000", "demand_date": "2026-10-02", "note": "Our counter, per 'w' email"},
        {
            "row": 1,
            "offer_amount": "28000",
            "offer_date": "2026-10-09",
            "note": "Acme / Beta offer; answers our counter",
        },
    ]
    assert S.latest(rows) == "Latest: Acme / Beta $28,000 (10/9/26)."


@pytest.mark.parametrize(
    "firm",
    ["Attorney: carrier at limits, client deciding.", "Entered by staff; see file.", "", None],
)
def test_a_summary_without_the_operator_marker_is_never_rewritten(firm):
    """FALSIFIER: drop the marker match and the firm's own summary is replaced."""
    assert S.refreshed(firm, [DEMAND, TENDER]) is None


def test_a_summary_already_current_is_left_alone():
    current = f"{HEAD} Latest: Example Mutual $956,000 (9/23/26)."
    assert S.refreshed(current, [DEMAND, TENDER]) is None


@pytest.mark.parametrize(
    "note,want",
    [
        ("Acme / Beta offer; answers our counter of 10/2/26; from 'a' letter", "Acme / Beta"),
        ("Our demand (amount not stated in the file); Acme / Beta offer, per 'b' email", "Acme / Beta"),
        ("Joint, all plaintiffs. Gamma counter-offer, per 'c' letter", "Gamma"),
        ("Delta offer (amount to be checked against the letter), per 'd' letter", "Delta"),
        ("Our counter, per 'e' email; no response in the file", ""),
        ("", ""),
    ],
)
def test_who_comes_from_the_rows_own_note_or_not_at_all(note, want):
    assert S.who_of(note) == want


def test_an_offer_whose_maker_the_note_does_not_name_is_given_no_name():
    row = {"row": 0, "offer_amount": "9000", "offer_date": "2026-10-01", "note": "Settlement figure, per 'f'"}
    assert S.latest([row]) == "Latest: $9,000 (10/1/26)."
