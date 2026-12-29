"""The visit-first answer key's tests of the cut itself, ported with it (``chronology/cut``), at $0.

From the old route's runners/tasks/tests/test_visit_first_answer_key.py, written from the plan's examples,
named risks and critic cases (docs/plans/chron-visit-first/map.md). Its tests of later steps (packets, the
re-cut after a writer's answer, the visit check) are not the cut's and stay with the old route. Every value
is invented.
"""

from __future__ import annotations

import pytest

from packs.law_ca.chronology.cut import cut as CUT, prints as P
from packs.law_ca.tests.cut_support import Reader, all_placed, cut, doc, lines_of, sections

NORTHGATE = {"Northgate Medical Center": ["NORTHGATE MEDICAL CENTER", "Northgate Med Ctr"]}


def on(c: CUT.Cut, date: str) -> list[CUT.Visit]:
    return [v for k, v in c.visits.items() if k[0] == date]


def dates(c: CUT.Cut) -> set[str]:
    return {k[0] for k in c.visits}


def ed_page(n: int) -> str:
    return (
        f"NORTHGATE MEDICAL CENTER\nEmergency Department Record (continued)\n"
        f"Reassessment number {n}: patient resting quietly, heart rate {70 + n}, pain score {n % 10} of 10, "
        f"ondansetron {n} mg given as ordered, neck collar check item {n} recorded by nurse station {n}."
    )


def ed_first() -> str:
    return (
        "NORTHGATE MEDICAL CENTER\nEmergency Department Record\nDate of Service: 03/04/2025\n"
        "Chief complaint: neck pain after a rear-end collision.\n"
        "HPI: Patient was seen 02/01/2025 at urgent care for neck stiffness and given a soft collar.\n"
        "Reassessment number 1: patient resting quietly, heart rate 71, pain score 1 of 10."
    )


def ed_pages(n: int) -> list[str]:
    return [ed_first(), *(ed_page(k) for k in range(2, n + 1))]


def example1_files() -> dict[str, str]:
    """One ED visit printed in four files, 38 pages: A whole (12), B, C, D reprints of its first pages."""
    a = ed_pages(12)
    return {"ed-a.pdf": doc(*a), "ed-b.pdf": doc(*a[:10]), "ed-c.pdf": doc(*a[:8]), "ed-d.pdf": doc(*a[:8])}


THERAPY_P7 = (
    "DESERT BLOOM PHYSICAL THERAPY\nDaily Treatment Notes\n"
    "Visit 5, 04/02/2025\n"
    "Therapeutic exercise for the cervical spine, 25 minutes. Patient reports pain 6 of 10.\n"
    "Visit 6, 04/09/2025\n"
    "Manual therapy to the upper trapezius, 15 minutes. Patient reports pain 4 of 10."
)


def ct_report() -> str:
    body = " ".join(
        f"Axial slice group {k} through the chest shows normal lung parenchyma with no consolidation in zone {k}."
        for k in range(1, 9)
    )
    return (
        "LAKESIDE IMAGING ASSOCIATES\nCT Chest Report\nExam Date: 03/04/2025\n"
        f"Findings: Lungs are clear. No pneumothorax. Heart size normal. {body}\n"
        "Impression: No acute cardiopulmonary process.\nSigned by R. Example, MD"
    )


CT_ADDENDUM = "ADDENDUM 03/06/2025: 4 mm nodule, right lower lobe."


def stay_files() -> dict[str, str]:
    banner = "SAGUARO GENERAL HOSPITAL\nAdmission Date: 02/28/2025   Discharge Date: 03/03/2025"
    return {"stay.pdf": doc(
        f"{banner}\nProgress Note\nDate of Service: 03/01/2025\nAuthor: K. Example, MD\n"
        "Seen on rounds, neck pain improving, ambulating with assistance.\nNext visit: 04/16/2025\n"
        "Electronically signed by Dr. X 03/06/2025",
        f"{banner}\nProgress Note\nDate of Service: 03/02/2025\nAuthor: K. Example, MD\n"
        "Tolerating diet, pain controlled on oral medication.",
        f"{banner}\nNursing Note\nDate of Service: 03/02/2025\nVitals stable overnight, patient slept well.",
        f"{banner}\nDischarge Summary\nDate of Service: 03/03/2025\n"
        "Discharged home in stable condition with a cervical collar.",
    )}  # fmt: skip


