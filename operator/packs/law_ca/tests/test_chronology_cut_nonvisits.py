"""Dated pages that are not care leave the visits (``cut/nonvisits``), a residual care page of one visit's
date joins it (``cut/carry.dated_care``), and each rule's off-switch restores the safe form
(``cut/switches``), at $0.

Ported with the cut from the old route (runners/tasks/tests/test_visit_nonvisits.py and
test_visit_switches.py, the tests of the cut itself). Every file, name and date here is invented.
"""

from __future__ import annotations

from packs.law_ca.chronology.cut import cut as CUT, kinds as K, nonvisits as NV
from packs.law_ca.tests import cut_support as cs

CLINIC = "NORTHGATE MEDICAL CENTER"
SPINE = "MESA VERDE SPINE CENTER"
EOB = (
    "EXPLANATION OF BENEFITS\nDate of service: 04/02/2025\nClaim number 55120\n"
    "Provider charge 240.00\nPlan paid 180.00\nPatient owes 60.00\nThis is not a bill."
)
FILING = (
    "SUPERIOR COURT OF THE STATE\nNOTICE OF HEARING\nDate: 04/03/2025\n"
    "The hearing on the motion is set in department 12 before the assigned judge."
)
MISC = (
    "Thank you for your request. Copies will be mailed within ten business days of the date we receive "
    "payment. No refunds are issued for duplicate requests made in error."
)


def visit_page(fac: str, printed: str, *body: str) -> str:
    return f"{fac}\nOFFICE VISIT\nDate of service: {printed}\n" + "\n".join(body)


def care(*body: str) -> str:
    return "\n".join(["PROGRESS NOTE", *body])


def cut(*off: str, **files: list[str]) -> CUT.Cut:
    c = cs.cut({f"{name}.pdf": cs.doc(*pages) for name, pages in files.items()}, off=off)
    assert CUT.partition_problems(c) == []
    return c


def dates(c: CUT.Cut) -> dict[str, list[tuple[str, int]]]:
    return {v.date: sorted({(s.file_id, p) for s in v.prints.kept for p in s.pages}) for v in c.visits.values()}


# ---------------------------------------------------------------------------
# Non-visits
# ---------------------------------------------------------------------------


