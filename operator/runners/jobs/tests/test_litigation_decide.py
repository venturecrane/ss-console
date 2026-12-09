"""Every date the firm reads is admitted by code (jobs/litigation/decide.py), from what two reads name.

Each row is one rule. Every name, file and date is made up. A row says which rule it holds; turning that
rule off turns the row red (the falsifier in its docstring).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from jobs.litigation import decide as d
from jobs.litigation import vocab

TODAY = dt.date(2026, 12, 9)
PAGES: dict[str, dict[int, str | None]] = {
    "complaint": {
        1: "SUMMONS AND COMPLAINT. Complaint filed 03/04/2026 by Example Law Group. Case No. 26CV0001.",
        2: "PROOF OF SERVICE OF SUMMONS. Sample Trucking LLC was personally served on 04/10/2026 at 2:15 p.m.",
    },
    "conformed": {1: "CONFORMED COPY. Complaint filed March 4, 2026, Superior Court of Example County."},
    "notice": {
        1: "NOTICE OF TRIAL. Jury trial is set for February 1, 2027 in Department 12. "
        "Mandatory settlement conference set for January 15, 2027 at 9:00 a.m.",
        2: "MINUTE ORDER. The hearing on the motion to compel set for 01/05/2027 is vacated. "
        "A case management conference was held on 06/02/2026.",
    },
    "scan": {1: None},
    "future": {1: "Notice of default entered 01/20/2027, Example Court."},
}
INVENTORY = {fid: f"sha-{fid}" for fid in PAGES}

COMPLAINT_Q = "Complaint filed 03/04/2026"
SERVED_Q = "was personally served on 04/10/2026"
TRIAL_Q = "Jury trial is set for February 1, 2027"
MSC_Q = "settlement conference set for January 15, 2027"
VACATED_Q = "set for 01/05/2027 is vacated"


def n(what: str, date: str | None, file: str | None = "complaint", page: int | None = 1, quote: str = COMPLAINT_Q,
      **kw: Any) -> d.Naming:  # fmt: skip
    return d.Naming(what=what, date=date, file_id=file, page=page, quote=quote, **kw)


COMPLAINT = n("complaint_filed", "2026-03-04")
SERVED = n("served", "2026-04-10", page=2, quote=SERVED_Q, party="Sample Trucking LLC")
TRIAL = n("trial", "2027-02-01", file="notice", quote=TRIAL_Q)
MSC = n("msc", "2027-01-15", file="notice", quote=MSC_Q)
HEARING = n("hearing", "2027-01-05", file="notice", page=2, quote=VACATED_Q, state=d.VACATED)


def matter(*reads: list[d.Naming], full: bool = True, **kw: Any) -> d.Matter:
    handed = kw.pop("handed", [list(INVENTORY.values())] * len(reads))
    return d.Matter(reads=reads, pages=PAGES, inventory=kw.pop("inventory", INVENTORY), handed=handed, full=full,
                    today=TODAY, **kw)  # fmt: skip


def cell(m: d.Matter, key: str = "complaint_filed") -> d.Cell:
    return d.decide(m)[key]


# -- agreement ----------------------------------------------------------------------------------------------


def test_two_reads_agreeing_and_passing_the_page_check_admit_the_date() -> None:
    c = cell(matter([COMPLAINT], [COMPLAINT]))
    assert (c.outcome, c.date, c.file_id, c.page, c.scan) == (d.ADMITTED, "2026-03-04", "complaint", 1, False)
    assert d.printed(c) == "2026-03-04"


def test_one_read_alone_never_prints_a_date() -> None:
    """VOTES: with one vote enough, a date one read names alone prints."""
    c = cell(matter([COMPLAINT], []))
    assert (c.outcome, c.why) == (d.UNCLEAR, d.DISAGREED) and d.printed(c) == d.PRINTED_UNCLEAR


def test_the_same_event_and_date_in_two_different_files_is_agreement() -> None:
    """A vote is the value, never the file: keyed by file too, the two reads would not agree."""
    other = n("complaint_filed", "2026-03-04", file="conformed", quote="Complaint filed March 4, 2026")
    assert cell(matter([COMPLAINT], [other])).outcome == d.ADMITTED


def test_two_dates_one_each_is_unclear_and_never_the_last_value() -> None:
    """Named by either, not admitted: Unclear, and the last list's value is not carried over it."""
    wrong = n("complaint_filed", "2026-03-05", quote="Complaint filed 03/04/2026")
    prior = {"complaint_filed": {"date": "2026-03-04", "file_id": "complaint"}}
    c = cell(matter([COMPLAINT], [wrong], prior=prior))
    assert (c.outcome, c.date) == (d.UNCLEAR, None)


