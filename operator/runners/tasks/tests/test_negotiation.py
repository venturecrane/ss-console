"""The negotiation watch: which documents it reads, the row and note an event makes, and the emails it composes.
Every name, number and date is invented."""

from __future__ import annotations

import re

import pytest

from tasks.negotiation import notice as N, rows as R
from tasks.negotiation.select import select

DOC = {"name": "Offer letter 10-07.pdf", "ext": ".pdf"}


def _offer(**over):
    return {"kind": "offer", "by": "Example Mutual Insurance Company", "amount": 15000, "date": "2026-10-07"} | over


# ---- selection ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name,ext,want",
    [
        ("Offer letter 10-07", ".pdf", True),
        ("RE: settlement demand", ".msg", True),
        ("CCP 998 to defendant", ".docx", True),
        ("Policy Limits Tender", ".pdf", True),
        ("Case evaluation", ".eml", True),
        ("Counteroffer", ".doc", True),
        ("Medical bills", ".pdf", False),
        ("Offer photo", ".jpg", False),
        ("Scan_0042", ".pdf", False),
    ],
)
def test_select_reads_offer_named_documents_in_a_readable_format(name, ext, want):
    assert select({"id": "f", "name": name, "ext": ext}) is want


def test_select_never_reads_a_deleted_file():
    assert select({"id": "f", "name": "Offer", "ext": ".pdf", "deleted": True}) is False


# ---- the firm's-data dry run, 2026-10-10: each defect it found -----------------------------------
@pytest.mark.parametrize(
    "name,want",
    [
        ("Hospital Encounters 1.25.24+3.7.24", False),
        ("FW: 3d Counter Demand to Offer", True),
        ("Counteroffer from carrier", True),
        ("CCP 998 to defendant", True),
        ("Claim 1998123 records", False),
    ],
)
def test_the_selector_reads_counter_and_998_only_as_words(name, want):
    assert select({"id": "f", "name": name, "ext": ".pdf"}) is want


# ---- the notice --------------------------------------------------------------------------
def test_the_notice_names_matter_party_amount_date_and_the_entry():
    rec = {"event": _offer(), "status": "written", "row": 2}
    text = N.compose({"number": "915260", "title": "Doe v. Example"}, DOC, rec)
    assert text.splitlines() == [
        'New offer on matter 915260, "Doe v. Example".',
        'Example Mutual offer of $15,000 dated 10/7/26, per "Offer letter 10-07.pdf" letter.',
        "Entered in Negotiation Details, row 3.",
    ]
    assert "—" not in text


_CAPS = re.compile(r"\b[A-Z]{4,}\b")
_QUOTED = re.compile(r'"[^"\n]{1,200}"')


def _unquoted_capitals(text: str) -> list[str]:
    spans = [(m.start(), m.end()) for m in _QUOTED.finditer(text)]
    return [m.group(0) for m in _CAPS.finditer(text) if not any(a <= m.start() < b for a, b in spans)]


def test_capitals_in_the_firms_record_names_ride_inside_double_quotes():
    doc = {**DOC, "name": "SETTLEMENT OFFER LETTER 10-07.pdf"}
    rec = {"event": _offer(), "status": "written", "row": 0}
    text = N.compose({"number": "964966", "title": "JONES, MARIA v. ACME TRUCKING"}, doc, rec)
    assert _unquoted_capitals(text) == [], text
    unread = N.compose({"number": "964966", "title": "JONES v. ACME"}, doc, {**rec, "unread": True})
    assert _unquoted_capitals(unread) == [], unread


def test_a_double_quote_in_a_record_name_cannot_end_the_quoting_early():
    doc = {**DOC, "name": 'OFFER "FINAL" LETTER.pdf'}
    rec = {"event": _offer(), "status": "written", "row": 0}
    text = N.compose({"number": "964966", "title": 'SMITH "JUNIOR" v. ACME'}, doc, rec)
    assert _unquoted_capitals(text) == [], text


def test_a_pipe_in_a_record_name_never_reaches_the_alert():
    """Two pipes on a line read as a table row to the outgoing-email check
    (overlay _PIPE_ROW), which held the alert."""
    doc = {**DOC, "name": "Offer | Example Mutual | 10-07.pdf"}
    rec = {"event": {**_offer(), "by": "Example | Mutual"}, "status": "written", "row": 0}
    text = N.compose({"number": "984185", "title": "Doe | Roe | MVA"}, doc, rec)
    assert "|" not in text, text


def test_a_not_entered_notice_asks_for_the_letter_to_be_checked():
    rec = {"event": _offer(), "status": "not_entered", "reason": "the tab's ten rows are full"}
    text = N.compose({"number": "915260", "title": ""}, DOC, rec)
    assert text.endswith("Not entered in Negotiation Details, please check the letter: the tab's ten rows are full.")


def test_the_email_does_not_repeat_the_matter_number():
    rec = {"event": _offer(), "status": "written", "row": 1}
    text = N.compose({"number": "919546", "title": "919546 - Doe, Dana - Motor Vehicle Accident"}, DOC, rec)
    assert text.splitlines()[0] == 'New offer on matter 919546, "Doe, Dana - Motor Vehicle Accident".'
    assert "accepted" not in text


@pytest.mark.parametrize(
    ("args", "note"),
    [
        (("theirs", "offer", "Example Mutual", 1500000, False, {"demand_amount": "50000", "demand_date": "2026-09-01"}),
         "Example Mutual offer; answers our 9/1/26 figure of $50,000; from 'Offer letter 10-07.pdf' letter"),
        (("theirs", "", "", 1500000, False, None), "Other side figure, per 'Offer letter 10-07.pdf' letter"),
        (("ours", "demand", "Example Mutual", None, True, None),
         "Our demand to Example Mutual for the policy limits, no figure stated, per 'Offer letter 10-07.pdf' letter"),
    ],
)  # fmt: skip
def test_the_rows_note_says_who_what_and_which_figure_it_answers(args, note):
    assert R.note(*args, DOC, False) == note
    assert R.note(*args, DOC, True) == f"Joint, all plaintiffs. {note}"


def test_a_tab_the_firm_filled_itself_is_never_the_operators():
    assert R.operator_kept({"rows": [], "details": None})
    assert R.operator_kept({"rows": [{"row": 0}], "details": "Entered 10/1/26 from the offer letters."})
    assert not R.operator_kept({"rows": [{"row": 0}], "details": "Kept by staff."})


def test_a_notice_names_a_file_and_a_matter_as_the_firm_wrote_them() -> None:
    """The dash of a file name is the file's: a comma in its place names a file the firm does not have."""
    matter = {"number": "2026-PI-104", "title": "2026-PI-104 – Roe — UIM"}
    said = N.compose(matter, {"name": "Offer — X 3–4.pdf"}, {"unread": True, "status": "written", "row": 0})
    assert "Offer — X 3–4.pdf" in said and "Roe — UIM" in said and "– Roe" not in said
