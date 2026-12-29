"""`visit_check`'s rules flag no correct entry for three printed shapes ($0).

Ported from the old route's ``runners/tasks/tests/test_visit_check_false_flags.py`` onto the pack's copy (``pagecheck``), bodies unchanged.

A walk of a held redo found most flags false, in three classes: a pain score
printed with a space inside it ("6 /10"), a negation shared across a list
whose last item follows ", and" or ", or", and wording inside a diagnosis
code's description or a printed instruction read as a finding. Every name
and value here is invented.
"""

from __future__ import annotations

from packs.law_ca.chronology.facts import check as FC
from packs.law_ca.chronology.facts.rows import Row
from packs.law_ca.tests.pagecheck_names import N, R

PAGE = ("a.pdf", 1)
CITE = "(FILE: a.pdf, p. 1)"


def flags(entry: str, page: str) -> list[tuple[str, str]]:
    return [(p["kind"], p["item"]) for p in R.fabrication([f"{entry} {CITE}"], {PAGE: page})]


# ---- 1. a number's spelling: spaces around "/" and a pain score "6 of 10" ----------------
def test_a_pain_score_with_a_space_inside_is_on_the_page() -> None:
    for printed in ("Pain 6 /10 at triage.", "Pain 6/ 10 at triage.", "Pain 6 / 10 at triage."):
        assert flags("Neck pain was 6/10.", printed) == [], printed
    assert flags("Neck pain was 6 / 10.", "Pain 6/10 at triage.") == [], "the entry's spacing too"
    assert flags("BP was 128/84.", "BP 128 / 84") == []


def test_a_pain_score_out_of_ten_in_words_is_the_same_value() -> None:
    assert flags("Neck pain was 6/10.", "Pain rated 6 of 10.") == []
    assert flags("Neck pain was 6/10.", "Pain rated 6 out of 10.") == []
    assert flags("Neck pain was 6 out of 10.", "Pain 6/10.") == []


def test_a_changed_value_is_still_flagged() -> None:
    assert ("number", "7/10") in flags("Neck pain was 7/10.", "Pain 6 /10 at triage.")
    assert ("number", "7/10") in flags("Neck pain was 7/10.", "Pain rated 6 of 10.")
    assert flags("He had 6 of 10 sessions.", "Attended 6 of 12 sessions.") != [], "only a score out of 10"
    assert R.number_keys("6 of 12") == ["12", "6"]


def test_a_pain_score_off_its_page_widens_to_the_page_printing_it() -> None:
    pages = {PAGE: "Pain 6 /10 at triage.", ("a.pdf", 2): "Pain 8 of 10 at discharge."}
    got = R.fabrication([f"Pain was 8/10. {CITE}"], pages)
    assert [(p["kind"], p["widen_to"]) for p in got] == [("number", [("a.pdf", 2)])]


def test_a_date_in_another_spelling_is_the_same_date() -> None:
    """Dates compare as dates, in every spelling the cut reads (``visits.signals``)."""
    printed = ("Seen 09/05/2024.", "Seen Sep 5, 2024.", "Seen September 5 2024.", "Seen 9/5/24.",
               "Seen Sep 5,2024.", "Seen 05-Sep-2024.", "Seen 5-SEP-24.", "Seen 05Sep2024.",
               "Seen 2024-09-05T10:15.", "Seen 05-Sep-202410:15 AM.", "Seen 9/ 5/ 2024.")  # fmt: skip
    for page in printed:
        for entry in ("Seen on 9/5/2024.", "Seen on September 5, 2024."):
            assert flags(entry, page) == [], (entry, page)
    assert ("number", "9/6/2024") in flags("Seen on 9/6/2024.", "Seen 05-Sep-2024.")
    assert ("number", "9/6/2024") in flags("Seen on 9/6/2024.", "Seen Sep 5,2024.")


def test_numbers_joined_by_a_bare_comma_are_each_on_the_page() -> None:
    """ "68,21" (a table's columns, no space) is two values; "1,234" is still one."""
    for entry in ("Heart rate 68.", "Respiratory rate 21."):
        assert flags(entry, "Vitals 128/68,68,21,98.6") == [], entry
    assert R.key_pool("Count 1,234 and 12,345,678") == {"1234", "12345678"}
    assert ("number", "67") in flags("Heart rate 67.", "Vitals 68,21")


