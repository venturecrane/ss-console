"""The firm's own page rules for exhibits (``response_scope.exhibits.pages``).

A records vendor's paper (its order sheet, its word-index pages) carries the
vendor's own wording, which the repo does not carry: the firm file names it.
Every string here is an invented stand-in for a vendor's wording.

Measured on the hand-corrected sets of six matters (2026-12-02), as counts:
the index sentence is on 93 pages, the hand left out 71 and kept 22; the
order-sheet labels are on 15 pages, the hand left out 13 and kept 2. The
pages kept are all in two documents of one matter, read as a slip of the
hand: the rules leave such pages out, and the replay key lists them as
exceptions (``test_drafting_exhibits_passline``). A garbled fax transmittal
carries no usable marker and stays kept and named for review.
"""

from __future__ import annotations

import pytest

import exhibits_build_kit as K
from drafting_testkit import firm_data
from tasks.drafting import exhibit_firm_pages as FP, exhibit_pages_rules as P, response_scope as rs

#: Invented: a vendor sentence that wraps over two lines and has no period.
SENTENCE = "Every term in these records is listed below with the page and line where it appears"
INDEX_PAGE = (
    "Every term in these records is listed below with\nthe page and line where it appears\nankle 4:12 9:3\nback 2:7"
)
#: Invented: an order sheet's fixed labels.
LABELS = ["Records Requested By:", "Deliver Copies To:"]
ORDER_PAGE = "RECORD COPY ORDER\nRecords Requested By: a law office\nDeliver Copies To: same\nOrder 22-1"
#: Invented: a continuation page of bare code lines.
CODE = r"[A-Z]\d{2}\.\d{1,2}[A-Z]?"
CODE_PAGE = "M54.5\nS13.4XXA\nM54.2\nS33.5\nnotes follow"

RULES = [
    {"class": "vendor_index", "lines": 3, "phrase": SENTENCE},
    {"class": "vendor_index", "lines": 1, "title_line": "TERM LOCATOR"},
    {"class": "cover", "lines": 20, "labels_all": LABELS},
    {"class": "vendor_index", "lines": 30, "line_pattern": CODE, "count": 3},
]


def _scope(pages):
    return {"exhibits": {**K.TABLE, "build": True, "pages": pages}}


def _firm(pages):
    return firm_data(response_scope=_scope(pages))


def test_the_rules_are_empty_by_default_and_an_empty_list_leaves_nothing_out():
    assert FP.rules(K.firm()) == () and FP.rules(_firm([])) == ()
    assert rs.validate(_scope([])) == [] and rs.validate(_scope(RULES)) == []
    assert P.kind_of(INDEX_PAGE, "") == "record" and P.kind_of(ORDER_PAGE, "") == "record"


@pytest.mark.parametrize(
    "rule",
    [
        {"class": "vendor_index", "lines": 3},  # no shape
        {"class": "vendor_index", "lines": 3, "phrase": "x", "title_line": "y"},  # two shapes
        {"class": "duplicate", "lines": 3, "phrase": "x"},  # not a page class
        {"class": "record", "lines": 3, "phrase": "x"},  # keeping is the default, not a rule
        {"class": "cover", "lines": 0, "phrase": "x"},
        {"class": "cover", "lines": True, "phrase": "x"},
        {"class": "cover", "lines": 3, "phrase": "  "},
        {"class": "cover", "lines": 3, "labels_all": []},
        {"class": "cover", "lines": 3, "labels_all": "Requested By:"},
        {"class": "cover", "lines": 3, "line_pattern": "(", "count": 1},
        {"class": "cover", "lines": 3, "line_pattern": CODE, "count": 4},  # more lines than it reads
        {"class": "cover", "lines": 3, "line_pattern": CODE},  # no count
        {"class": "cover", "lines": 3, "phrase": "x", "count": 1},  # count only with a pattern
        {"class": "cover", "lines": 3, "phrase": "x", "why": "a note"},  # a key it does not know
        "a sentence",
    ],
)
def test_a_rule_outside_the_closed_shape_is_refused_before_any_task_runs(rule):
    assert rs.validate(_scope([rule])), rule
    assert FP.rules(_firm([rule])) == ()


