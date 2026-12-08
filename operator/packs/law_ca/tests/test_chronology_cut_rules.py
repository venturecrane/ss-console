"""Rules of the ported cut its copied tests did not reach, each shown with its guard (``chronology/cut``).

Written with the port, one test per rule a removed guard would change: the joins of a section that names
no facility, what never opens a section, a discharge summary's date, repeat prints read without their fax
header, a note's own part pages, what is no visit, and a dated care page. Every file, name and date here
is invented.
"""

from __future__ import annotations

from packs.law_ca.chronology.cut import cut as CUT, labels as L, nonvisits as NV
from packs.law_ca.tests.cut_support import Rows, all_placed, cut, doc, sections

FAC = "NORTHGATE MEDICAL CENTER"
BODY = (
    "Chief complaint: neck pain after a rear-end collision at a stop light on the way to work.\n"
    "Exam shows paraspinal tenderness from the second to the sixth cervical level with guarding.\n"
    "Plan: ice, a soft collar for comfort, and a follow up in two weeks with the primary physician."
)


def dates(c: CUT.Cut) -> list[str]:
    return sorted(v.date for v in c.visits.values())


def note(date: str, body: str = BODY, head: str = FAC) -> str:
    return f"{head}\nProgress Note\nDate of Service: {date}\n{body}"


# ---------------------------------------------------------------------------
# A section whose page names no facility
# ---------------------------------------------------------------------------


def test_a_facility_less_section_sharing_half_its_shingles_joins_the_visit_of_its_date():
    c = cut({"a.pdf": doc(note("03/04/2025")), "b.pdf": doc(f"Progress Note\nDate of Service: 03/04/2025\n{BODY}")})
    assert dates(c) == ["2025-03-04"]
    first, second, _ = BODY.splitlines()
    most = f"Progress Note\nDate of Service: 03/04/2025\n{first}\n{second}\nIce applied by the nurse on shift."
    assert len(cut({"a.pdf": doc(note("03/04/2025")), "b.pdf": doc(most)}).visits) == 1, "about seven in ten join"
    other = "Progress Note\nDate of Service: 03/04/2025\nIce applied to the posterior neck, education completed."
    assert len(cut({"a.pdf": doc(note("03/04/2025")), "b.pdf": doc(other)}).visits) == 2, "control: no join"


def test_a_facility_less_section_beside_a_visits_section_in_its_file_joins_that_visit():
    nursing = "Nursing Note\nDate of Service: 03/04/2025\nIce applied, resting quietly, family at the bedside."
    c = cut({"a.pdf": doc(note("03/04/2025"), nursing)})
    assert len(c.visits) == 1 and {s.page for s in next(iter(c.visits.values())).sections} == {1, 2}


def test_a_facility_less_section_sharing_an_encounter_id_joins_the_visit_of_its_date():
    a = note("03/04/2025", BODY + "\nCSN: 7781234")
    b = "Nursing Note\nDate of Service: 03/04/2025\nCSN: 7781234\nIce applied, resting quietly."
    c = cut({"a.pdf": doc(a), "b.pdf": doc(b)})
    assert len(c.visits) == 1
    b2 = b.replace("7781234", "9990001")
    assert len(cut({"a.pdf": doc(a), "b.pdf": doc(b2)}).visits) == 2, "control: another encounter"


def test_two_facility_less_visits_of_one_date_that_do_not_join_are_both_kept():
    a = "Progress Note\nDate of Service: 03/04/2025\nWrist pain after a fall, splint applied, ice advised."
    b = "Progress Note\nDate of Service: 03/04/2025\nRash on the forearm, cream prescribed, recheck in a week."
    c = cut({"a.pdf": doc(a), "b.pdf": doc(b)})
    assert len(c.visits) == 2 and len(set(c.visits)) == 2
    all_placed(c)


# ---------------------------------------------------------------------------
# What opens a section
# ---------------------------------------------------------------------------


def test_a_date_line_naming_a_return_or_continuing_a_sentence_opens_nothing():
    page = (f"{FAC}\nProgress Note\nDate of Service: 03/04/2025\nPain improving with home exercise and was\n"
            "date of service: 03/09/2025 per the referral\nDate: 04/16/2025 return to clinic")  # fmt: skip
    assert [s.date for s in sections(doc(page), "a.pdf")] == ["2025-03-04"]