def test_a_third_read_settles_two_against_one() -> None:
    """The value two of three passing reads name prints over the passing one the third names: with any other
    value named making the cell Unclear, it would not."""
    other = n("complaint_filed", "2026-03-04", file="conformed", quote="Complaint filed March 4, 2026")
    held = n("complaint_filed", "2026-06-02", file="notice", page=2, quote="was held on 06/02/2026")
    assert d.check(held, PAGES, TODAY) == d.BY_TEXT
    c = cell(matter([COMPLAINT], [held], [other]))
    assert (c.outcome, c.date) == (d.ADMITTED, "2026-03-04")


def test_a_tie_between_two_values_is_unclear() -> None:
    """With as many passing votes for another value, nothing prints, however many reads there were."""
    other = n("complaint_filed", "2026-06-02", file="notice", page=2, quote="was held on 06/02/2026")
    c = cell(matter([COMPLAINT], [COMPLAINT], [other], [other]))
    assert c.outcome == d.UNCLEAR


def test_one_read_naming_a_value_twice_is_one_vote() -> None:
    """With the per-read dedupe off, one read naming the complaint twice admits it alone."""
    again = n("complaint_filed", "2026-03-04", file="conformed", quote="Complaint filed March 4, 2026")
    assert cell(matter([COMPLAINT, again], [])).outcome == d.UNCLEAR


def test_a_reads_passing_naming_counts_when_its_first_naming_of_the_value_failed() -> None:
    """A read's vote is its first PASSING naming of a value: with only its first naming kept, it is lost."""
    bad = n("complaint_filed", "2026-03-04", quote="Complaint filed on some day")
    assert cell(matter([bad, COMPLAINT], [bad, COMPLAINT])).outcome == d.ADMITTED


def test_a_defendant_is_one_party_however_the_reads_spell_it() -> None:
    """Cells are keyed by identity.party_key: by the raw name, the two reads would name two parties."""
    spelled = n("served", "2026-04-10", page=2, quote=SERVED_Q, party="Defendant Sample Trucking, L.L.C.")
    cells = d.decide(matter([SERVED], [spelled]))
    assert cells["defendants[sampletrucking].served"].outcome == d.ADMITTED


def test_a_discovery_set_is_one_set_however_the_reads_word_it() -> None:
    page = {"disc": {1: "Plaintiff served Form Interrogatories, Set One on 05/01/2026 on Sample Trucking LLC."}}
    q = "Form Interrogatories, Set One on 05/01/2026"
    a = n("discovery_propounded", "2026-05-01", file="disc", quote=q, set_name="Form Interrogatories, Set One",
          party="Sample Trucking LLC")  # fmt: skip
    b = n("discovery_propounded", "2026-05-01", file="disc", quote=q,
          set_name="Form Interrogatories - General, Set 1", party="Sample Trucking LLC")  # fmt: skip
    m = d.Matter(reads=[[a], [b]], pages=page, inventory={"disc": "x"}, handed=[["x"], ["x"]], full=True, today=TODAY)
    assert d.decide(m)["discovery_propounded[form_interrogatories#1|sampletrucking].date"].outcome == d.ADMITTED
    # The responses to a set served on the client are that set's own cell, beside its date.
    answered = n(
        "responses_served", "2026-05-31", set_name="Form Interrogatories, Set One", party="Sample Trucking LLC"
    )
    assert d.slot(answered) == "discovery_served_on_client[form_interrogatories#1|sampletrucking].responses"


