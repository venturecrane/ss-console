"""The page check's view of a visit, built from the cut's visit (``pagecheck.pages``), at $0.

What it proves: a visit's pages hold only the lines its spans cover, keyed by exhibit number (a file with
none keeps its name); every page a citation may name is allowed; the ceiling counts its read pages and its
kept prints' kinds; a page no visit holds that prints the visit's date counts as its own; and a check on
the built view finds a number the pages do not print. Every name and value here is invented.
"""

from __future__ import annotations

from packs.law_ca.chronology.cut.api import Part, Records, Span, Visit
from packs.law_ca.chronology.pagecheck import check as PC, entry as PE
from packs.law_ca.chronology.pagecheck.pages import visit_pages

ED1 = "Northgate Emergency\nDate of service 03/04/2025\nNeck pain. BP 132/84.\nNEXT VISIT 03/09/2025\nOther."
TEXT = {
    ("ed.pdf", 1): ED1,
    ("ed.pdf", 2): "Exam: paraspinal tenderness.\nCervical strain.",
    ("rx.pdf", 4): "Prescription refill 03/04/2025: cyclobenzaprine 10 mg.",
    ("ed-copy.pdf", 1): "Northgate Emergency\nDate of service 03/04/2025\nNeck pain. BP 132/84.",
}
SPANS = (Span("ed.pdf", 1, 0, 3), Span("ed.pdf", 2, 0, 2))
VISIT = Visit("v001", "2025-03-04", "Northgate Emergency", "northgate", SPANS,
              set_aside=(Span("ed-copy.pdf", 1, 0, 3),),
              kept=(Part("ed.pdf", (1, 2), "own", "", SPANS),))  # fmt: skip
RECORDS = Records([VISIT], {("rx.pdf", 4): "undated"}, {("rx.pdf", 4): TEXT[("rx.pdf", 4)]})


def test_a_visits_pages_hold_only_its_own_lines_keyed_by_exhibit() -> None:
    v = visit_pages(VISIT, TEXT, {"ed.pdf": 3}, RECORDS)
    assert v.pages == {(3, 1): "Northgate Emergency\nDate of service 03/04/2025\nNeck pain. BP 132/84.\n",
                       (3, 2): "Exam: paraspinal tenderness.\nCervical strain.\n"}  # fmt: skip
    assert v.names == {(3, 1): "ed.pdf", (3, 2): "ed.pdf"}
    assert v.also == {(3, 1), (3, 2), ("ed-copy.pdf", 1)}, "a file with no exhibit number keeps its name"
    assert v.words == 500 and (v.vid, v.date, v.facility) == ("v001", "2025-03-04", "Northgate Emergency")
    assert v.near == {("rx.pdf", 4): TEXT[("rx.pdf", 4)]}, "a page no visit holds that prints the date"


def test_the_ceiling_follows_the_kept_prints_kinds() -> None:
    session = Visit("v002", "2025-03-09", "", "", SPANS, kept=(Part("ed.pdf", (1, 2), "session", "", SPANS),))
    assert visit_pages(session, TEXT, {}, None, {"visit_words_floor": 0}).words == 120
    assert (
        visit_pages(session, TEXT, {}, None, {"visit_words_floor": 0, "visit_words_cap": {"session": 100}}).words == 100
    )


def test_the_check_reads_the_built_view() -> None:
    v = visit_pages(VISIT, TEXT, {"ed.pdf": 3}, RECORDS)
    head = "03/04/2025\nNorthgate Emergency | Emergency"
    good = PE.Entry([head, "Neck pain; BP 132/84. Cervical strain. (Exhibit 3 - p. 1-2)"], "m")
    bad = PE.Entry([head, "Neck pain; BP 140/90. (Exhibit 3 - p. 1)"], "m")
    assert PC.check(good, v, {"ed.pdf": 3}).problems == []
    assert {p["kind"] for p in PC.check(bad, v, {"ed.pdf": 3}).problems} == {"number"}
    cites_rx = PE.Entry([head, "Cyclobenzaprine 10 mg. (FILE: rx.pdf, p. 4)"], "m")
    assert PC.check(cites_rx, v, {"ed.pdf": 3}).problems == [], "a near page printing the date is the visit's own"
