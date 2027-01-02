"""The cut as the chronology kind calls it (``chronology.cut.cut_records``): pages and the reader's labels in,
visits with their line ranges out, at $0. Every file, name and date here is invented."""

from __future__ import annotations

import pytest

from packs.law_ca.chronology import cut, values

CLINIC = "DESERT BLOOM PHYSICAL THERAPY"


def page(file: str, n: int, text: str) -> dict[str, object]:
    return {"file": file, "page": n, "text": text}


THERAPY = [
    page("pt.pdf", 1, f"{CLINIC}\nInitial Evaluation\nDate of Service: 04/01/2025\nNeck pain 7 of 10 after a collision."),
    page("pt.pdf", 2, "Plan: therapeutic exercise twice weekly.\nGoals reviewed with the patient."),
    page("pt.pdf", 3, f"{CLINIC}\nDaily Treatment Notes\nVisit 5, 04/02/2025\nTherapeutic exercise, pain 6 of 10.\n"
                      "Visit 6, 04/09/2025\nManual therapy, pain 4 of 10."),
]  # fmt: skip


def test_a_page_with_two_sessions_is_cut_by_its_lines_and_a_continuation_page_rides_with_its_note():
    got = cut.cut_records(THERAPY, {}, None).visits
    assert [(v.vid, v.date, v.facility, v.key) for v in got] == [
        ("v001", "2025-04-01", CLINIC, "desert bloom physical therapy"),
        ("v002", "2025-04-02", CLINIC, "desert bloom physical therapy"),
        ("v003", "2025-04-09", CLINIC, "desert bloom physical therapy"),
    ]
    first, five, six = got
    assert first.spans == (cut.Span("pt.pdf", 1, 0, 4), cut.Span("pt.pdf", 2, 0, 2))
    assert first.pages == (("pt.pdf", 1), ("pt.pdf", 2))
    lines = THERAPY[2]["text"].splitlines()  # type: ignore[union-attr]
    # the letterhead and title above the first session go with it; each session holds its own lines only
    assert five.spans == (cut.Span("pt.pdf", 3, 0, 4),) and "pain 6 of 10" in lines[3]
    assert six.spans == (cut.Span("pt.pdf", 3, 4, 6),) and "pain 4 of 10" in lines[5]


def test_the_readers_date_keys_a_page_with_no_heading_and_a_birth_date_never_does():
    pages = [page("lab.pdf", 1, "MERIDIAN GENERAL HOSPITAL\nLaboratory\nHemoglobin 13.1 g/dL\nDrawn 01/14/2026"),
             page("lab.pdf", 2, "MERIDIAN GENERAL HOSPITAL\nLaboratory\nBorn 06/14/1986\nWBC 8.2")]  # fmt: skip
    labels = {"lab.pdf#1": {"dates": [{"d": "01/14/2026", "r": "collected"}], "starts": True},
              "lab.pdf#2": {"dates": [{"d": "06/14/1986", "r": "service"}], "starts": True}}  # fmt: skip
    got = cut.cut_records(pages, labels, "1986-06-14")
    assert [(v.date, v.pages) for v in got.visits if v.date] == [("2026-01-14", (("lab.pdf", 1),))]
    unkeyed = cut.cut_records(pages, labels, None)
    assert "1986-06-14" in {v.date for v in unkeyed.visits}, "control: without the birth date it would key"


def test_undated_care_no_visit_takes_is_returned_last_with_no_date_and_billing_is_residual():
    bill = "ITEMIZED STATEMENT\nCharges 240.00\nPayments 180.00\nBalance 60.00"
    pages = [
        page("a.pdf", 1, "NORTHGATE MEDICAL CENTER\nOffice Visit\nDate of Service: 05/07/2025\nNeck pain."),
        page("a.pdf", 2, bill),
        page("b.pdf", 1, "HOME EXERCISE PROGRAM\nChin tucks ten times, three times a day."),
    ]
    got = cut.cut_records(pages, {}, None)
    assert [(v.vid, v.date) for v in got.visits] == [("v001", "2025-05-07"), ("u001", None)]
    assert got.visits[-1].spans == (cut.Span("b.pdf", 1, 0, 2),)
    assert got.residual == {("a.pdf", 2): "billing", ("b.pdf", 1): "undated"}


def test_a_repeat_print_is_set_aside_and_the_lines_it_adds_are_read():
    report = "LAKESIDE IMAGING ASSOCIATES\nCT Chest Report\nExam Date: 03/04/2025\n" + "\n".join(
        f"Axial slice group {k} shows normal lung parenchyma with no consolidation in zone {k}." for k in range(1, 9)
    )
    pages = [page("ct-a.pdf", 1, report), page("ct-b.pdf", 1, report + "\nADDENDUM 03/06/2025: 4 mm nodule.")]
    (v,) = cut.cut_records(pages, {}, None).visits
    assert v.spans == (cut.Span("ct-a.pdf", 1, 0, 11), cut.Span("ct-b.pdf", 1, 10, 12))
    assert v.set_aside == (cut.Span("ct-b.pdf", 1, 0, 10),)