def test_a_date_line_naming_an_admission_opens_nothing():
    page = f"{FAC}\nProgress Note\nDate of Service: 03/04/2025\nNeck pain.\nDate: 02/28/2025 Admitted from the ED"
    assert [s.date for s in sections(doc(page), "a.pdf")] == ["2025-03-04"]


def test_a_discharge_summary_opens_on_its_discharge_date():
    page = f"{FAC}\nDischarge Summary\nDischarge Date: 03/03/2025\nDischarged home with a cervical collar."
    (s,) = sections(doc(page), "a.pdf")
    assert (s.date, s.kind) == ("2025-03-03", "discharge")


def test_a_notes_repeated_header_on_its_next_page_does_not_open_a_second_section():
    second = f"{FAC}\nProgress Note\nDate of Service: 03/04/2025\nPlan reviewed with the patient."
    assert len(sections(doc(note("03/04/2025"), second), "a.pdf")) == 1


def test_a_page_titled_by_a_notes_own_part_or_continued_rides_with_the_note():
    for title in ("ASSESSMENT AND PLAN", "PROGRESS NOTE CONTINUED"):
        page = f"{title}\nCervical strain, improving. Continue home exercise."
        c = cut({"a.pdf": doc(note("03/04/2025"), page, note("03/18/2025"))})
        assert c.residual == [], title
        assert {p for v in c.visits.values() if v.date == "2025-03-04" for s in v.sections for p in s.pages} == {1, 2}


def test_a_session_heading_on_a_refused_line_is_no_session():
    text = "Updated by session 07/15/2024\nSession 07/22/2024\nTherapeutic exercise."
    assert L.session_dates(text, None, None) == ("2024-07-22",)


# ---------------------------------------------------------------------------
# Repeat prints and copies
# ---------------------------------------------------------------------------


def test_two_prints_of_one_note_that_differ_only_in_their_fax_header_are_one_print():
    fax = "03/10/2025 09:12 FROM: (555) 555-0100 RECORDS P. 002/040"
    fuller = note("03/04/2025", BODY + "\nCervical collar fitted before discharge.")
    c = cut({"a.pdf": doc(fuller), "b.pdf": doc(f"{fax}\n{note('03/04/2025')}")})
    (v,) = c.visits.values()
    assert len(v.sections) == 1 and len(v.prints.set_aside) == 1, "the fax header is no difference"
    assert any("Cervical collar fitted" in a.section.text for a in v.prints.addenda), "the added line is read"


def test_a_print_with_the_same_words_in_another_order_is_kept_whole():
    lines = BODY.splitlines()
    reordered = "\n".join([lines[2], lines[0], lines[1]])
    c = cut({"a.pdf": doc(note("03/04/2025")), "b.pdf": doc(note("03/04/2025", reordered))})
    (v,) = c.visits.values()
    assert {s.file_id for s in v.sections} == {"a.pdf", "b.pdf"} and not v.prints.set_aside


def test_a_residual_copys_added_line_stays_residual_on_its_page():
    misc = ("Thank you for your request. Copies will be mailed within ten business days of the date we receive "
            "payment. No refunds are issued for duplicate requests made in error.")  # fmt: skip
    page = f"{misc}\n{misc.replace('ten', 'twenty')}\n{misc.replace('ten', 'thirty')}"
    c = cut({"a.pdf": doc(page), "b.pdf": doc(page + "\nA second copy went to counsel.")})
    assert c.files[1].aside
    assert [t for _, _, t in c.files[1].residual] == ["A second copy went to counsel."]


# ---------------------------------------------------------------------------
# What is no visit, and a dated care page
# ---------------------------------------------------------------------------

LATER = f"{FAC}\nOFFICE VISIT\nDate of service: 05/07/2025\nChief complaint: neck pain"
INSURER = "Medicare Secondary Payer Recovery Contractor\nDate: 04/03/2025\nConditional payment notice."


