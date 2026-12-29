"""`visit_check` holds a faithful entry nothing and still catches real defects ($0).

Ported from the old route's ``runners/tasks/tests/test_visit_check_negation.py`` onto the pack's copy (``pagecheck``), bodies unchanged.

A rehearsal held a CONTROL whose every kept page was copied verbatim as its
own cited paragraph. These tests pin the fix, one per check-fault class:
coverage reading boilerplate, coverage wording, negation scope, wrapped lines
and OCR spaces, number spelling, and several citations in one bracket; and
the mutations the check must still catch. Every name and value is invented.
"""

from __future__ import annotations

import pytest

from packs.law_ca.tests.pagecheck_names import N, R, V

EX = 7
CONSENT = (
    "CONSENT TO TREATMENT\n"
    "I understand that no guarantee has been made as to the results of treatment.\n"
    "Financial Policy\n"
    "No refunds will be issued. Payment is not limited to the copay. No bill will be sent (no bill).\n"
    "Allergies: None or unknown\nMedications: No items\n"
)
LEAFLET = (
    "Patient Instructions\n"
    "Do not drive while taking this medicine. Call if you have no relief of pain.\n"
    "You should not lift anything heavy. No swimming for two weeks.\n"
)
TRIAGE = (
    "Northgate Medical Center Emergency Department\n"
    "Arrived 8:15 PM by private vehicle. Phone 602-555-0142.\n"
    "Chief Complaint: neck pain after a collision.\n"
    "Vital signs: BP 132/84, HR 88, RR 16, SpO2 98%.\n"
    "Patient is a 67 y ear old who denies use of tobacco products and\n"
    "denies loss of consciousness, headache or\nnausea.\n"
)
EXAM = (
    "Physical Exam:\n"
    "General: no acute distress, very pleasant, alert and oriented.\n"
    "Neck: no swelling, no deformity, no step-off; paraspinal tenderness at C6-7.\n"
    "Neuro: occasiona lly reports tingling. No sign ificant weakness.\n"
    "Extremities: No swelling, no deformity, no fracture.\n"
    "Assessment: cervical strain. Cyclobenzaprine 10 mg by mouth given at 9:40 PM.\n"
)
OTHER_VISIT = "Follow-up clinic note. Neck pain improving. BP 128/80."
PAGES = {(EX, 1): CONSENT, (EX, 2): LEAFLET, (EX, 3): TRIAGE, (EX, 4): EXAM}
CLINICAL = (3, 4)


def cite(*pages: int) -> str:
    return f"(Exhibit {EX} - p. {', '.join(map(str, pages))})"


def control() -> list[str]:
    """Each kept clinical page copied verbatim as its own cited paragraph."""
    return [f"{PAGES[(EX, p)].strip()} {cite(p)}" for p in CLINICAL]


def run(paras: list[str], pages: dict = PAGES) -> tuple[list[dict], list[tuple[str, str]]]:
    e = V.Entry(["03/04/2025\nNorthgate Medical Center | Emergency", *paras], "merged.md")
    v = V.VisitPages("v001", "2025-03-04", "Northgate Medical Center", dict(pages))
    r = V.check(e, v, {})
    return r.problems, r.missed


def mutate(old: str, new: str) -> list[str]:
    out = [p.replace(old, new) for p in control()]
    assert out != control(), old
    return out


# ---- the control and the mutations -------------------------------------------------
def test_control_a_verbatim_copy_of_every_clinical_page_holds_nothing():
    problems, missed = run(control())
    assert problems == [] and missed == []


@pytest.mark.parametrize(
    ("old", "new", "kind"),
    [
        ("no deformity, no fracture", "no deformity, fracture", "finding"),
        ("HR 88", "HR 86", "number"),
        ("Cyclobenzaprine 10 mg", "Cyclobenzaprine 15 mg", "number"),
    ],
)
def test_a_mutation_is_caught(old: str, new: str, kind: str):
    problems, _ = run(mutate(old, new))
    assert any(p["kind"] == kind for p in problems), problems


def test_a_dropped_negation_in_a_list_is_also_a_coverage_miss():
    _, missed = run(mutate("no deformity, no fracture", "no deformity, fracture"))
    assert ("negated", "negated fracture") in missed