def test_a_signed_scale_value_is_the_same_magnitude_on_the_page() -> None:
    for page in ("Pain change of -3/10.", "Pain 7/10 -> 4/10 (-3/10).", "Pain change: +3/10", "Pain change - 3 /10"):
        assert flags("Pain improved by 3/10.", page) == [], page
    assert ("number", "3/10") in flags("Pain improved by 3/10.", "Pain change of -4/10.")


def test_facts_check_keeps_its_own_spellings() -> None:
    """The page check's looser score spelling stays out of facts_check: a held job's written
    entries keep their verdicts (``test_visit_facts_check_pinned``)."""
    row = Row("p", "complaint", "Neck pain 6/10", False)
    assert FC.missing_rows([row], "Neck pain was 6/10.") == []
    assert FC.missing_rows([row], "Neck pain was 6 /10.") == [row]
    assert FC.missing_rows([row], "Neck pain was rated 6 out of 10.") == [row]


# ---- 2. one negation across a list covers every item --------------------------------------
def test_a_negation_covers_a_last_item_after_and_or_or() -> None:
    for printed in ("Negative for redness, swelling, and itching.", "No fever, chills, or itching."):
        assert R.negated_in(("itching",), printed), printed
        assert N.negated_text(printed).count("itching") == 1
    assert flags("No itching.", "Eyes: negative for redness, swelling, and itching.") == []


def test_a_label_or_heading_names_the_negated_findings_place() -> None:
    assert flags("No eye itching.", "Eyes: Negative for redness and itching.") == []
    assert flags("No eye itching.", "EYES:\nNegative for redness and itching.") == []
    assert flags("No eye itching.", "Eyes: itching present. Skin: no redness.") != [], "itching is not negated"
    assert flags("No eye itching.", "Skin: negative for itching.") != [], "another place's label"
    assert flags("No eye itching.", "Negative for itching. Eye exam was performed today.") != [], "no heading"
    assert flags("No eye redness.", "Eye redness: no swelling.") != [], "a label alone negates nothing"


def test_a_list_negation_still_ends_at_a_state_or_a_clause() -> None:
    assert not R.negated_in(("alert",), "No distress, and alert.")
    assert not R.negated_in(("swelling",), "No fever; swelling of the knee.")


# ---- 3. a code's description and a printed instruction are no findings -----------------
def test_a_code_description_is_no_finding() -> None:
    page = "Diagnoses: S16.1XXA Strain of muscle of neck without fracture, initial encounter."
    assert flags("Diagnosis: neck strain, initial encounter (S16.1XXA).", page) == []
    entry = "Diagnosed with neck strain; S16.1XXA strain of neck without dislocation, subsequent encounter."
    assert ("negation", "dislocation") not in flags(entry, "Neck strain. No fracture.")


def test_a_code_description_is_known_by_its_phrase_or_its_coded_letter() -> None:
    assert flags("Seen for the initial encounter.", "Neck strain without fracture, initial encounter.") == []
    assert flags("He had chills.", "Temp T98.6F, no chills.") == [("finding", "chill")], "a temperature is no code"
    assert N.CODE.search("S62.101A") and N.CODE.search("ICD-10 M54.5") and not N.CODE.search("T98.6F")
    page = "Diagnosis: concussion without loss of consciousness, initial encounter."
    assert not [x for x in R.coverage("Concussion.", [page]) if x.startswith("negated")], "coverage skips it too"


def test_a_printed_instruction_is_no_finding() -> None:
    page = "Plan: antibiotics prescribed.\nDo not stop the antibiotic early. Never skip an antibiotic dose."
    assert flags("He was prescribed an antibiotic.", page) == []
    assert flags("He was prescribed an antibiotic.", "Please do not stop the antibiotic early.") == []
    assert ("finding", "antibiotic") in flags("He was prescribed an antibiotic.", "No antibiotic was given."), "control"


def test_a_clinical_sentence_beside_a_code_is_still_read() -> None:
    page = "Assessment: no fracture. Plan: follow up."
    assert ("finding", "fracture") in flags("A fracture was found.", page)
    assert flags("No fracture.", "Fracture of the left wrist (S62.101A), initial encounter.") != []