def test_a_dated_eob_only_visit_is_billing_residual():
    c = cut(a=[EOB, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")])
    assert list(dates(c)) == ["2025-05-07"]
    assert c.files[0].residual_pages.get(1) == "billing"
    assert {p for p, _, _ in c.files[0].residual} == {1}


def test_a_dated_court_filing_is_no_visit_and_is_marked_nonrecord():
    c = cut(a=[FILING, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")])
    assert list(dates(c)) == ["2025-05-07"]
    assert c.files[0].residual_pages.get(1) == "nonrecord"
    assert K.kind_of(FILING, ()) == "Court or legal filing"


def test_a_visit_with_one_clinical_page_and_one_bill_page_stays():
    c = cut(a=[visit_page(CLINIC, "04/02/2025", "Chief complaint: neck pain", "Assessment: cervical strain"), EOB])
    assert "2025-04-02" in dates(c)
    assert ("a.pdf", 1) in dates(c)["2025-04-02"]


def test_a_care_heading_keeps_a_billing_titled_page_a_visit():
    page = EOB + "\nAssessment: cervical strain, improving"
    c = cut(a=[page, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")])
    assert "2025-04-02" in dates(c), "control: a care heading on the page keeps the visit"


def test_a_drug_or_a_labelled_value_keeps_a_non_clinical_page_with_its_visit():
    assert NV.page_class(FILING, ()) == NV.NONRECORD
    assert NV.page_class(FILING + "\nIbuprofen was discussed.", ()) is None
    assert NV.page_class(FILING + "\nBP 124/80 recorded.", ()) is None


def test_a_claim_form_and_an_insurer_letter_are_non_visits_by_their_content():
    claim = "HEALTH INSURANCE CLAIM FORM\nDate: 04/02/2025\nPatient name and address on file."
    insurer = "Medicare Secondary Payer Recovery Contractor\nDate: 04/02/2025\nConditional payment notice."
    assert K.signature(claim) == K.CLAIM_FORM and NV.page_class(claim, ()) == NV.BILLING
    assert K.signature(insurer) == K.INSURER and NV.page_class(insurer, ()) == NV.NONRECORD
    assert K.signature(insurer + "\nDiagnosis: cervical strain.") is None, "a letter naming a diagnosis is care"


def test_a_firm_non_record_class_keeps_its_page_residual():
    classes = [{"name": "Fax cover", "patterns": [r"(?i)^\s*FAX TRANSMITTAL"]}]
    cover = "FAX TRANSMITTAL\nDate of service: 04/02/2025\nPages: 3"
    files = {"a.pdf": cs.doc(cover, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain"))}
    c = cs.cut(files, classes=classes, firm_aliases={"Northgate Medical Center": [CLINIC]})
    assert list(dates(c)) == ["2025-05-07"] and c.files[0].residual_pages.get(1) == "nonrecord"


# ---------------------------------------------------------------------------
# Dated care pages join their one visit
# ---------------------------------------------------------------------------

NOTE = care("Assessment: neck tenderness on exam, improving.", "Electronically signed by the provider 04/02/2025")
APRIL, MAY = (
    visit_page(CLINIC, "04/02/2025", "Chief complaint: neck pain"),
    visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain"),
)


def test_a_residual_care_page_printing_one_visits_date_joins_it():
    c = cut(a=[NOTE, APRIL, MAY])
    assert dates(c)["2025-04-02"] == [("a.pdf", 1), ("a.pdf", 2)]
    assert 1 not in c.files[0].residual_pages


def test_a_care_page_whose_date_two_visits_hold_in_its_file_stays_residual():
    c = cut(a=[NOTE, APRIL, visit_page(SPINE, "04/02/2025", "Chief complaint: low back pain"), MAY])
    assert len([v for v in c.visits.values() if v.date == "2025-04-02"]) == 2
    assert c.files[0].residual_pages.get(1) == "undated"


def test_a_care_page_printing_another_visits_date_too_stays_residual():
    note = NOTE + "\nNext visit planned for 05/07/2025"
    c = cut(a=[note, APRIL, MAY])
    assert c.files[0].residual_pages.get(1) == "undated"


def test_a_care_page_never_joins_a_visit_of_another_file():
    june, july = (visit_page(CLINIC, d, "Chief complaint: neck pain") for d in ("06/01/2025", "07/01/2025"))
    c = cut(a=[APRIL], b=[NOTE, june, july])
    assert dates(c)["2025-04-02"] == [("a.pdf", 1)]
    assert c.files[1].residual_pages.get(1) == "undated"


# ---------------------------------------------------------------------------
# Each switch off restores the safe form
# ---------------------------------------------------------------------------


def test_window_copies_off_sets_no_residual_page_aside():
    page = f"{MISC}\n{MISC.replace('ten', 'twenty')}\n{MISC.replace('ten', 'thirty')}"
    assert cut(a=[page], b=[page + "\nA second copy went to counsel."]).files[1].aside
    assert not cut("window_copies", a=[page], b=[page + "\nA second copy went to counsel."]).files[1].aside


def test_nonvisit_demote_off_keeps_a_dated_eob_a_visit():
    later = visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")
    assert "2025-04-02" not in dates(cut(a=[EOB, later]))
    assert "2025-04-02" in dates(cut("nonvisit_demote", a=[EOB, later]))


def test_dated_care_attach_off_leaves_a_dated_care_page_residual():
    pages = [NOTE, APRIL, MAY]
    assert 1 not in cut(a=pages).files[0].residual_pages
    assert cut("dated_care_attach", a=pages).files[0].residual_pages.get(1) == "undated"


def test_the_title_and_content_switches_off_keep_a_filing_and_an_insurer_letter_visits():
    insurer = "Medicare Secondary Payer Recovery Contractor\nDate: 04/03/2025\nConditional payment notice."
    later = visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")
    assert "2025-04-03" not in dates(cut(a=[FILING, later]))
    assert "2025-04-03" in dates(cut("listing_titled_kinds", a=[FILING, later]))
    assert "2025-04-03" not in dates(cut(a=[insurer, later]))
    assert "2025-04-03" in dates(cut("listing_signature_kinds", a=[insurer, later]))