def test_the_list_itself_is_closed():
    assert rs.validate(_scope({"class": "cover"})) and rs.validate(_scope([RULES[0]] * (FP.MAX_RULES + 1)))


def test_a_phrase_matches_across_the_line_it_wraps_on_and_only_within_its_lines():
    rules = FP.rules(_firm(RULES[:1]))
    assert P.kind_of(INDEX_PAGE, "", rules) == "vendor_index"
    assert (
        P.kind_of(INDEX_PAGE.replace("listed below with\nthe", "listed  below with\n   the"), "", rules)
        == "vendor_index"
    )
    assert P.kind_of("A heading\nanother\nthird\n" + INDEX_PAGE, "", rules) == "record"  # past line 3
    assert P.kind_of(INDEX_PAGE.lower(), "", rules) == "record"  # the case is as written


def test_a_title_line_is_the_whole_line_at_its_place():
    rules = FP.rules(_firm(RULES[1:2]))
    assert P.kind_of("TERM LOCATOR\nankle 4:12", "", rules) == "vendor_index"
    assert P.kind_of("\n  TERM   LOCATOR \nankle 4:12", "", rules) == "vendor_index"
    assert P.kind_of("CLINIC NOTE\nTERM LOCATOR", "", rules) == "record"  # line 2
    assert P.kind_of("TERM LOCATOR FOR VISIT 3\nankle", "", rules) == "record"  # not the whole line


def test_labels_all_needs_every_label_within_its_lines():
    rules = FP.rules(_firm(RULES[2:3]))
    assert P.kind_of(ORDER_PAGE, "", rules) == "cover"
    assert P.kind_of(ORDER_PAGE.replace("Deliver Copies To:", "Deliver To:"), "", rules) == "record"
    far = "\n".join(["RECORD COPY ORDER", "Records Requested By: x", *["filler"] * 20, "Deliver Copies To: y"])
    assert P.kind_of(far, "", rules) == "record"


def test_a_line_pattern_needs_the_first_line_and_count_lines_to_match():
    rules = FP.rules(_firm(RULES[3:]))
    assert P.kind_of(CODE_PAGE, "", rules) == "vendor_index"
    assert P.kind_of("Assessment\n" + CODE_PAGE, "", rules) == "record"  # line 1 is not a code
    assert P.kind_of("M54.5\nS13.4XXA\nnotes follow", "", rules) == "record"  # two, not three
    assert P.kind_of("M54.5 low back pain\nS13.4XXA\nM54.2\nS33.5", "", rules) == "record"  # whole line only


def test_the_firms_rule_comes_before_the_codes_own_and_a_near_page_is_kept():
    rules = FP.rules(_firm(RULES))
    assert P.kind_of("FAX COVER SHEET\n" + SENTENCE, "", ()) == "cover"  # the code's own fax rule
    assert P.kind_of("FAX COVER SHEET\n" + SENTENCE, "", rules) == "vendor_index"  # the firm's, first
    assert P.kind_of("Records Requested By: the patient\nVisit summary", "", rules) == "record"


def test_a_vendor_page_named_by_the_firm_leaves_the_exhibit_and_without_the_rule_stays(tmp_path):
    """End to end through read_pages and decide: the same matter, with and
    without the firm's rules. FALSIFIER: without the firm rules the two
    vendor pages are kept."""
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [ORDER_PAGE, K.record(1), K.record(2), INDEX_PAGE, CODE_PAGE])]  # fmt: skip
    m = K.make(tmp_path / "with", files)
    rows = K.decided(m, _firm(RULES))
    assert [(r["page"], r["kind"], r["decision"]) for r in rows] == [
        (1, "cover", "leave_out"), (2, "record", "keep"), (3, "record", "keep"),
        (4, "vendor_index", "leave_out"), (5, "vendor_index", "leave_out"),
    ]  # fmt: skip
    m2 = K.make(tmp_path / "without", files)
    kept = [r["page"] for r in K.decided(m2, K.firm()) if r["decision"] in ("keep", "keep_named")]
    assert kept == [1, 2, 3, 4, 5]