def test_an_insurer_letter_naming_a_region_where_it_is_about_it_stays_a_visit():
    assert dates(cut({"a.pdf": doc(INSURER, LATER)})) == ["2025-05-07"]
    named = INSURER + "\nThe claimant reports neck pain since the collision."
    assert dates(cut({"a.pdf": doc(named, LATER)})) == ["2025-04-03", "2025-05-07"]


def test_a_negated_region_is_no_care_on_an_insurer_letter():
    for said in ("The claimant denies headache, neck pain.", "Neck pain: none."):
        assert dates(cut({"a.pdf": doc(f"{INSURER}\n{said}", LATER)})) == ["2025-05-07"], said


def test_a_diagnosis_index_under_another_title_is_no_visit():
    index = ("NOTICE OF PRIVACY PRACTICES\nDate: 04/02/2025\nS13.4XXA cervical sprain p. 12\n"
             "M54.2 cervicalgia p. 14\nS16.1XXA strain of neck muscle p. 19")  # fmt: skip
    assert NV.page_class(index, ()) == NV.NONRECORD
    assert NV.page_class(index.replace("S13.4XXA", "").replace("M54.2", "").replace("S16.1XXA", ""), ()) is None


def test_a_transcription_of_handwriting_is_never_a_non_visit_kind():
    filing = "SUPERIOR COURT OF THE STATE\nNOTICE OF HEARING\nDate: 04/03/2025\nThe hearing is set."
    assert NV.page_class(filing, ()) == NV.NONRECORD
    assert NV.page_class("[handwritten]\n" + filing, ()) is None


def test_two_dated_bills_on_one_page_stay_visits_since_a_page_is_never_split():
    eob = "EXPLANATION OF BENEFITS\nDate: {d}\nProvider charge 240.00\nPlan paid 180.00\nPatient owes 60.00"
    page = eob.format(d="04/02/2025") + "\n" + eob.format(d="04/09/2025").replace("EXPLANATION OF BENEFITS\n", "")
    assert dates(cut({"a.pdf": doc(page, LATER)})) == ["2025-04-02", "2025-04-09", "2025-05-07"]


def test_a_ledger_page_with_a_clinical_narrative_is_care():
    ledger = ("Date of service: 04/02/2025\nCharges 240.00\nPayments 180.00\nBalance 60.00\n"
              "Assessment: cervical strain, improving.")  # fmt: skip
    assert dates(cut({"a.pdf": doc(ledger)})) == ["2025-04-02"]


def test_a_dated_page_without_care_never_joins_a_visit_and_a_birth_date_line_is_no_second_date():
    april = f"{FAC}\nOFFICE VISIT\nDate of service: 04/02/2025\nChief complaint: neck pain"
    plain = "Records request completed 04/02/2025 for the patient."
    assert cut({"a.pdf": doc(plain, april, LATER)}).files[0].residual_pages.get(1) == "undated"
    born = "PROGRESS NOTE\nDOB: 01/02/1980\nAssessment: neck tenderness on exam, improving. Seen 04/02/2025."
    assert 1 not in cut({"a.pdf": doc(born, april, LATER)}).files[0].residual_pages


def test_an_undated_page_three_pages_after_a_kept_page_continues_its_visit_past_two_refused_pages():
    grid = "Vitals flowsheet\nService {a} and {b}\nPulse {p} and 76, pain 5 of 10 and 4 of 10."
    two = [{"d": "03/05/2025", "r": "service"}, {"d": "03/06/2025", "r": "service"}]
    rows = {("a.pdf", 2): {"dates": two}, ("a.pdf", 3): {"dates": two}}
    pages = [note("03/04/2025"), grid.format(a="03/05/2025", b="03/06/2025", p=72),
             "Intake and output record\n" + grid.format(a="03/05/2025", b="03/06/2025", p=90),
             "continued home exercise reviewed, tolerating well.", note("03/20/2025")]  # fmt: skip
    c = cut({"a.pdf": doc(*pages)}, labels=Rows(rows))
    assert c.residual == [("a.pdf", 2), ("a.pdf", 3)], "two accepted dates and no heading: residual"
    first = c.visits[("2025-03-04", FAC)]
    assert {p for s in first.sections for p in s.pages} == {1, 4}
