"""Four faults a $0 walk of a held redo found in ``visit_check`` (2026-12-05). $0.

Ported from the old route's ``runners/tasks/tests/test_visit_check_walk3.py`` onto the pack's copy (``pagecheck``), bodies unchanged.

1. Two table cells printed with no space ("Oct 09, 2024Sep 05, 2024", "-3/107/10") read
   as one number, so a true value was "on no page".
2. A residual entry's shortened repair that strips a value its cited pages do not print was
   rejected: the re-check found the value on some other page and did not count it as flagged.
3. A residual entry's repair was shown only the pages it cites, so a true value could only be
   stripped, never re-cited to the page that prints it.
4. A visit's own pages left in the residual by the cut: its entry's true citations of them
   were flags, and the repair could only delete true sentences.

Every name and value here is invented.
"""

from __future__ import annotations

from packs.law_ca.tests.pagecheck_names import R, V, request_pages

A1, A2, A3 = ("a.pdf", 1), ("a.pdf", 2), ("a.pdf", 3)
ALIAS: dict = {}


def flags(entry: str, page: str) -> list[tuple[str, str]]:
    return [(p["kind"], p["item"]) for p in R.fabrication([f"{entry} (FILE: a.pdf, p. 1)"], {A1: page})]


# ---- 1. glued table cells ---------------------------------------------------------------
def test_two_dates_printed_with_no_space_are_two_dates() -> None:
    for page in ("Oct 09, 2024Sep 05, 2024", "10/09/202409/05/2024"):
        assert flags("Seen 10/9/2024 and 9/5/2024.", page) == [], page
    assert ("number", "9/6/2024") in flags("Seen 9/6/2024.", "Oct 09, 2024Sep 05, 2024")


def test_two_scores_printed_with_no_space_are_two_scores() -> None:
    assert flags("Pain improved to 7/10.", "Pain -3/107/10") == []
    assert ("number", "8/10") in flags("Pain improved to 8/10.", "Pain -3/107/10")


# ---- 2 and 3. a residual entry's repair -------------------------------------------------
def residual() -> tuple[V.Entry, V.VisitPages]:
    e = V.Entry(["09/05/2024\nLakeside Clinic | Office visit",
                 "Seen 9/5/2024 for neck pain, first injured 3/1/2024. (FILE: a.pdf, p. 1)"], "x.md")  # fmt: skip
    v = V.VisitPages(V.RESIDUAL, "", "", pages={A1: "Office visit 09/05/2024 neck pain", A2: "Injury date 03/01/2024",
                                                A3: "Unrelated page"})  # fmt: skip
    return e, v


def test_a_residual_entry_flags_a_value_its_cited_pages_do_not_print() -> None:
    e, v = residual()
    r = V.check(e, v, ALIAS, cover=False)
    assert [(p["kind"], p["item"]) for p in r.problems] == [("number", "3/1/2024")]


def test_a_shortened_residual_repair_may_strip_the_flagged_value() -> None:
    e, v = residual()
    stripped = "Seen 9/5/2024 for neck pain, first injured earlier."
    reply = {"replace": [{"id": "P1", "t": stripped, "pages": [A1]}], "add": [], "drop": []}
    r = V.Result(long=5)
    V.apply_repair(e, v, reply, ALIAS, r, bare=False)
    assert (r.accepted, r.rejected) == (1, 0)
    assert V.check(e, v, ALIAS, cover=False).problems == []


def test_a_residual_repair_is_shown_the_page_that_prints_a_flagged_value() -> None:
    e, v = residual()
    r = V.check(e, v, ALIAS, cover=False)
    shown = request_pages(e, v, ALIAS, False, r.problems)
    assert set(shown.pages) == {A1, A2}, "its own page and the one printing 3/1/2024, not the unrelated one"
    reply = {"replace": [{"id": "P1", "t": "Seen 9/5/2024 for neck pain, first injured 3/1/2024.", "pages": [A1, A2]}],
             "add": [], "drop": []}  # fmt: skip
    done = V.Result()
    V.apply_repair(e, v, reply, ALIAS, done, bare=False)
    assert done.accepted == 1 and V.check(e, v, ALIAS, cover=False).problems == []


# ---- 4. a visit's own pages left in the residual -----------------------------------------
def test_a_visits_entry_may_cite_an_unkept_page_printing_its_own_date() -> None:
    v = V.VisitPages("v1", "2026-01-22", "Lakeside Clinic", pages={A1: "Visit Date: 01/22/2026 neck pain 6/10"},
                     near=V.same_date({A2: "Visit Date: Jan 22, 2026 BMI 27.1", A3: "Visit Date: 02/03/2026 BMI 30.2"},
                                      "2026-01-22"))  # fmt: skip
    assert set(v.near) == {A2}
    ok = V.Entry(["01/22/2026\nLakeside Clinic | Evaluation", "BMI was 27.1. (FILE: a.pdf, p. 2)"], "x.md")
    assert V.check(ok, v, ALIAS).problems == []
    other = V.Entry(["01/22/2026\nLakeside Clinic | Evaluation", "BMI was 30.2. (FILE: a.pdf, p. 3)"], "x.md")
    assert "citation" in {p["kind"] for p in V.check(other, v, ALIAS).problems}, "a page of another date"


# ---- a fourth walk (2026-12-05): two glues the first fix did not read ---------------------
def test_a_date_with_a_number_printed_straight_after_it_is_still_the_date() -> None:
    pages = {A2: "Visit Date: Jan 22, 20261234567 BMI 27.1", A3: "Visit Date: 01/22/202698765 BMI 27.1"}
    assert set(V.same_date(pages, "2026-01-22")) == {A2, A3}
    assert V.same_date({A2: "Visit Date: Jan 22, 20251234567"}, "2026-01-22") == {}, "another year is not this date"


def test_three_scores_printed_in_a_run_are_three_scores() -> None:
    assert flags("Pain was 3/10, then 7/10, then 10/10.", "Pain -3/107/1010/10") == []
    assert ("number", "4/10") in flags("Pain was 4/10.", "Pain -3/107/1010/10")


# ---- the redo's hold (2026-12-06): a print whose text layer is glyph codes ---------------
GLYPHS = "q04x17 2b2 31f 9k 8 0r42 3d3 17s 55h09 1j2 09v11 7w 3 88z20 1n14 4c 6 0p0 72 39y 1u5 " * 20 + "Page"


def test_numbers_cited_to_a_page_with_no_readable_number_are_reported_not_held() -> None:
    got = flags("Seen 9/5/2024, BP 142/88.", GLYPHS)
    assert got and {k for k, _ in got} == {"unread_page"}
    r = V.Result(problems=R.fabrication(["Seen 9/5/2024. (FILE: a.pdf, p. 1)"], {A1: GLYPHS}))
    assert not V.held(r, V.DEFAULT_HOLD, 0)


def test_a_readable_page_with_a_changed_vital_still_holds() -> None:
    assert ("number", "142/88") in flags("BP 142/88.", "BP 124/88 on 09/05/2024")


def test_a_lab_grid_is_a_readable_page() -> None:
    grid = "Component Value Range Units Sodium 138 135-145 mmol/L Potassium 4.1 3.5-5.1 mmol/L " * 3
    assert not R.unreadable(grid)
    assert ("number", "142/88") in flags("BP 142/88.", grid)


def test_a_page_of_prose_is_a_readable_page() -> None:
    prose = "Patient presents with neck pain after a rear impact collision on 09/05/2024. " * 4
    assert not R.unreadable(prose)