class Same(Reader):
    """A reader answering every page with the same (date, role) rows; records the files it read."""

    def __init__(self, *rows: tuple[str, str]) -> None:
        super().__init__()
        self.rows = [{"d": d, "r": role} for d, role in rows]
        self.files: list[str] = []

    def answers(self, f, batch):
        self.files.append(f["id"])
        return {pg.number: {"dates": self.rows} for pg in batch}


def test_example_1_four_prints_of_one_er_visit_cut_to_one_visit_citing_one_print():
    c = cut(example1_files(), firm_aliases=NORTHGATE)
    assert list(c.visits) == [("2025-03-04", "Northgate Medical Center")]
    v = c.visits[("2025-03-04", "Northgate Medical Center")]
    assert {(s.file_id, p) for s in v.sections for p in s.pages} == {("ed-a.pdf", p) for p in range(1, 13)}
    aside = [(x.section.file_id, p) for x in v.prints.set_aside for p in x.section.pages]
    assert len(aside) == 26 and len(set(aside)) == 26
    assert all(x.cover.file_id == "ed-a.pdf" for x in v.prints.set_aside)
    all_placed(c)


def test_example_2_one_cumulative_therapy_page_is_two_visits_by_line_range():
    c = cut({"pt.pdf": doc(THERAPY_P7)})
    assert dates(c) == {"2025-04-02", "2025-04-09"}
    (v5,), (v6,) = on(c, "2025-04-02"), on(c, "2025-04-09")
    assert [s.page for s in v5.sections] == [1] and [s.page for s in v6.sections] == [1]
    assert not lines_of(v5.sections) & lines_of(v6.sections)
    t5, t6 = ("\n".join(s.text for s in v.sections) for v in (v5, v6))
    assert "pain 6 of 10" in t5 and "pain 4 of 10" not in t5
    assert "pain 4 of 10" in t6 and "pain 6 of 10" not in t6
    all_placed(c)


def test_example_3_a_second_print_adding_an_addendum_gives_the_report_once_and_the_addendum():
    c = cut({"ct-a.pdf": doc(ct_report()), "ct-b.pdf": doc(ct_report() + "\n" + CT_ADDENDUM)})
    assert dates(c) == {"2025-03-04"}
    (v,) = c.visits.values()
    assert [s.file_id for s in v.sections] == ["ct-a.pdf"]
    assert any("4 mm nodule" in a.section.text for a in v.prints.addenda)
    assert all(a.amends[0] == "ct-a.pdf" for a in v.prints.addenda)
    assert all(a.section.file_id == "ct-b.pdf" for a in v.prints.addenda), "cited to the print that carries it"


def test_example_4_two_lakeside_facilities_on_one_date_stay_two_visits():
    files = {
        "uc.pdf": doc("LAKESIDE URGENT CARE\nProgress Note\nDate of Service: 05/10/2025\n"
                      "Wrist pain after a fall on an outstretched hand. Splint applied."),
        "img.pdf": doc("LAKESIDE IMAGING ASSOCIATES\nRadiology Report\nExam Date: 05/10/2025\n"
                       "Three views of the left wrist. Soft tissue swelling over the radial styloid."),
    }  # fmt: skip
    vs = on(cut(files), "2025-05-10")
    assert len(vs) == 2
    facs = sorted(v.key[1].lower() for v in vs)
    assert "imaging" in facs[0] and "urgent" in facs[1]