def test_the_firms_names_key_one_visit_across_two_spellings():
    pages = [page("a.pdf", 1, "Northgate Med Ctr\nPhysician Note\nDate of Service: 03/04/2025\nCervical strain."),
             page("b.pdf", 1, "NORTHGATE MEDICAL CTR\nNursing Note\nDate of Service: 03/04/2025\nIce applied.")]  # fmt: skip
    aliases = {"Northgate Medical Center": ["Northgate Med Ctr", "Northgate Medical Ctr"]}
    (v,) = cut.cut_records(pages, {}, None, aliases=aliases).visits
    assert v.facility == "Northgate Medical Center" and v.pages == (("a.pdf", 1), ("b.pdf", 1))
    assert len(cut.cut_records(pages, {}, None).visits) == 2, "control: without the firm's names, two visits"


def test_an_unknown_switch_is_refused():
    with pytest.raises(ValueError, match="unknown cut switch"):
        cut.cut_records(THERAPY, {}, None, off=("no_such_rule",)).visits


# ---------------------------------------------------------------------------
# Dates: one reader for the cut and for the cites
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "printed", ["04-Mar-2025", "04Mar2025", "04-Mar-25", "3/ 4/ 2025", "04-Mar-202502:15 PM", "4th March 2025"]
)
def test_values_reads_every_spelling_the_old_route_read(printed: str):
    assert values.dates_in(f"Exam date: {printed}") == {"2025-03-04"}
    assert values.date_of(printed) == "2025-03-04"


def test_dates_are_listed_in_the_order_printed_and_spans_say_where():
    text = "Seen 04/09/2025 after 04-Mar-2025 and again 04/09/2025"
    assert values.dates_listed(text) == ["2025-04-09", "2025-03-04"]
    assert [text[a:b] for a, b, _ in values.date_spans(text)] == ["04/09/2025", "04-Mar-2025", "04/09/2025"]


def test_a_day_month_run_into_other_characters_is_no_date():
    assert values.dates_in("Ref 114Jan2026 / A14Jan2026 / 14-Jan2026 / Jan-26") == set()


def test_a_dotted_number_with_a_two_digit_last_part_is_no_date_and_a_dotted_four_digit_year_is():
    assert values.dates_in("Lidocaine 12.5.10 mg, form version 1.2.25") == set()
    assert values.dates_in("Seen 03.04.2025") == {"2025-03-04"}
    assert values.dates_in("Seen 3/4/25 and 3-5-25") == {"2025-03-04", "2025-03-05"}


def test_an_undated_run_is_named_by_the_firms_name_its_letterhead_prints():
    pages = [page("a.pdf", 1, "Northgate Med Ctr\nHOME EXERCISE PROGRAM\nChin tucks ten times, three times a day.")]
    (run,) = cut.cut_records(pages, {}, None, aliases={"Northgate Medical Center": ["Northgate Med Ctr"]}).visits
    assert (run.date, run.facility) == (None, "Northgate Medical Center")


def test_a_visit_gives_its_kept_prints_the_pages_a_citation_may_name_and_the_lines_a_reprint_adds():
    report = "LAKESIDE IMAGING ASSOCIATES\nCT Chest Report\nExam Date: 03/04/2025\n" + "\n".join(
        f"Axial slice group {k} shows normal lung parenchyma with no consolidation in zone {k}." for k in range(1, 9)
    )
    pages = [page("ct-a.pdf", 1, report), page("ct-b.pdf", 1, report + "\nADDENDUM 03/06/2025: 4 mm nodule.")]
    (v,) = cut.cut_records(pages, {}, None).visits
    (kept,) = v.kept
    assert (kept.file, kept.pages, kept.kind) == ("ct-a.pdf", (1,), "study") and kept.text == report
    assert kept.spans == (cut.Span("ct-a.pdf", 1, 0, 11),)
    assert [(a.file, a.pages) for a in v.added] == [("ct-b.pdf", (1,))] and "4 mm nodule" in v.added[0].text
    assert v.cited == (("ct-a.pdf", 1), ("ct-b.pdf", 1))
    (whole,) = cut.cut_records([page("ct-a.pdf", 1, report), page("ct-c.pdf", 1, report)], {}, None).visits
    assert whole.pages == (("ct-a.pdf", 1),) and whole.cited == (("ct-a.pdf", 1), ("ct-c.pdf", 1)), (
        "a reprint set aside whole is read nowhere but may be cited"
    )


def test_the_records_name_each_left_over_page_that_prints_a_visits_date():
    pages = [
        page("a.pdf", 1, "NORTHGATE MEDICAL CENTER\nOffice Visit\nDate of Service: 05/07/2025\nNeck pain."),
        page("a.pdf", 2, "ITEMIZED STATEMENT\nService 05/07/2025\nCharges 240.00\nPayments 180.00\nBalance 60.00"),
        page("b.pdf", 1, "HOME EXERCISE PROGRAM\nChin tucks ten times, three times a day."),
    ]
    got = cut.cut_records(pages, {}, None)
    assert got.printing("2025-05-07") == [("a.pdf", 2)]
    assert got.residual_text[("b.pdf", 1)].startswith("HOME EXERCISE PROGRAM")
    (run,) = [v for v in got.visits if v.date is None]
    assert [(p.file, p.kind) for p in run.kept] == [("b.pdf", "undated")]
