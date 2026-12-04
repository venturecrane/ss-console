"""The bug-review findings on the listing and relation rules, each with its control, at $0.

Every file, name, number and date here is invented.
"""

from __future__ import annotations

from typing import Any

from jobs.medchron.visits import (
    affirm as AF,
    cut as CUT,
    labels as L,
    layout as LY,
    listing as LS,
    page_kinds as PGK,
    regions as RG,
    relation as RL,
)

CLINIC = "NORTHGATE MEDICAL CENTER"


class NoLabels(L.Labeller):
    def __init__(self) -> None:
        super().__init__(None)

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return {}


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def residual(*pages: str) -> CUT.Cut:
    return CUT.cut({"forms.pdf": doc(*pages)}, labels=NoLabels())


# ---------------------------------------------------------------------------
# 2. A content signature never takes a page that carries care
# ---------------------------------------------------------------------------

PATHOLOGY = (
    "SURGICAL PATHOLOGY REPORT\nAccession SP-25-0412\nSpecimen: disc material, lumbar\nReceived in formalin\n"
    "FINAL DIAGNOSIS: fragments of herniated nucleus pulposus"
)
LAB_LIST = "ACCESSION LIST\nAccession Specimen Collected Received\n24-118 Blood 04/02 08:10 04/02 09:00\n24-119 Urine 04/02 08:12"
IME = (
    "Claim Number: 55-1201\nAdjuster: Jordan Vale\nPolicy number PX-7733\n"
    "It is my opinion that the cervical strain was caused by the collision.\nImpairment rating: 5% whole person."
)
INSURER = (
    "Claim Number: 55-1201\nAdjuster: Jordan Vale\nPolicy number PX-7733\n"
    "We have received your letter and the file remains open. Please call with any questions."
)


def test_a_pathology_report_is_no_lab_accession_list():
    assert PGK.signature_kind(LAB_LIST) == PGK.LAB_LIST, "control: an accession list still lists"
    assert PGK.signature_kind(PATHOLOGY) is None
    assert LS.kind_of(PATHOLOGY, None) is None


def test_an_ime_opinion_is_no_insurer_correspondence():
    assert PGK.signature_kind(INSURER) == PGK.INSURER, "control: an adjuster's letter still lists"
    assert PGK.signature_kind(IME) is None
    assert LS.kind_of(IME, None) is None


# ---------------------------------------------------------------------------
# 3. A page with care never joins an administrative run
# ---------------------------------------------------------------------------

CUSTODIAN = (
    "CERTIFICATION OF RECORDS CUSTODIAN\nI am the custodian of records for the facility named above and the "
    "attached copies are true and complete."
)
CUSTODIAN_MORE = "The records were prepared in the regular course of business at or near the time of the acts recorded."
MRI = "FINDINGS\nAt the lower lumbar levels there is a disc protrusion.\nIMPRESSION\nL4-5 disc protrusion."


def test_an_mri_page_after_a_custodian_certification_stays_in_its_window():
    assert [(r.kind, r.pages) for r in LS.listing(residual(CUSTODIAN, CUSTODIAN_MORE), None)] == [
        ("Records custodian certification", [1, 2])
    ], "control: an untitled page of the certification joins its run"
    assert [(r.kind, r.pages) for r in LS.listing(residual(CUSTODIAN, MRI), None)] == [
        ("Records custodian certification", [1])
    ]


def test_a_care_word_without_care_headings_stops_a_run_too():
    bare = "At the lower lumbar levels there is an L4-5 disc protrusion with mild canal narrowing."
    assert not LS.continues(bare, "Records custodian certification", None)
    assert LS.continues(CUSTODIAN_MORE, "Records custodian certification", None)


def test_a_care_heading_counts_alone_on_its_line_without_a_colon():
    assert LS.CARE.search("IMPRESSION\nDisc protrusion.")
    assert LS.CARE.search("Findings\nNo fracture.")
    assert not LS.CARE.search("Findings were mailed to the office."), "control: not a heading mid-sentence"


# ---------------------------------------------------------------------------
# 4. A priced prescription history is a medication list, never billing
# ---------------------------------------------------------------------------

PHARMACY = (
    "PRESCRIPTION HISTORY\nDate of service  Drug  Qty  Price\n"
    "04/02/2025  ibuprofen 800 mg tablets  30  12.40\n04/20/2025  ibuprofen 600 mg tablets  20  9.10"
)
SUPPLIES = (
    "STATEMENT\nDate of service  Item  Qty  Price\n"
    "04/02/2025  lumbar support brace  1  112.40\n04/20/2025  cold pack  2  19.10"
)


def test_a_priced_prescription_history_is_not_marked_billing():
    assert PGK.itemization(PHARMACY), "the page has the shape of an itemization"
    c = residual(PHARMACY)
    LS.listing(c, None)
    assert c.files[0].residual_pages.get(1) != "billing"


def test_a_priced_statement_without_a_drug_is_still_billing():
    c = residual(SUPPLIES)
    LS.listing(c, None)
    assert c.files[0].residual_pages.get(1) == "billing"