# -- the page check -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("planted", "code"),
    [
        # A quote that is on the matter, but on another page than the one cited.
        (n("complaint_filed", "2026-03-04", page=2, quote=COMPLAINT_Q), d.QUOTE_NOT_ON_PAGE),
        # A date the cited page does not carry, with words that are on it.
        (n("complaint_filed", "2026-03-05", quote="SUMMONS AND COMPLAINT. Complaint filed"), d.DATE_NOT_ON_PAGE),
        # Words too short to prove anything.
        (n("complaint_filed", "2026-03-04", quote="filed"), d.QUOTE_SHORT),
        # A file not on the matter, a page the file does not have, no citation at all.
        (n("complaint_filed", "2026-03-04", file="elsewhere"), d.NOT_ON_MATTER),
        (n("complaint_filed", "2026-03-04", page=9), d.NO_PAGE),
        (n("complaint_filed", "2026-03-04", page=None), d.NO_CITATION),
        (n("complaint_filed", None), d.NO_CITATION),
    ],
)
def test_planted_dates_and_off_page_quotes_are_refused_even_when_both_reads_agree(planted: d.Naming, code: str) -> None:
    """Each rule of ``check``: with it off, two reads planting the same wrong citation admit it."""
    assert d.check(planted, PAGES, TODAY) == code
    assert cell(matter([planted], [planted])).outcome == d.UNCLEAR


def test_a_date_other_than_a_court_date_after_today_is_refused() -> None:
    """FUTURE: a default entered next month is a read's error, whatever the page says."""
    later = n("default_entered", "2027-01-20", file="future", quote="default entered 01/20/2027", party="Sample Co")
    assert d.check(later, PAGES, TODAY) == d.FUTURE
    assert d.check(TRIAL, PAGES, TODAY) == d.BY_TEXT  # a court date ahead is what the list is for


def test_a_quote_matches_across_line_breaks_and_curly_quotes() -> None:
    page = {"f": {1: f"The {chr(0x201C)}Complaint{chr(0x201D)} was\nfiled  03/04/2026."}}
    named = n("complaint_filed", "2026-03-04", file="f", quote='The "Complaint" was filed 03/04/2026')
    assert d.check(named, page, TODAY) == d.BY_TEXT


# -- a page with no text layer --------------------------------------------------------------------------------


def test_a_date_read_from_a_scan_is_admitted_on_agreement_and_marked_in_the_cell() -> None:
    """BY_SCAN: with a scan refused, it is Unclear; with the mark off, the cell does not say so."""
    scan = n("complaint_filed", "2026-03-04", file="scan", quote="")
    c = cell(matter([scan], [scan]))
    assert (c.outcome, c.scan) == (d.ADMITTED, True)
    assert d.printed(c) == f"2026-03-04 {d.SCAN_MARK}"


def test_two_text_votes_need_no_scan_mark_though_a_third_read_cited_a_scan() -> None:
    """The mark says the date rests on a scan: it does not when two reads' pages carry it."""
    scan = n("complaint_filed", "2026-03-04", file="scan", quote="")
    assert cell(matter([COMPLAINT], [COMPLAINT], [scan])).scan is False
    assert cell(matter([COMPLAINT], [scan])).scan is True


# -- absence ------------------------------------------------------------------------------------------------


def test_a_full_read_named_by_neither_with_every_file_handed_is_not_in_file() -> None:
    c = cell(matter([], []))
    assert (c.outcome, d.printed(c)) == (d.NOT_IN_FILE, d.PRINTED_NOT_IN_FILE)


def test_absence_without_the_every_file_proof_is_unclear() -> None:
    """UNPROVEN: a full read not handed one file of the matter cannot say the file holds no date."""
    short = [v for k, v in INVENTORY.items() if k != "notice"]
    c = cell(matter([], [], handed=[list(INVENTORY.values()), short]))
    assert (c.outcome, c.why) == (d.UNCLEAR, d.UNPROVEN)
    assert not d.every_file(INVENTORY, [short]) and not d.every_file(INVENTORY, [])