def test_example_7_a_label_date_printed_only_in_a_signature_is_refused_and_the_page_is_residual():
    files = {"pt-misc.pdf": doc("Home exercise review\nPatient performed chin tucks and scapular retraction "
                                "with good form.\nElectronically signed by J. Roe, PT 02/11/2025")}  # fmt: skip
    reader = Same(("02/11/2025", "service"))
    c = cut(files, labels=reader)
    assert reader.files == ["pt-misc.pdf"]
    assert c.visits == {} and ("pt-misc.pdf", 1) in c.residual
    all_placed(c)


def test_example_7b_a_date_in_a_sentence_the_reader_calls_the_loss_date_is_refused():
    files = {"note.pdf": doc("Patient states the pain began 02/11/2025 while lifting boxes at work.\n"
                             "Range of motion limited in rotation.")}  # fmt: skip
    c = cut(files, labels=Same(("02/11/2025", "loss")))
    assert c.visits == {} and ("note.pdf", 1) in c.residual


def test_risk_2_one_facility_named_two_ways_is_one_visit_by_alias_or_by_their_shared_encounter_id():
    files = {
        "export-1.pdf": doc("NORTHGATE MEDICAL CENTER\nPhysician Note\nDate of Service: 03/04/2025\nCSN: 55501234\n"
                            "Cervical strain. Discharged with a soft collar and a work note."),
        "export-2.pdf": doc("Northgate Med Ctr\nNursing Note\nDate of Service: 03/04/2025\nCSN: 55501234\n"
                            "Ice pack applied to the posterior neck, patient education completed."),
    }  # fmt: skip
    assert len(on(cut(files, firm_aliases=NORTHGATE), "2025-03-04")) == 1
    (joined,) = on(cut(files), "2025-03-04")
    assert {s.file_id for s in joined.sections} == {"export-1.pdf", "export-2.pdf"}


def test_risk_3_a_date_in_an_hpi_sentence_opens_no_section():
    files = {"ed-a.pdf": doc(*ed_pages(2))}
    assert dates(cut(files, firm_aliases=NORTHGATE)) == {"2025-03-04"}
    assert all("2025-02-01" not in s.dates for s in sections(files["ed-a.pdf"], "ed-a.pdf"))


def test_risk_6_a_whole_file_that_is_a_reprint_is_set_aside_page_by_page_with_covers():
    c = cut(example1_files(), firm_aliases=NORTHGATE)
    (v,) = c.visits.values()
    assert {p for x in v.prints.set_aside if x.section.file_id == "ed-b.pdf" for p in x.section.pages} == set(
        range(1, 11)
    )
    assert not [r for r in c.residual if r[0] == "ed-b.pdf"]


def test_risk_11_two_same_day_encounters_at_one_facility_are_one_visit_both_kept():
    files = {
        "evening.pdf": doc("NORTHGATE MEDICAL CENTER\nEmergency Department Record\nDate of Service: 03/04/2025\n"
                           "CSN: 1002\nArrival 19:40. Returned with worsening headache. CT head negative."),
        "morning.pdf": doc("NORTHGATE MEDICAL CENTER\nEmergency Department Record\nDate of Service: 03/04/2025\n"
                           "CSN: 1001\nArrival 08:15. Neck pain after a collision. Soft collar applied."),
    }  # fmt: skip
    (v,) = cut(files, firm_aliases=NORTHGATE).visits.values()
    assert {s.file_id for s in v.sections} == {"evening.pdf", "morning.pdf"} and not v.prints.set_aside


def test_truth_3_an_inpatient_stay_is_one_visit_per_calendar_day_and_its_banner_keys_nothing():
    c = cut(stay_files())
    assert dates(c) == {"2025-03-01", "2025-03-02", "2025-03-03"}
    assert len(on(c, "2025-03-02")) == 1
    all_placed(c)