def test_no_loss_of_consciousness_deleted_everywhere_is_a_coverage_miss():
    paras = mutate("denies loss of consciousness, headache or\nnausea", "denies headache or\nnausea")
    _, missed = run(paras)
    assert any("conscious" in label for _, label in missed), missed


def test_a_citation_moved_to_another_visits_page_is_caught():
    paras = control()
    paras[1] = paras[1].replace(cite(4), cite(9))
    problems, _ = run(paras)
    assert any(p["kind"] == "citation" and "9" in p["item"] for p in problems)


def test_a_number_on_an_uncited_kept_page_widens_and_one_on_no_kept_page_is_a_problem():
    """Lead, 12-04: a number, bare or labelled, printed on another kept page
    of the visit widens the citation by code; one on no kept page is a
    problem: a labelled value or a date the held class ``number``, a count
    ``bare_number`` (reported)."""
    pages = {**PAGES, (EX, 5): "Ice applied 3 times. Pain 7/10 at discharge."}
    problems, _ = run([*control(), f"Ice was applied 3 times. {cite(3)}"], pages)
    assert problems == []
    problems, _ = run([*control(), f"Pain was 7 at discharge. {cite(3)}"], pages)
    assert problems == []
    problems, _ = run([*control(), f"Ice was applied 4 times. {cite(3)}"], pages)
    assert [(p["kind"], p["item"]) for p in problems] == [("bare_number", "4")]
    problems, _ = run([*control(), f"Pain was 8/10 at discharge. {cite(3)}"], pages)
    assert any(p["kind"] == "number" for p in problems)


# ---- the number check's false holds (lead, 12-04): fused table columns --------------
FLOWSHEET = (
    "Therapeutic exercise 1597110 units 2\n"  # 15 minutes ran into the code column
    "Strength R/L 5/54/5 grip\n"  # a right/left pair ran together
    "Ibuprofen 600 mg given at 14:05.\n"
)


def test_a_fused_column_still_finds_a_count_minutes_and_a_strength_pair():
    pages = {**PAGES, (EX, 5): FLOWSHEET}
    para = f"Therapeutic exercise for 15 minutes, 2 units; strength 5/5 on the right and 4/5 on the left. {cite(5)}"
    problems, _ = run([*control(), para], pages)
    assert problems == []


def test_a_time_with_the_sentences_full_stop_is_found():
    pages = {**PAGES, (EX, 5): FLOWSHEET}
    problems, _ = run([*control(), f"Ibuprofen 600 mg was given at 14:05. {cite(5)}"], pages)
    assert problems == []


def test_a_held_value_is_never_found_in_a_fused_column():
    """A changed dose or vital digit still fails, though its digits sit inside a fused number."""
    pages = {**PAGES, (EX, 5): FLOWSHEET + "BP 151/92 HR 88\n"}
    problems, _ = run([*control(), f"Ibuprofen 60 mg was given. {cite(5)}"], pages)
    assert any(p["kind"] == "number" and p["item"] == "60" for p in problems)
    problems, _ = run([*control(), f"BP 151/99 and pulse 8. {cite(5)}"], pages)
    assert {p["item"] for p in problems if p["kind"] == "number"} >= {"151/99", "8"}


def test_a_bare_number_on_no_page_is_reported_never_held():
    problems, _ = run([*control(), f"Ice was applied 9 times. {cite(3)}"])
    assert [p["kind"] for p in problems] == ["bare_number"]
    assert "bare_number" not in V.DEFAULT_HOLD


# ---- class 1: coverage counts only clinical negations ------------------------------
def test_coverage_skips_consent_financial_leaflet_form_fields_and_instructions():
    assert R.clinical_negations(CONSENT) == []
    assert R.clinical_negations(LEAFLET) == []
    assert R.clinical_negations("Neck: no swelling.\nDo not lift anything heavy.") == [("swelling",)]


def test_a_care_heading_after_an_instruction_part_counts_again():
    text = "Discharge Instructions\nNo swelling expected.\nAssessment:\nNo fracture of the radius."
    assert R.clinical_negations(text) == [("fracture", "radiu")]


def test_a_generic_negated_object_is_no_coverage_item():
    assert R.clinical_negations("No items. No changes to report. No known drug allergies.") == [("drug", "allergie")]