def test_an_update_read_needs_no_every_file_proof_and_carries_the_last_value() -> None:
    """An update reads only new and changed files: its absence is the last list's value, carried."""
    prior = {"complaint_filed": {"date": "2026-03-04", "file_id": "complaint", "page": 1}}
    c = cell(matter([], [], full=False, handed=[[], []], prior=prior))
    assert (c.outcome, c.date, c.page) == (d.CARRIED, "2026-03-04", 1)


@pytest.mark.parametrize(
    ("prior", "moved"),
    [
        ({"date": "2026-03-04", "file_id": "gone"}, ()),  # its file is no longer on the matter
        ({"date": "2026-03-04", "file_id": "complaint"}, ("complaint",)),  # its file changed since
        ({"date": "2027-03-04", "file_id": "complaint"}, ()),  # a date after today
        ({"date": "03/04/2026", "file_id": "complaint"}, ()),  # not a date
    ],
)
def test_the_last_value_is_carried_only_while_it_still_qualifies(prior: dict[str, Any], moved: tuple[str]) -> None:
    c = cell(matter([], [], prior={"complaint_filed": prior}, moved=moved))
    assert c.outcome == d.NOT_IN_FILE


def test_a_past_court_date_is_never_carried() -> None:
    prior = {d.NEXT_COURT: {"date": "2026-11-01", "file_id": "notice", "what": "hearing"}}
    assert cell(matter([], [], prior=prior), d.NEXT_COURT).outcome == d.NOT_IN_FILE
    ahead = {d.NEXT_COURT: {"date": "2027-03-01", "file_id": "notice", "what": "trial"}}
    c = cell(matter([], [], prior=ahead), d.NEXT_COURT)
    assert (c.outcome, c.date, c.what) == (d.CARRIED, "2027-03-01", "trial")


def test_every_event_of_a_named_defendant_has_a_cell() -> None:
    cells = d.decide(matter([SERVED], [SERVED]))
    assert {f"defendants[sampletrucking].{e}" for e in vocab.DEFENDANT_EVENTS} <= set(cells)
    assert cells["defendants[sampletrucking].answered"].outcome == d.NOT_IN_FILE


# -- the next court date --------------------------------------------------------------------------------------


def test_the_next_court_date_is_the_earliest_admitted_set_event_ahead() -> None:
    c = cell(matter([TRIAL, MSC, HEARING], [MSC, TRIAL, HEARING]), d.NEXT_COURT)
    assert (c.outcome, c.date, c.what) == (d.ADMITTED, "2027-01-15", "msc")


def test_a_vacated_hearing_is_not_the_next_court_date() -> None:
    """Admitted as vacated by both reads, the earlier hearing is passed over for the settlement conference."""
    c = cell(matter([HEARING, MSC], [HEARING, MSC]), d.NEXT_COURT)
    assert c.date == "2027-01-15"


def test_a_hearing_one_read_calls_set_and_the_other_vacated_makes_the_next_court_date_unclear() -> None:
    """An unresolved event some read names as set, earlier than the admitted one, may be the next date."""
    still = n("hearing", "2027-01-05", file="notice", page=2, quote=VACATED_Q, state=d.SET)
    c = cell(matter([still, MSC], [HEARING, MSC]), d.NEXT_COURT)
    assert (c.outcome, c.why) == (d.UNCLEAR, d.DISAGREED)


def test_an_unresolved_event_after_the_admitted_one_cannot_change_it() -> None:
    later = n("hearing", "2027-03-01", file="notice", quote="motion set for 03/01/2027")
    c = cell(matter([MSC, later], [MSC]), d.NEXT_COURT)
    assert (c.outcome, c.date) == (d.ADMITTED, "2027-01-15")


def test_an_undated_court_event_named_as_set_makes_the_next_court_date_unclear() -> None:
    undated = n("trial", None, file="notice", quote=TRIAL_Q)
    assert cell(matter([MSC, undated], [MSC]), d.NEXT_COURT).outcome == d.UNCLEAR