def test_critic_next_visit_line_opens_nothing():
    files = {"pcp.pdf": doc("MESA FAMILY PRACTICE\nOffice Visit\nDate of Service: 03/20/2025\n"
                            "Neck stiffness improving with home exercise.\nNext visit: 04/16/2025\n"
                            "Continue current plan.")}  # fmt: skip
    assert dates(cut(files)) == {"2025-03-20"}
    (s,) = sections(files["pcp.pdf"], "pcp.pdf")
    assert s.date == "2025-03-20"


def test_critic_a_signature_date_opens_nothing():
    files = {"pcp.pdf": doc("MESA FAMILY PRACTICE\nOffice Visit\nDate of Service: 03/04/2025\n"
                            "Neck pain 5 of 10.\nElectronically signed by Dr. X 03/06/2025")}  # fmt: skip
    assert dates(cut(files)) == {"2025-03-04"}
    assert len(sections(files["pcp.pdf"], "pcp.pdf")) == 1


@pytest.mark.parametrize(
    "spelled",
    ["2025-03-04", "03-04-2025", "March 4, 2025", "03/04/2025", "04-Mar-2025", "04Mar2025", "04-Mar-25",
     "3/ 4/ 2025", "04-Mar-202502:15 PM"],
)  # fmt: skip
def test_critic_every_spelling_of_a_date_keys_the_same_visit(spelled):
    text = f"MESA SPINE CLINIC\nOffice Visit\nDate of Service: {spelled}\nNeck pain 5 of 10."
    (s,) = sections(doc(text), "spine.pdf")
    assert s.date == "2025-03-04"


def test_critic_three_spellings_in_three_files_are_one_visit():
    files = {
        f"spine-{i}.pdf": doc(f"MESA SPINE CLINIC\nOffice Visit\nDate of Service: {d}\nDistinct finding number {i}.")
        for i, d in enumerate(["2025-03-04", "03-04-2025", "March 4, 2025"])
    }
    c = cut(files)
    assert dates(c) == {"2025-03-04"} and len(c.visits) == 1
    (v,) = c.visits.values()
    assert len(v.sections) == 3


def test_prints_two_different_scans_of_one_note_are_both_kept_whole():
    a = "MESA SPINE CLINIC\nOffice Visit\nDate of Service: 03/04/2025\nNeck pain 5 of 10. Tender at C5."
    b = "MESA SPINE CLINIC\nOffice Visit\nDate of Service: 03/04/2025\nNeck pa1n 5 of l0. Tender at CS. Spasm noted."
    got = P.choose([*sections(doc(a), "scan-a.pdf"), *sections(doc(b), "scan-b.pdf")])
    assert {s.file_id for s in got.kept} == {"scan-a.pdf", "scan-b.pdf"} and not got.set_aside


def test_prints_the_kept_print_is_the_one_with_most_text_and_ties_go_to_file_order():
    full = ed_first()
    got = P.choose([*sections(doc(full), "first.pdf"), *sections(doc(full), "second.pdf")])
    assert [s.file_id for s in got.kept] == ["first.pdf"]
    assert [(x.section.file_id, x.cover.file_id) for x in got.set_aside] == [("second.pdf", "first.pdf")]


def test_the_partition_invariant_reports_a_lost_section():
    c = cut(stay_files())
    assert CUT.partition_problems(c) == []
    c.visits.pop(next(iter(c.visits)))
    assert CUT.partition_problems(c)
    with pytest.raises(CUT.PartitionError):
        CUT.check(c)


@pytest.mark.parametrize(
    "build",
    [example1_files, stay_files, lambda: {"pt.pdf": doc(THERAPY_P7)},
     lambda: {"ct-a.pdf": doc(ct_report()), "ct-b.pdf": doc(ct_report() + "\n" + CT_ADDENDUM)}],
    ids=["example1", "stay", "therapy", "addendum"],
)  # fmt: skip
def test_every_line_of_every_fixture_is_placed_exactly_once(build):
    all_placed(cut(build(), firm_aliases=NORTHGATE))
