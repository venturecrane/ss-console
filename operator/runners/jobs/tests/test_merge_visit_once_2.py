"""A visit stated once, second pass (chron-visit-once-2): the rules that make
a drop safe beyond whole-page copies, and the falsifier that holds them.
Every name, page, value and record line here is invented.

Zero lost facts is the contract: every critic input below is proven KEPT;
the positives prove the collapse still states a reprinted visit once. The
bug-review cases (2026-12-02, items 1 to 6) each fail on b62cabcaa.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobs.medchron.update import values as V
from jobs.stages import merge as merge_stage, merge_collapse as MC, merge_falsify as mf
from test_merge_restates import (  # noqa: F401 - hd is a pytest fixture
    C,
    DX,
    E1,
    E2,
    ED_PAGE,
    OTHER,
    _assert_falsifier_passes,
    _cites_of,
    _cluster,
    _count,
    _merge,
    _pages,
    _pair,
    _sentences,
    hd,
)
from test_compose_stages import firm_headings  # noqa: F401 - pytest fixture

P5 = "(Exhibit 1 - p. 5)"
P30 = "(Exhibit 2 - p. 30)"
VITALS = "Triage vitals at 0915: BP 142/88, HR 96, RR 18, Temp 98.6 F, SpO2 98% RA."
MEDS1 = "Medications: ibuprofen, cyclobenzaprine."
MEDS2 = "Medications: ibuprofen, cyclobenzaprine, lidocaine patch."


def _block_pages(one: str, two: str) -> dict[int, list[str]]:
    """Exhibit 1 page 5 and Exhibit 2 page 30 carry the same record block
    inside otherwise different pages (an ED note and a later summary)."""
    before = "Chief complaint neck pain after a rear end collision on the freeway earlier today."
    after = "Nurse assessment complete, patient resting comfortably in bed with the rails raised."
    return _pages(
        {1: 10, 2: 40},
        {
            (1, 5): f"Example Hospital ED nursing note. Arrived by private car. {before} {one} {after} Signed RN.",
            (2, 30): f"Records summary, Example Imaging Center. Prior visit follows. {before} {two} {after} End.",
        },
    )


def _two(a: str, ca: str, b: str, cb: str, h: str = C) -> str:
    return _cluster([[(h, f"{a} {ca}")], [(h, f"{b} {cb}")]])


# ---- positives ------------------------------------------------------------------------
def test_denies_and_denied_state_one_fact_once(hd: mf.Headings) -> None:
    """The equivalence table: "denied" reads as "denies"; a negated sentence
    drops only onto one equal to it after the table."""
    src = _two("Denies LOC.", E1, "Denied LOC.", E2)
    entry = _merge(src, hd, _pages({1: 60, 2: 820}))
    assert _count(entry, hd, "Denies LOC.") + _count(entry, hd, "Denied LOC.") == 1, entry
    _assert_falsifier_passes(src, entry, hd)


def test_a_matched_block_states_a_plain_sentence_once(hd: mf.Headings) -> None:
    """The pages differ as wholes; one block reads the same on both. A
    sentence with no dose, vital, lab or action, differing from the other
    only by function words, is stated once, citing both."""
    a, b = "Patient seen in the ED for the neck pain.", "Patient seen in ED for neck pain."
    src = _two(a, P5, b, P30)
    entry = _merge(src, hd, _block_pages(a, b))
    assert _count(entry, hd, b) == 0 and _count(entry, hd, a) == 1, entry
    assert _cites_of(entry, hd, a) >= {P5, P30}
    _assert_falsifier_passes(src, entry, hd)


def test_a_vitals_block_reprinted_in_two_exhibits_is_kept_twice(hd: mf.Headings) -> None:
    """Second review, item 1: a matched block never lifts the clinical-values
    rule. A vital drops only between whole-page copies."""
    src = _two(VITALS, P5, VITALS, P30)
    entry = _merge(src, hd, _block_pages(VITALS, VITALS))
    assert _count(entry, hd, VITALS) == 2, entry
    _assert_falsifier_passes(src, entry, hd)


def test_a_med_list_one_exhibit_extends_stays_whole_twice(hd: mf.Headings) -> None:
    """Second review, item 2: no list is split; a list drops only onto an
    identical list."""
    src = _two(MEDS1, P5, MEDS2, P30)
    entry = _merge(src, hd, _block_pages(MEDS1, MEDS2))
    assert _sentences(entry, hd) == [(mf.norm_text(MEDS1), {P5}), (mf.norm_text(MEDS2), {P30})], entry
    _assert_falsifier_passes(src, entry, hd)


def test_an_identical_list_in_two_copies_is_stated_once(hd: mf.Headings) -> None:
    src, pages = _pair(MEDS2, MEDS2, identical=True)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, MEDS2) == 1 and _cites_of(entry, hd, MEDS2) >= {E1, E2}, entry
    _assert_falsifier_passes(src, entry, hd)


# ---- second review (34ef6e84b): removed, not guarded ------------------------------------
def _flow(time: str) -> str:
    return (
        f"Vital signs flowsheet. Time {time} recorded by nursing staff on the surgical unit per protocol for "
        "routine monitoring every four hours as ordered. BP 130/85 HR 88 RR 16 Temp 98.4 SpO2 97% room air. "
        "Patient resting in bed, call light within reach, family at bedside, no acute distress at this time."
    )


def _mar(time: str) -> str:
    return (
        f"Medication administration record. Scheduled time {time} entered by the charge nurse for the patient "
        "per the order set for acute pain control after trauma. Morphine 4 mg IV push administered slowly over "
        "two minutes, patient tolerated well, reassessed for pain relief and sedation level per unit policy."
    )


def test_r2_1_one_flowsheet_block_at_two_times_is_two_readings(hd: mf.Headings) -> None:
    v = "Vitals: BP 130/85, HR 88, RR 16, Temp 98.4, SpO2 97%."
    pages = _pages({1: 10, 2: 40}, {(1, 5): _flow("08:00"), (2, 30): _flow("14:00")})
    src = _two(v, P5, v, P30, OTHER)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, v) == 2, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize("dose", ["Patient received morphine 4 mg IV.", "Morphine 4 mg IV given.", "Morphine 4 mg IV."])
def test_r2_1_one_mar_block_at_two_times_is_two_doses(dose: str, hd: mf.Headings) -> None:
    pages = _pages({1: 10, 2: 40}, {(1, 5): _mar("0800"), (2, 30): _mar("1400")})
    src = _two(dose, P5, dose, P30, OTHER)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, dose) == 2, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "a,b,h",
    [
        (
            "Discharge medications: lisinopril 10 mg, Norco 5/325, one tab q6h.",
            "Discharge medications: lisinopril 10 mg, Norco 5/325.",
            OTHER,
        ),
        ("Diagnoses: cervical strain, fracture, left distal radius.", "Diagnoses: cervical strain, fracture.", DX),
    ],
)
def test_r2_2_a_list_never_loses_a_dose_or_a_side_to_a_split(a: str, b: str, h: str, hd: mf.Headings) -> None:
    """Overlapping pages of one exhibit: the longer list stays whole, so no
    dose ("one tab q6h") or side ("left distal radius") stands alone."""
    src = _two(a, "(Exhibit 1 - p. 5-6)", b, "(Exhibit 1 - p. 5)", h)
    entry = _merge(src, hd, _pages({1: 10}))
    assert _count(entry, hd, a) == 1, entry
    assert "one tab q6h." not in entry.replace(a, "") and "left distal radius." not in entry.replace(a, ""), entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize("identical", [False, True])
def test_r2_3_with_never_drops_onto_without(identical: bool, hd: mf.Headings) -> None:
    a, b = "Neck pain w/ radiation to left arm.", "Neck pain w/o radiation to left arm."
    src, pages = _pair(a, b, identical=identical)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "a,b",
    [
        ("R/o fracture of the left wrist.", "Fracture of the left wrist."),
        ("S/p fracture of the left wrist.", "Fracture of the left wrist."),
        ("H/o fracture of the left wrist.", "Fracture of the left wrist."),
        ("Neck pain w/out radiation.", "Neck pain radiation."),
    ],
)
def test_r2_3_slash_abbreviations_are_one_word_each(a: str, b: str, hd: mf.Headings) -> None:
    from jobs.stages import merge_lost as ML, merge_words as W

    assert "w" not in W.WORD.findall("w/o w/ w/out") and "o" not in ML._W.findall("w/o r/o")
    src, pages = _pair(a, b, identical=True)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


def test_r2_3_seconds_are_read() -> None:
    assert V.fact_numbers("08:00:15") != V.fact_numbers("08:00:45")
    assert V.fact_numbers("08:00:15") != V.fact_numbers("08:00")
    assert V.fact_numbers("08:00:15") == {"t24 08:00:15"}


# ---- critic inputs: every one KEPT -------------------------------------------------------
def test_a_dose_given_at_two_times_on_two_pages_is_kept_twice(hd: mf.Headings) -> None:
    """The same "Morphine 4 mg IV given" line on pages 12 and 13 of one MAR,
    at 0800 and at 1200: two doses."""
    dose = "Morphine 4 mg IV given."
    pages = _pages(
        {1: 20},
        {
            (1, 12): "Medication administration record. 0800 Morphine 4 mg IV given for pain. Initials JK.",
            (1, 13): "Medication administration record. 1200 Morphine 4 mg IV given for pain. Initials JK.",
        },
    )
    src = _two(dose, "(Exhibit 1 - p. 12)", dose, "(Exhibit 1 - p. 13)", OTHER)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, dose) == 2, entry
    _assert_falsifier_passes(src, entry, hd)


def test_triage_and_discharge_vitals_differing_in_one_value_stay_whole(hd: mf.Headings) -> None:
    triage = "Vitals: BP 142/88, HR 96, RR 18."
    discharge = "Vitals: BP 142/88, HR 80, RR 18."
    src = _two(triage, P5, discharge, P30)
    entry = _merge(src, hd, _block_pages(triage, discharge))
    assert _count(entry, hd, triage) == 1 and _count(entry, hd, discharge) == 1, entry
    assert _cites_of(entry, hd, triage) == {P5} and _cites_of(entry, hd, discharge) == {P30}
    _assert_falsifier_passes(src, entry, hd)


def test_two_med_lists_with_different_doses_share_no_item(hd: mf.Headings) -> None:
    a = "Medications: metoprolol 25 mg, 1 tablet, twice daily; lisinopril 10 mg, 1 tablet, daily."
    b = "Medications: metoprolol 50 mg, 1 tablet, twice daily."
    src = _two(a, P5, b, P30)
    entry = _merge(src, hd, _block_pages(a, b))
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "admit,discharge",
    [
        ("Admission medications: aspirin, atorvastatin, warfarin.", "Discharge medications: aspirin, atorvastatin."),
        ("Medications: aspirin, atorvastatin, warfarin.", "Medications: aspirin, atorvastatin."),
    ],
)
def test_an_admission_list_and_a_shorter_discharge_list_stay_whole(admit: str, discharge: str, hd) -> None:
    src = _two(admit, "(Exhibit 1 - p. 3)", discharge, "(Exhibit 1 - p. 9)")
    entry = _merge(src, hd, _pages({1: 12}))
    assert _count(entry, hd, admit) == 1 and _count(entry, hd, discharge) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "a,b",
    [
        ("Discussed with PT.", "Discussed with patient."),
        ("Patient taking ibuprofen without food.", "Patient not taking ibuprofen without food."),
        ("No fever, cough productive of yellow sputum.", "No fever."),
        ("Lumbar strain, cervical strain, concussion.", "Lumbar strain."),
    ],
)
@pytest.mark.parametrize("identical", [False, True])
def test_critic_pairs_are_kept(a: str, b: str, identical: bool, hd: mf.Headings) -> None:
    src, pages = _pair(a, b, identical=identical, heading=DX)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "text", ["ROS negative except nausea, vomiting.", "No fever, cough productive of yellow sputum."]
)
def test_a_list_with_an_exception_or_a_negation_is_never_split(text: str) -> None:
    from jobs.stages import merge_items as MI, merge_lost as ML

    assert MI.parse(text) is None
    assert ML.Unit.of(text, ()).items is None


@pytest.mark.parametrize(
    "a,b",
    [
        ("Reading noted 2015.", "Reading noted 20:15."),
        ("Reading noted 1200 mL.", "Reading noted 12:00."),
        ("Pain 3/10.", "Seen 3/10."),
        ("Reading noted 8:00.", "Reading noted at 2000."),
    ],
)
def test_number_formats_that_differ_in_meaning_are_kept(a: str, b: str, hd: mf.Headings) -> None:
    assert V.fact_numbers(a) != V.fact_numbers(b) or a.split()[0] != b.split()[0]
    for identical in (False, True):
        src, pages = _pair(a, b, identical=identical)
        entry = _merge(src, hd, pages)
        assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry


def test_clock_forms_normalise_without_guessing_am_or_pm() -> None:
    assert V.fact_numbers("at 0800") == V.fact_numbers("08:00") == {"t24 08:00"}
    assert V.fact_numbers("8:00") != V.fact_numbers("at 2000")
    assert V.fact_numbers("2015") == {"2015"} and V.fact_numbers("at 2015") == {"t24 20:15"}
    assert V.fact_numbers("1200 mL") != V.fact_numbers("12:00")


# ---- bug review 2026-12-02 -----------------------------------------------------------------
def test_1_yields_to_is_whole_word_never_a_substring(hd: mf.Headings) -> None:
    """ "No fracture." is no part of "No fractures seen.": both stay, and the
    stage passes (b62cabcaa credited the drop, then refused the job)."""
    assert not mf.yields_to(mf.norm_text("No fracture."), mf.norm_text("No fractures seen."))
    src = _cluster([[(DX, "No fracture. (Exhibit 1 - p. 4)")], [(DX, "No fractures seen. (Exhibit 1 - p. 4)")]])
    entry = _merge(src, hd, None)
    assert _count(entry, hd, "No fracture.") == 1 and _count(entry, hd, "No fractures seen.") == 1, entry
    _assert_falsifier_passes(src, entry, hd)


def test_2_a_moved_citation_never_covers_a_sentence_it_never_stated(hd: mf.Headings) -> None:
    a = "Pain in neck. Pain in back. Headache reported. (Exhibit 1 - p. 4)"
    src = _two(a, "", "Pain in back.", "(Exhibit 2 - p. 6)")
    entry = _merge(src, hd, _pages({1: 10, 2: 10}))
    assert "(Exhibit 2 - p. 6)" not in _cites_of(entry, hd, "Pain in neck."), entry
    assert "(Exhibit 2 - p. 6)" not in _cites_of(entry, hd, "Headache reported."), entry
    _assert_falsifier_passes(src, entry, hd)


def test_2_the_falsifier_fails_an_over_claimed_citation(hd: mf.Headings) -> None:
    from jobs.stages import merge_lost as ML

    head = "03/14/2026\nExample Hospital | Patient Complaints & Limitations\n\n"
    before = head + "Pain in neck. Pain in back. (Exhibit 1 - p. 4)\n\nPain in back. (Exhibit 2 - p. 6)\n"
    bad = head + "Pain in neck. Pain in back. (Exhibit 1 - p. 4) (Exhibit 2 - p. 6)\n"
    good = head + "Pain in neck. Pain in back. (Exhibit 2 - p. 6) (Exhibit 1 - p. 4)\n"
    assert ML.overclaimed(ML.block_units(before, hd), ML.block_units(bad, hd))
    del good  # the code places a moved citation right after its survivor, never at the paragraph end


@pytest.mark.parametrize("event", ["Ondansetron administered for nausea.", "Patient ambulated in hallway."])
def test_3_an_event_on_two_pages_of_one_file_is_two_events(event: str, hd: mf.Headings) -> None:
    src = _two(event, "(Exhibit 1 - p. 4)", event, "(Exhibit 1 - p. 16)", OTHER)
    entry = _merge(src, hd, _pages({1: 20}))
    assert _count(entry, hd, event) == 2, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "b,a",
    [
        ("No fever, chills.", "No fever; reports chills today."),
        ("Denies neck pain, headache.", "Denies neck pain, reports headache."),
    ],
)
@pytest.mark.parametrize("identical", [False, True])
def test_4_a_negated_sentence_drops_only_onto_its_equal(b: str, a: str, identical: bool, hd: mf.Headings) -> None:
    src, pages = _pair(a, b, identical=identical)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, b) == 1 and _count(entry, hd, a) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize(
    "a,b",
    [
        ("Patient reports neck pain and low back pain after the collision.", "Patient reports low back pain."),
        ("History of fracture of the left wrist.", "Fracture of the left wrist."),
        ("Findings suggestive of fracture of the left wrist.", "Fracture of the left wrist."),
        ("Neck pain since the collision.", "Neck pain."),
    ],
)
@pytest.mark.parametrize("identical", [False, True])
def test_5_a_hedge_or_time_word_on_one_side_keeps_both(a: str, b: str, identical: bool, hd: mf.Headings) -> None:
    """Item 5: "after", "history of", "suggestive", "since" change the fact.
    The first pair was a drop in the answer key (tests 7 to 9), now kept."""
    src, pages = _pair(a, b, identical=identical)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


def test_6_a_pass_that_did_not_run_leaves_no_part(tmp_path: Path) -> None:
    MC.record(tmp_path, "merge", 2, "one two three four", "one two")
    MC.record(tmp_path, "assemble", 1, "a b c", "a b")
    MC.record(tmp_path, "merge", None)
    rec = json.loads((tmp_path / "collapse.json").read_text())
    assert set(rec["parts"]) == {"assemble"} and rec["drops"] == 1 and rec["words_before"] == 3
    MC.record(tmp_path, "assemble", None)
    assert not (tmp_path / "collapse.json").exists()


def test_6_words_before_is_the_pass_input_after_exact_duplicates(hd: mf.Headings) -> None:
    """The merge pass's input is the entry with exact duplicates gone: an
    identical paragraph twice counts once."""
    para = "Neck pain after the collision."
    src = _cluster([[(C, f"{para} {E1}")], [(C, f"{para} {E1}")], [(C, f"Headache reported. {E2}")]])
    _, code, _, col = merge_stage.merge_all_detail(src, hd, MC.page_sigs(_pages({1: 60, 2: 820})))
    assert col.plains[1].count("collision") == 1, col.plains[1]
    assert col.plains[1] == code[1], "nothing restates: the pass changed nothing"


# ---- no repeats: byte-identical ------------------------------------------------------------
def test_an_entry_with_no_repeats_is_byte_identical(hd: mf.Headings) -> None:
    src = _cluster(
        [
            [(C, f"Neck pain after the collision. {E1}"), (DX, f"Cervical strain. {E1}")],
            [(C, f"Headache since the fall. {E2}"), (OTHER, f"Ibuprofen 600 mg given. {E2}")],
        ]
    )
    pages = _pages({1: 60, 2: 820}, {(1, 42): ED_PAGE, (2, 819): ED_PAGE})
    text, _, col = merge_stage.merge_detail(mf.parse_clusters(src)[0], hd, sigs=MC.page_sigs(pages))
    assert text == col.plain and not col.drops
    out, c1 = merge_stage.collapse_single(text, "2026-03-14", "example hospital", hd, MC.page_sigs(pages))
    assert out == text and not c1.drops
    texts, rep, undone = merge_stage.final_pass(
        [merge_stage.Final(mf.parse_clusters(src)[0]["fragments"], text, text)], hd
    )
    assert texts == [text] and rep == [] and undone == 0
