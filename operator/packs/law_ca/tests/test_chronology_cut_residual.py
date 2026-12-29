"""Ported with the cut (``chronology/cut``) from the old route's runners/tasks/tests/test_visit_residual_pages.py.

Residual pages that belong to a visit (``sessions``, ``carry``), at $0.

Three classes of page cut into no visit, measured on a firm's records:

1. a page carrying several therapy sessions (a cumulative note reprints
   earlier ones) is cut by line at its session headings, each range keyed to
   its own date; a "Next session" line opens nothing;
2. an undated continuation page within CARRY pages after a kept page joins
   that page's visit, never across a document start or a billing page, never
   a page printing another day's service heading;
3. a residual page that copies a kept page is set aside with it as its cover.

Every file, name and date here is invented.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology.cut import carry as CA, cut as CUT, labels as L, sections as SE, sessions as SN
from packs.law_ca.tests.cut_support import Reader, cut, doc

FAC = "DESERT BLOOM PHYSICAL THERAPY"


class Rows(Reader):
    """A reader answering from {page: row}; unlisted pages are not labelled."""

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        super().__init__(None)
        self.rows = rows

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return {pg.number: {"page": pg.number, **self.rows[pg.number]} for pg in batch if pg.number in self.rows}


def svc(*printed: str) -> list[dict[str, str]]:
    return [{"d": p, "r": "service"} for p in printed]


def lines_by_date(c: CUT.Cut) -> dict[str, list[str]]:
    return {v.date: [t for s in v.prints.kept for _, _, t in s.lines] for v in c.visits.values()}


def holds(c: CUT.Cut) -> None:
    assert CUT.partition_problems(c) == [] and CUT.date_problems(c) == []


# ---------------------------------------------------------------------------
# 1. A page carrying several sessions
# ---------------------------------------------------------------------------

CUMULATIVE = (f"{FAC}\nCumulative treatment record\nTherapy session 07/01/2024\nCervical traction 10 minutes.\n"
              "Pain 6/10 before, 4/10 after.\nTherapy session 07/08/2024\nManual therapy to the neck.\n"
              "Pain 4/10 before, 3/10 after.")  # fmt: skip


def test_a_page_of_two_sessions_is_cut_by_line_at_its_session_headings():
    rows = {1: {"facility": FAC, "dates": svc("07/01/2024", "07/08/2024")}}
    c = cut({"pt.pdf": doc(CUMULATIVE)}, labels=Rows(rows))
    got = lines_by_date(c)
    assert sorted(got) == ["2024-07-01", "2024-07-08"]
    assert (
        "Cervical traction 10 minutes." in got["2024-07-01"] and "Manual therapy to the neck." not in got["2024-07-01"]
    )
    assert got["2024-07-08"][0] == "Therapy session 07/08/2024" and "Pain 4/10 before, 3/10 after." in got["2024-07-08"]
    assert {s.pages for v in c.visits.values() for s in v.prints.kept} == {(1,)}, "each cited to the same page"
    assert c.residual == []
    holds(c)


def test_numbered_session_headings_also_cut_the_page():
    page = (f"{FAC}\nSession 4 - 07/01/2024\nGait training, 20 minutes.\n"
            "Session 5 - 07/08/2024\nStair training, 15 minutes.")  # fmt: skip
    rows = {1: {"facility": FAC, "dates": svc("07/01/2024", "07/08/2024")}}
    got = lines_by_date(cut({"pt.pdf": doc(page)}, labels=Rows(rows)))
    assert "Gait training, 20 minutes." in got["2024-07-01"] and "Stair training, 15 minutes." in got["2024-07-08"]


def test_lines_above_the_first_session_heading_continue_the_running_section():
    first = f"{FAC}\nDate of service: 06/24/2024\nInitial evaluation, neck pain after a collision."
    second = "Home exercise program reviewed.\n" + CUMULATIVE.split("\n", 2)[2]
    rows = {2: {"facility": FAC, "dates": svc("07/01/2024", "07/08/2024")}}
    got = lines_by_date(cut({"pt.pdf": doc(first, second)}, labels=Rows(rows)))
    assert "Home exercise program reviewed." in got["2024-06-24"]
    assert sorted(got) == ["2024-06-24", "2024-07-01", "2024-07-08"]


def test_every_session_heading_code_accepts_cuts_the_page_though_the_reader_listed_two():
    page = (f"{FAC}\nTherapy session 07/01/2024\nCervical traction 10 minutes.\n"
            "Therapy session 07/08/2024\nManual therapy to the neck.\n"
            "Therapy session 07/15/2024\nScapular strengthening, discharged to home program.")  # fmt: skip
    rows = {1: {"facility": FAC, "dates": svc("07/01/2024", "07/08/2024")}}
    c = cut({"pt.pdf": doc(page)}, labels=Rows(rows))
    got = lines_by_date(c)
    assert sorted(got) == ["2024-07-01", "2024-07-08", "2024-07-15"]
    assert got["2024-07-08"][-1] == "Manual therapy to the neck.", "the third session no longer rides with the second"
    assert "Scapular strengthening, discharged to home program." in got["2024-07-15"]
    holds(c)


def test_a_possessive_encounter_heading_with_text_after_its_colon_is_a_heading():
    first = "Patient's therapy encounter 03/20/2024: tolerated cervical traction, pain 5/10 after."
    page = f"{FAC}\n{first}\nHome program reviewed.\nPatient's therapy encounter 03/27/2024: pain 3/10 after."
    assert SN.heading_date(first) == "2024-03-20" and len(first) <= 100
    rows = {1: {"facility": FAC, "dates": svc("03/20/2024")}}
    got = lines_by_date(cut({"pt.pdf": doc(page)}, labels=Rows(rows)))
    assert sorted(got) == ["2024-03-20", "2024-03-27"] and "Home program reviewed." in got["2024-03-20"]


def test_one_session_heading_and_a_date_in_a_sentence_never_cut_the_page():
    page = (f"{FAC}\nTherapy session 07/01/2024\nCervical traction 10 minutes.\n"
            "Patient reports a flare-up on 06/28/2024 after lifting groceries.")  # fmt: skip
    rows = {1: {"facility": FAC, "dates": svc("07/01/2024", "06/28/2024")}}
    lab = L.page_label(rows[1], page, None)
    assert lab.sessions == ("2024-07-01",) and lab.date is None
    c = cut({"pt.pdf": doc(page)}, labels=Rows(rows))
    assert c.visits == {} and c.residual == [("pt.pdf", 1)]


def test_a_next_session_line_opens_nothing():
    page = f"{FAC}\nTherapy session 07/01/2024\nCervical traction 10 minutes.\nNext session 07/15/2024"
    rows = {1: {"facility": FAC, "dates": svc("07/01/2024", "07/15/2024")}}
    lab = L.page_label(rows[1], page, None)
    assert lab.dates == ("2024-07-01",), "code refuses the next visit's date"
    assert SN.cuts(page.split("\n"), ("2024-07-01", "2024-07-15")) is None, "one session heading: no cut"
    assert sorted(lines_by_date(cut({"pt.pdf": doc(page)}, labels=Rows(rows)))) == ["2024-07-01"]
    for line in ("Next session 07/15/2024", "Last visit 06/24/2024", "Electronically signed 07/01/2024",
                 "Patient tolerated session 07/01/2024 well."):  # fmt: skip
        assert SN.heading_date(line) is None, line
    assert SN.heading_date("Physical therapy treatment 3 of 12 - 07/08/2024") == "2024-07-08"


# ---------------------------------------------------------------------------
# 2. An undated continuation of a kept page
# ---------------------------------------------------------------------------

NOTE = f"{FAC}\nDate of service: 05/02/2026\nNeck pain after a collision; range of motion limited."
MIXED = "Medication list reviewed 04/01/2026 and 05/01/2026.\nNo changes made."
MORE = "Plan: cervical stabilization exercises, heat at home.\nPatient agrees with the plan."
LATER = f"{FAC}\nDate of service: 05/09/2026\nNeck pain improving."
REFUSED = {"facility": FAC, "dates": svc("04/01/2026", "05/01/2026")}


def test_an_undated_page_after_a_refused_page_joins_the_visit_of_the_kept_page_before_it():
    rows = {2: REFUSED, 3: {"facility": FAC, "dates": []}}
    c = cut({"pt.pdf": doc(NOTE, MIXED, MORE, LATER)}, labels=Rows(rows))
    assert "Patient agrees with the plan." in lines_by_date(c)["2026-05-02"]
    assert c.residual == [("pt.pdf", 2)], "the page of two dates stays residual"
    holds(c)


def test_a_document_start_or_another_days_session_heading_keeps_the_page_residual():
    start = {2: REFUSED, 3: {"facility": FAC, "dates": [], "starts": True}}
    assert ("pt.pdf", 3) in cut({"pt.pdf": doc(NOTE, MIXED, MORE, LATER)}, labels=Rows(start)).residual
    other = "Therapy session 05/05/2026\nPlan: cervical stabilization exercises."
    rows = {2: REFUSED, 3: {"facility": FAC, "dates": []}}
    assert ("pt.pdf", 3) in cut({"pt.pdf": doc(NOTE, MIXED, other, LATER)}, labels=Rows(rows)).residual


def test_never_across_a_billing_page_nor_more_than_three_pages_on():
    kept = SE.Section(
        1, {"id": "pt.pdf", "name": "pt.pdf"}, "2026-05-02", "own", FAC, [(1, 0, "Date of service: 05/02/2026")]
    )
    for whole, page in (({2: "billing"}, 3), ({}, 5)):
        held = {page: [(page, 9, MORE)]}
        CA.continuations([kept], held, whole, set(), {})
        assert page in held, (whole, page)
    held = {4: [(4, 9, MORE)]}
    CA.continuations([kept], held, {2: "nonrecord"}, set(), {})
    assert held == {}, "three pages on, across a non-record page, it joins"


# ---------------------------------------------------------------------------
# 3. A residual copy of a kept page
# ---------------------------------------------------------------------------

BODY = ("Chief complaint: neck pain after a rear-end collision.\nExam: tenderness over the right trapezius, "
        "range of motion limited in rotation.\nHistory: restrained driver, no loss of consciousness, "
        "no prior neck injury.\nImaging: cervical spine radiographs show no fracture or malalignment.\n"
        "Plan: physical therapy twice weekly, ibuprofen as needed.")  # fmt: skip


def test_a_residual_page_that_copies_a_kept_page_is_set_aside_with_its_cover():
    kept = f"{FAC}\nDate of service: 05/02/2026\n{BODY}"
    refax = f"RECORDS COPY\n{BODY}"
    c = cut({"a.pdf": doc(kept), "b.pdf": doc(refax)})
    (v,) = c.visits.values()
    assert [(a.section.file_id, a.cover.file_id) for a in v.prints.set_aside] == [("b.pdf", "a.pdf")]
    assert c.residual == []
    holds(c)


def test_a_copy_that_adds_a_line_keeps_that_line_and_a_page_under_the_share_stays_residual():
    kept = f"{FAC}\nDate of service: 05/02/2026\n{BODY}"
    added = f"{BODY}\nAddendum: patient called, pain improved with ice."
    c = cut({"a.pdf": doc(kept), "b.pdf": doc(added)})
    (v,) = c.visits.values()
    text = [t for s in v.prints.kept for _, _, t in s.lines] + [
        t for a in v.prints.addenda for _, _, t in a.section.lines
    ]
    assert "Addendum: patient called, pain improved with ice." in text and c.residual == []
    assert [(a.section.file_id, a.cover.file_id) for a in v.prints.set_aside] == [("b.pdf", "a.pdf")]
    assert [ad.section.file_id for ad in v.prints.addenda] == ["b.pdf"], "the added line is kept, cited to the copy"
    holds(c)
    other = "Chief complaint: low back pain lifting boxes at work.\nPlan: rest, return in two weeks, ice."
    assert cut({"a.pdf": doc(kept), "b.pdf": doc(other)}).residual == [("b.pdf", 1)]
