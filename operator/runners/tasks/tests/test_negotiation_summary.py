"""The summary at the top of a Negotiation Details tab stays true after a row
is written: only a summary the Operator wrote is rewritten, from the tab as it
now stands; a firm-written one is never touched. Every name, number and date
is invented.

The defect this defends (2026-10-10, the first live run): a carrier's tender
went in beneath a summary that went on saying "our demand ... has no response
in the file"."""

from __future__ import annotations

import pytest

from tasks.negotiation import rows as R, summary as S

HEAD = "Entered 10/9/26 from the offer letters and emails saved in this file."
OURS = f"{HEAD} Latest: our $1,000,000 demand of 7/28/26 has no response in the file."
DEMAND = {"row": 0, "demand_amount": "1000000", "demand_date": "2026-07-28", "note": "Our 998 offer, per 'x' letter"}
TENDER = {
    "row": 1,
    "offer_amount": "820000",
    "offer_date": "2026-09-23",
    "note": "Example Mutual, via counsel Pat Doe policy-limits tender; answers our 998 offer of 7/28/26; from 'y' email",
}
SAID = "Example Mutual, via counsel Pat Doe policy-limits tender of $820,000"


# ---- the pure rule ---------------------------------------------------------------------------
def test_a_newer_offer_replaces_no_response():
    assert S.refreshed(OURS, [DEMAND, TENDER]) == f"{HEAD} Latest: {SAID} (9/23/26)."


def test_a_newer_figure_of_ours_is_named_as_unanswered():
    counter = {"row": 2, "demand_amount": "840000", "demand_date": "2026-10-02"}
    assert S.latest([DEMAND, TENDER, counter]) == (
        f"Latest: {SAID} (9/23/26); our $840,000 figure of 10/2/26 has no response in the file."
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
    assert S.refreshed(f"{HEAD} Latest: {SAID} (9/23/26).", [DEMAND, TENDER]) is None


@pytest.mark.parametrize("cents", [1_500_000, None])
@pytest.mark.parametrize("joint", [True, False])
@pytest.mark.parametrize("answers", [DEMAND, None])
@pytest.mark.parametrize(
    ("side", "kind"), [*(("ours", k) for k in (*R.OURS, "")), *(("theirs", k) for k in (*R.THEIRS, ""))]
)
def test_the_label_the_writer_opens_a_note_with_is_what_the_latest_line_names(side, kind, answers, joint, cents):
    """Every note the writer can write, read back by the place it fills."""
    doc = {"name": "Offer; from 'A', per 'B' letter", "ext": ".pdf"}
    note = R.note(side, kind, "Sample Mutual", cents, cents is None, answers if side == "theirs" else None, doc, joint)
    row = {"row": 0, **R.figures(side, cents, "2026-10-05"), "note": note}
    label, line = R.label_of(row, side), S.latest([row])
    assert "Sample Mutual" in label and note.removeprefix(R.JOINT).startswith(label) and "figure stated" not in label
    assert R.label_of(row, "theirs" if side == "ours" else "ours") == ""  # never the other side's figure
    want = label if side == "theirs" else f"our{label[3:]}"
    said = f"{want} of $15,000 (10/5/26)" if cents else f"{want} (amount not stated) (10/5/26)"
    if side == "ours":
        said = f"{want}{' of $15,000' if cents else ''} (10/5/26){'' if cents else ' (amount not stated)'}"
        said += " has no response in the file"
    assert line == f"Latest: {said}."


@pytest.mark.parametrize(
    "note",
    [None, "", "Sample Mutual offer", "Spoke to adjuster, offer coming", "Sample Mutual offer; answers our dem...",
     "Adjuster called, per 'Notes' letter", "Sample Mutual offer, per 'x' letter, see file"],
)  # fmt: skip
def test_a_row_the_firm_wrote_is_said_by_its_amount_and_date_alone(note):
    row = {"row": 0, "offer_amount": "15000", "offer_date": "2026-10-05", "note": note}
    assert S.latest([row]) == "Latest: offer of $15,000 (10/5/26)."