# ---- class 2: coverage wording -------------------------------------------------------
def test_coverage_matches_on_the_objects_clinical_words():
    page = "Patient denies use of tobacco products."
    assert V.coverage(f"She denies tobacco products. {cite(3)}", [page]) == []
    assert V.coverage(f"She denies alcohol. {cite(3)}", [page]) == ["negated tobacco"]


def test_a_dangling_cue_carries_into_the_next_entry_sentence():
    assert R.negated_in(("headache",), "The patient denied the following:\nHeadache and neck pain.")


# ---- class 3: negation scope ---------------------------------------------------------
def test_a_state_word_ends_the_cues_run():
    assert R.negated_objects("No acute distress, very pleasant, alert and oriented.") == [("distress",)]
    assert R.fabrication([f"She was pleasant and alert. {cite(4)}"], PAGES) == []


def test_a_noun_list_stays_under_its_cue():
    assert R.negated_objects("Denies headache, neck pain or dizziness.") == [
        ("headache",),
        ("neck", "pain"),
        ("dizziness",),
    ]


def test_a_list_with_the_cue_repeated_reads_a_bare_item_as_affirmed():
    assert R.negated_objects("No swelling, no deformity, fracture.") == [("swelling",), ("deformity",)]


@pytest.mark.parametrize("text", ["Includes but not limited to fracture.", "DO NOT USE this line (no bill).",
                                  "No charge for the copy.", "Not applicable.", "Order No. 4471."])  # fmt: skip
def test_phrases_that_are_never_negations(text: str):
    assert N.spans(text, backward=False) == []


def test_a_backward_cue_negates_its_own_part_only():
    assert R.negated_objects("Headache: none, neck pain 6/10") == [("headache",)]
    assert R.negated_objects("Headache: none, neck pain 6/10", backward=False) == []


# ---- class 4: wrapped lines and OCR spaces -------------------------------------------
def test_wrapped_lines_join_so_a_cue_meets_its_list():
    got = R.sentences("Patient denies\nheadache, neck pain,\nnausea or vomiting.\nExam:\nNormal.")
    assert got[0] == "Patient denies headache, neck pain, nausea or vomiting."
    assert "Exam:" in got


def test_an_ocr_space_inside_a_word_matches_without_spaces():
    assert R.negated_in(("weakness",), "No sign ificant weak ness.")
    assert V.fabrication([f"No significant weakness. {cite(4)}"], PAGES) == []
    assert V.fabrication([f"Occasionally reports tingling. {cite(4)}"], PAGES) == []


# ---- class 5: number spelling --------------------------------------------------------
@pytest.mark.parametrize("entry", ["arrived at 20:15", "arrived at 2015 hrs", "arrived at 8:15 pm"])
def test_a_24_hour_and_a_12_hour_time_are_one_time(entry: str):
    pages = {(EX, 3): "Arrived 8:15 PM by private vehicle."}
    assert V.fabrication([f"The patient {entry}. {cite(3)}"], pages) == []
    assert V.fabrication([f"The patient arrived at 9:15 pm. {cite(3)}"], pages)


@pytest.mark.parametrize("page", ["tenderness at C67", "tenderness at C6 7", "tenderness at C6-C7"])
def test_a_spinal_level_in_any_spelling_is_one_level(page: str):
    assert V.fabrication([f"Tenderness at C6-7. {cite(1)}"], {(EX, 1): page}) == []
    assert V.fabrication([f"Tenderness at C5-6. {cite(1)}"], {(EX, 1): page})


def test_an_ocr_split_year_and_a_phone_number():
    pages = {(EX, 1): "A 67 y ear old. Fax (602) 555-0199."}
    assert V.fabrication([f"A 67-year-old. Fax 602-555-0100. {cite(1)}"], pages) == []
    assert R.number_keys("call 602.555.0142 or (602) 555 0142") == []


# ---- class 6: several citations in one bracket ---------------------------------------
def test_several_exhibits_in_one_bracket_are_read_as_several_citations():
    assert R.cites_of("Seen. (Exhibit 7 - p. 3; Exhibit 9 - p. 2, 4)") == {(7, 3), (9, 2), (9, 4)}
    pages = {(EX, 3): "BP 132/84.", (9, 2): "HR 88."}
    assert V.fabrication(["BP 132/84 and HR 88. (Exhibit 7 - p. 3; Exhibit 9 - p. 2)"], pages) == []