# ---------------------------------------------------------------------------
# 5. An unrelated class of the claim's own body area never fires
# ---------------------------------------------------------------------------


def visit(printed: str, *body: str) -> str:
    return f"{CLINIC}\nOFFICE VISIT\nDate of service: {printed}\n" + "\n".join(body)


def relation_of(injuries: str, *body: str) -> tuple[str, str]:
    c = CUT.cut({"a.pdf": doc(visit("09/10/2025", *body))}, labels=NoLabels())
    d = next(iter(RL.decide(c, RL.Claim(injuries, "2025-03-04")).values()))
    return d.relation, d.rule


def test_a_chest_contusion_is_a_chest_injury():
    assert RG.region_hits("chest contusion from the seat belt") == {"chest"}
    assert RG.region_hits("blunt chest trauma") == {"chest"}


def test_chest_pain_on_a_chest_injury_claim_is_never_cardiac_history():
    assert relation_of("neck strain", "Chief complaint: chest pain") == (RL.HISTORY, RL.R5), "control"
    assert relation_of("seat belt chest contusion", "Chief complaint: chest pain")[0] == RL.TREATMENT
    assert RG.unrelated_hits("chest pain") == {"cardiac"}
    assert RG.unrelated_hits("chest pain", {"chest"}) == set()
    assert RG.unrelated_hits("chest pain after a chest wall contusion") == set()


def test_every_unrelated_area_is_a_region_and_a_class():
    assert set(RG.UNRELATED_AREAS) <= set(RG.UNRELATED)
    assert set().union(*RG.UNRELATED_AREAS.values()) <= set(RG.REGIONS)
    assert RG.unrelated_hits("influenza", set(RG.REGIONS)) == {"flu or covid"}, "a class with no area fires anywhere"


def test_road_rash_is_a_wound_never_a_rash():
    assert "wound" in RG.sequela_hits("Road rash follow up", "cc")
    assert "wound" in RG.sequela_hits("Abrasions to both forearms", "cc")
    assert RG.unrelated_hits("Road rash follow up") == set()
    assert RG.unrelated_hits("Rash on both arms") == {"dermatologic"}, "control: a rash is still dermatologic"


# ---------------------------------------------------------------------------
# 6. A negation covers its own list, not a new finding after it
# ---------------------------------------------------------------------------


def test_without_covers_its_own_item_only():
    assert RG.region_hits("Chest pain without radiation, left rib fractures") == {"chest"}
    assert "left rib fractures" in AF.affirmed("Chest pain without radiation, left rib fractures")


def test_a_negated_list_runs_on_but_a_qualified_new_finding_is_affirmed():
    assert RG.region_hits("denies headache, neck pain") == set()
    assert RG.region_hits("denies headache, neck pain, back pain") == set()
    assert RG.region_hits("denies headache, left rib fractures") == {"chest"}
    assert RG.region_hits("no neck pain, patient reports low back pain") == {"lower back"}
    assert not AF.runs_on("left rib fractures") and AF.runs_on("neck pain")


# ---------------------------------------------------------------------------
# A billing page is left out only when it carries no care
# ---------------------------------------------------------------------------

NOTES_WITH_LIEN = (
    "TREATMENT SUMMARY\nMRI of the lumbar spine showed an L4-5 protrusion.\n"
    "An epidural injection was given and the low back pain improved.\n"
    "Charges 1,200.00\nPayments 300.00\nLien balance 900.00"
)
EOB = (
    "EXPLANATION OF BENEFITS\nClaim number 55120\nCPT 97110\nCharges 240.00\nPayments 180.00\n"
    "Balance 60.00\nThis is not a bill."
)
CLAIM_FORM = (
    "HEALTH INSURANCE CLAIM FORM\n1a. INSURED'S I.D. NUMBER 00X1234\n"
    "21. DIAGNOSIS OR NATURE OF ILLNESS OR INJURY\nA. S13.4XXA  B. M54.2\n24. CHARGES 240.00 120.00 60.00"
)


def left_out_billing(page: str) -> tuple[bool, set[tuple[str, int]], int]:
    c = residual(page)
    rows = LS.listing(c, None)
    return c.files[0].residual_pages.get(1) == "billing", LS.billing_left_out(c), LY.left_out(c, rows)["billing"]


def test_a_notes_page_with_a_lien_balance_is_written_not_left_out():
    marked, gone, n = left_out_billing(NOTES_WITH_LIEN)
    assert marked, "the cut marks it billing (is_billing alone)"
    assert (gone, n) == (set(), 0)


def test_an_eob_and_a_claim_form_are_still_left_out():
    for page in (EOB, CLAIM_FORM):
        marked, gone, n = left_out_billing(page)
        assert marked and gone == {("forms.pdf", 1)} and n == 1, page.splitlines()[0]
    assert LS.bill_without_care(CLAIM_FORM) and not LS.bill_without_care(NOTES_WITH_LIEN)