def test_a_court_event_already_held_is_not_the_next_court_date() -> None:
    held = n("cmc", "2026-06-02", file="notice", page=2, quote="was held on 06/02/2026")
    assert cell(matter([held], [held]), d.NEXT_COURT).outcome == d.NOT_IN_FILE


def test_the_last_next_court_date_is_not_carried_past_reads_that_named_it() -> None:
    """Named by one read only: Unclear. Admitted as vacated: not carried, so "Not in file"."""
    prior = {d.NEXT_COURT: {"date": "2027-01-05", "file_id": "notice", "what": "hearing"}}
    assert cell(matter([HEARING], [], prior=prior), d.NEXT_COURT).outcome == d.UNCLEAR
    assert cell(matter([HEARING], [HEARING], prior=prior), d.NEXT_COURT).outcome == d.NOT_IN_FILE


# -- a defendant's status, parity, a case not read again ------------------------------------------------------


def test_a_defendant_with_an_unclear_event_prints_unclear() -> None:
    other = n("served", "2026-04-11", page=2, quote=SERVED_Q, party="Sample Trucking LLC")
    shown = d.defendants(d.decide(matter([SERVED], [other])), TODAY, {"sampletrucking": "Sample Trucking LLC"})
    assert [(x["name"], x["status"], x["rule"]) for x in shown] == [
        ("Sample Trucking LLC", vocab.D_UNCLEAR, "checked_unclear")
    ]
    agreed = d.defendants(d.decide(matter([SERVED], [SERVED])), TODAY)
    assert [x["status"] for x in agreed] == [vocab.SERVED_NO_ANSWER]


def test_two_reads_disagreeing_is_explained_for_parity() -> None:
    """An Unclear the reads' disagreement made is explained; an unproven absence is not."""
    disagreed = cell(matter([COMPLAINT], []))
    unproven = cell(matter([], [], handed=[[], []]))
    assert (
        d.explained(disagreed) and not d.explained(unproven) and not d.explained(cell(matter([COMPLAINT], [COMPLAINT])))
    )


def test_a_case_not_read_again_prints_its_last_good_read_unchanged() -> None:
    """Its cells as they were, a court date now past included (never worked out again against today)."""
    prior = {
        d.NEXT_COURT: {"date": "2026-11-01", "file_id": "notice", "what": "hearing"},
        "complaint_filed": {"date": "2026-03-04", "file_id": "complaint", "scan": True},
    }
    cells = d.not_reread(prior, "2026-11-20")
    assert {k: (c.outcome, c.date) for k, c in cells.items()} == {
        d.NEXT_COURT: (d.NOT_REREAD, "2026-11-01"), "complaint_filed": (d.NOT_REREAD, "2026-03-04")}  # fmt: skip
    assert d.printed(cells["complaint_filed"]) == f"2026-03-04 {d.SCAN_MARK}"
    assert d.stale_line("2026-11-20") == "as of 2026-11-20"


def test_a_case_never_read_prints_not_read() -> None:
    assert d.not_reread(None, None) == {} and d.stale_line(None) == d.PRINTED_NOT_READ


# -- what a read hands code ----------------------------------------------------------------------------------


def test_a_reads_raw_event_is_taken_as_named_and_malformed_parts_kept_as_none() -> None:
    raw = [
        {"what": "served", "date": "2026-02-30", "file_id": "complaint", "page": "2", "quote": 7, "party": "X"},
        {"what": "lunch", "date": "2026-03-04"},
        {"what": "trial", "date": "2027-02-01", "file_id": "notice", "page": 1, "quote": TRIAL_Q, "state": "moved"},
    ]
    got = d.namings_from(raw)
    assert [(x.what, x.date, x.page, x.quote, x.state) for x in got] == [
        ("served", None, None, "", d.SET), ("trial", "2027-02-01", 1, TRIAL_Q, "")]  # fmt: skip
    # A court event with no state the list knows is named, and never a vote.
    assert cell(matter([got[1]], [got[1]]), d.NEXT_COURT).outcome == d.UNCLEAR
