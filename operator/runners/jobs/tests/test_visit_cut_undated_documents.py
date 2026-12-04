"""A visit holds only its own day's pages (plan chron-visit-first, "Sections code cannot date").

Causes found on the sample's oversized visits (whitfield, chen, ramirez):

1. A document that prints no date of its own (patient education, a health
   summary or results print-out "as of" a later day, a disclosure log) rode
   into the dated note above it by contiguity, so one visit carried hundreds
   of pages from other days. A page whose title names another document, with
   no dated heading, now starts a section no date keys: its page label, then
   a residual window. In a file whose every keyed page keys to one visit, an
   undated page after its first keyed page (an after-visit leaflet, a log)
   joins that visit (``sections._one_visit``); one printing another date
   ("as of" a later day) never does, nor does any page of a file whose keyed
   pages span two visits.
2. That break must not fire on the same note's own pages: a "(CONTINUED)" page,
   a page headed by one of the note's parts ("ASSESSMENT AND PLAN"), or a page
   whose top line is the facility's own letterhead.

Every file and name here is invented.
"""

from __future__ import annotations

import pytest

from jobs.medchron.visits import cut as CUT

FAC = "MESA VERDE MEDICAL CENTER"
ADDR = "100 Example Road, Mesa, AZ 85201   Tel (480) 555-0100"
NOTE = "Patient seen for left wrist pain after a fall, splint applied, ice and elevation advised."
EDU = "Keep the splint dry. Call your doctor if your fingers turn pale or numb."


def page(title: str, body: str) -> str:
    return f"{FAC}\n{ADDR}\n{title}\n{body}"


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def visit_pages(c: CUT.Cut) -> dict[str, list[int]]:
    return {v.date: sorted(p for s in v.prints.kept for p in s.pages) for v in c.visits.values()}


ED_FILE = (
    page("ED PROVIDER NOTE", f"Date of service: 01/14/2026\n{NOTE}"),
    page("NURSING NOTES", f"Date: 01/14/2026\nPatient resting, pain four of ten.\n{NOTE}"),
    page("PATIENT EDUCATION", f"Wrist Fracture and Splint Care\n{EDU}"),
    page("PATIENT EDUCATION", f"Wrist Fracture and Splint Care\n{EDU}"),
    page(
        "HEALTH SUMMARY",
        "Health summary as of 02/19/2026. Printed for release of information.\nProblem list: none.",
    ),
)


def test_an_undated_document_after_a_dated_note_does_not_join_its_visit_in_a_file_of_two_visits():
    later = page("ORTHOPEDIC FOLLOW-UP", f"Date of service: 01/20/2026\n{NOTE}")
    c = CUT.cut({"ed.pdf": doc(*ED_FILE, later)})
    assert visit_pages(c) == {"2026-01-14": [1, 2], "2026-01-20": [6]}
    (fc,) = c.files
    assert [u.pages for u in fc.undated] == [(3,), (5,)]
    assert all(fc.residual_pages[p] == "undated" for p in (3, 5))
    assert [(ra.section.pages, ra.cover_page) for ra in fc.aside] == [((4,), 3)], "the leaflet's reprint is set aside"


def test_a_file_that_is_one_visit_takes_its_undated_leaflet_but_never_a_page_printing_another_date():
    c = CUT.cut({"ed.pdf": doc(*ED_FILE)})
    (v,) = c.visits.values()
    assert v.date == "2026-01-14"
    assert sorted({p for s in v.members for p in s.pages}) == [1, 2, 3, 4], "the leaflet (and its reprint) join"
    (fc,) = c.files
    assert fc.residual_pages == {5: "undated"}, "as of 02/19/2026: another day"


def test_a_label_date_keeps_one_undated_document_in_its_visit_and_a_one_visit_file_takes_its_log():
    from jobs.medchron.visits import labels as L

    text = doc(
        page("OFFICE VISIT", f"Date of service: 11/10/2025\n{NOTE}"),
        page("REFERRAL", "Referral date 11/10/2025\nReferred to spine surgery for evaluation."),
        page("DISCLOSURE LOG", "Release of information log\nRecords sent to counsel."),
    )

    class Reader(L.Labeller):
        def answers(self, f, batch):
            rows = {2: {"dates": [{"d": "11/10/2025", "r": "service"}], "starts": True},
                    3: {"dates": [], "starts": True}}  # fmt: skip
            return {pg.number: {"page": pg.number, **rows[pg.number]} for pg in batch if pg.number in rows}

    c = CUT.cut({"pc.pdf": text}, labels=Reader())
    assert visit_pages(c) == {"2025-11-10": [1, 2, 3]}
    assert c.files[0].residual_pages == {}


def test_the_same_notes_continued_part_and_letterhead_pages_stay_in_its_visit():
    text = doc(
        page("OPERATIVE REPORT", f"Date of surgery: 01/21/2026\n{NOTE}"),
        page("OPERATIVE REPORT (CONTINUED)", f"FINDINGS AND TECHNIQUE\n{NOTE}"),
        page("ASSESSMENT AND PLAN", "Follow the splint care sheet and keep the arm elevated."),
        f"{FAC}\n{ADDR}\nWound clean and dry at the end of the case, sterile dressing applied.",
    )
    c = CUT.cut({"or.pdf": text})
    assert visit_pages(c) == {"2026-01-21": [1, 2, 3, 4]}
    assert c.files[0].undated == []


def test_a_date_printed_inside_a_note_never_lets_that_dates_own_note_join_it():
    """The v065 merge: a study date the 03/04 note quotes low on its page (a prior
    MRI) was counted among the note's dates, so the 07/08 note's own dated heading
    on the next page read as a repeat header and the two dates rode as one visit."""
    body = "\n".join(f"Line {k} of the history, stable, no new complaints." for k in range(10))
    text = doc(
        page("PROGRESS NOTE", f"Date of service: 03/04/2025\n{NOTE}\n{body}\nStudy date: 07/08/2025\nMRI reviewed."),
        page("PROGRESS NOTE", "Date of service: 07/08/2025\nFollow-up visit, wrist healed, full range of motion."),
    )
    c = CUT.cut({"pn.pdf": text})
    assert visit_pages(c) == {"2025-03-04": [1], "2025-07-08": [2]}


def test_the_cut_refuses_a_visit_holding_a_section_of_another_date():
    c = CUT.cut({"a.pdf": doc(page("PROGRESS NOTE", f"Date of service: 03/04/2025\n{NOTE}"))})
    assert CUT.date_problems(c) == []
    (v,) = c.visits.values()
    v.prints.kept[0].heads.add("2025-07-08")
    assert CUT.date_problems(c) == ["v001 2025-03-04 holds f001s001 (a.pdf p.1) headed 2025-07-08"]
    with pytest.raises(CUT.PartitionError, match="headed 2025-07-08"):
        CUT.check(c)
