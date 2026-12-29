"""The fact list's entry checks (``facts.check``), at $0.

Ported unchanged from the old route's ``runners/tasks/tests/test_visit_facts_check.py``.

Every name, word and number here is invented.
"""

from __future__ import annotations

from packs.law_ca.chronology.facts import check as FC
from packs.law_ca.chronology.facts.rows import Row

HEAD = "03/04/2025\nNorthgate Medical Center | Emergency visit"
ROWS = [
    Row("r1", "complaint", "Neck pain after a rear-end collision", False),
    Row("r2", "vital", "BP 124/88, HR 92", False),
    Row("r3", "exam", "Loss of consciousness", True),
    Row("r4", "medication", "Cyclobenzaprine 10 mg by mouth", False),
    Row("r5", "plan", "Follow up with the clinic in 3 days", False),
    Row("r6", "result", "CT of the C6-7 level without acute fracture", False),
]
ENTRY = (
    f"{HEAD}\n\n"
    "Seen for neck pain after a rear-end collision. BP 124/88 and HR 92. He denied loss of consciousness. "
    "(Exhibit 1 - p. 2-3)\n\n"
    "Cyclobenzaprine 10 mg was given by mouth. CT at C6-C7 showed no acute fracture. "
    "Follow up with the clinic in three days. (FILE: ed a.pdf, p. 14)"
)


def ids(rows: list[Row]) -> list[str]:
    return [r.id for r in rows]


# ---- missing_rows -------------------------------------------------------------------
def test_the_control_entry_states_every_row() -> None:
    assert FC.missing_rows(ROWS, ENTRY) == []


def test_a_changed_number_or_a_dropped_fact_is_missing() -> None:
    assert ids(FC.missing_rows(ROWS, ENTRY.replace("124/88", "134/88"))) == ["r2"]
    assert ids(FC.missing_rows(ROWS, ENTRY.replace("Cyclobenzaprine 10 mg was given by mouth. ", ""))) == ["r4"]


def test_a_negated_row_needs_a_negation_cue_in_its_sentence() -> None:
    assert ids(FC.missing_rows(ROWS, ENTRY.replace("He denied loss", "He reported loss"))) == ["r3"]


def test_half_the_content_words_must_share_one_sentence() -> None:
    split = ENTRY.replace("Seen for neck pain after a rear-end collision.", "Seen for neck pain. Collision noted.")
    row = [Row("x", "complaint", "Neck pain radiating shoulder after rear-end collision", False)]
    assert ids(FC.missing_rows(row, split)) == ["x"], "2 of 6 words in any one sentence"
    assert FC.missing_rows(row, ENTRY) == [], "control: 4 of 6 in one sentence"


def test_the_concept_in_one_sentence_states_a_wordy_row() -> None:
    row = [Row("x", "exam", "Paraspinal muscle spasm with guarding and reduced rotation noted", False, concept="spasm")]
    entry = "Exam found spasm of the neck."
    assert FC.missing_rows(row, entry) == []
    assert ids(FC.missing_rows([Row("x", "exam", row[0].fact, False)], entry)) == ["x"], "control: no concept"


def test_a_value_must_share_the_sentence_that_states_the_row() -> None:
    row = [Row("x", "medication", "Zentrafan by mouth", False, concept="zentrafan", value="10 mg")]
    assert FC.missing_rows(row, "Zentrafan 10 mg by mouth was given.") == []
    assert ids(FC.missing_rows(row, "Zentrafan by mouth was given. A dose of 10 mg is listed.")) == ["x"]


def test_a_dropped_or_swapped_side_or_degree_word_makes_the_row_missing() -> None:
    row = [Row("x", "exam", "Severe tenderness of the left trapezius", False)]
    good = "Exam showed severe tenderness of the left trapezius."
    assert FC.missing_rows(row, good) == [], "control: all present"
    assert ids(FC.missing_rows(row, good.replace("severe ", ""))) == ["x"], "severe dropped"
    assert ids(FC.missing_rows(row, good.replace("left", "right"))) == ["x"], "left swapped for right"
    assert ids(FC.missing_rows(row, good.replace("the left ", "the "))) == ["x"], "left absent"
    assert ids(FC.missing_rows(row, "Severe tenderness noted. The left trapezius was examined.")) == ["x"], (
        "both words, but not in one sentence"
    )


def test_a_filled_site_must_be_stated_in_the_same_sentence() -> None:
    row = [Row("x", "exam", "Spasm and tenderness on palpation", False, site="lumbar spine")]
    assert FC.missing_rows(row, "Exam found spasm and tenderness of the lumbar spines on palpation.") == []
    assert ids(FC.missing_rows(row, "Exam found spasm and tenderness on palpation.")) == ["x"], "site dropped"
    lumbar_only = "Exam found spasm and tenderness of the lumbar region on palpation."
    assert ids(FC.missing_rows(row, lumbar_only)) == ["x"], "one site word of two"
    assert ids(FC.missing_rows(row, "Exam found spasm and tenderness of the cervical spine on palpation.")) == ["x"], (
        "half the site"
    )
    assert ids(FC.missing_rows(row, "Exam found spasm and tenderness on palpation. Lumbar spine films ordered.")) == [
        "x"
    ], "site in another sentence"
    plain = [Row("y", "exam", row[0].fact, False)]
    assert FC.missing_rows(plain, "Exam found spasm and tenderness on palpation.") == [], "empty site: no requirement"


# ---- stray_numbers ------------------------------------------------------------------
def test_the_control_has_no_stray_number_and_citations_and_header_are_ignored() -> None:
    assert FC.stray_numbers(ROWS, ENTRY, [HEAD]) == []


def test_an_invented_number_and_a_duration_in_words_are_stray() -> None:
    assert FC.stray_numbers(ROWS, ENTRY.replace("HR 92", "HR 92, SpO2 97%"), [HEAD]) == ["2", "97"]
    assert FC.stray_numbers(ROWS, ENTRY.replace("three days", "two weeks"), [HEAD]) == ["2"]


def test_a_header_date_counts_unless_ignored() -> None:
    assert FC.stray_numbers(ROWS, ENTRY) == ["3/4/2025"]


# ---- repeats ------------------------------------------------------------------------
def test_the_control_has_no_repeat() -> None:
    assert FC.repeats(ENTRY, [HEAD]) == 0


def test_a_repeated_vital_or_five_word_run_counts_once_per_paragraph() -> None:
    again = ENTRY + "\n\nRecheck BP 124/88 later. (Exhibit 1 - p. 4)"
    assert FC.repeats(again, [HEAD]) == 1
    run = ENTRY + "\n\nShe was told to follow up with the clinic soon."
    assert FC.repeats(run, [HEAD]) == 1


def test_dates_short_numbers_and_citation_pages_never_repeat() -> None:
    entry = f"{HEAD}\n\nPain 7 on 03/04/2025. (Exhibit 1 - p. 120)\n\nPain 6 on 03/04/2025. (Exhibit 1 - p. 120)"
    assert FC.repeats(entry, [HEAD]) == 0


# ---- words and ceiling ----------------------------------------------------------------
def test_words_leave_out_citations_and_the_header_and_ceiling_rounds_up() -> None:
    entry = f"{HEAD}\n\nNeck pain was noted today. (Exhibit 1 - p. 2)\n\nNo fracture. (FILE: ed a.pdf, p. 3)"
    assert FC.words(entry) == 7
    assert FC.ceiling(ROWS) == 57 and FC.ceiling(ROWS[:1]) == 10 and FC.ceiling([], 9.5) == 0


# ---- review fixes: polarity and anchored numbers -----------------------------------------
def test_a_positive_row_is_not_stated_by_a_sentence_that_negates_it() -> None:
    row = [Row("x", "exam", "tenderness lumbar spine", False, concept="tenderness", site="lumbar spine")]
    assert ids(FC.missing_rows(row, "No tenderness of the lumbar spine.")) == ["x"]
    assert FC.missing_rows(row, "Tenderness of the lumbar spine; no tenderness of the knee.") == [], "control"
    own = [Row("y", "result", "CT of the head without acute bleed", False)]
    assert FC.missing_rows(own, "CT of the head showed no acute bleed.") == [], "the row's own wording negates"


def test_a_negated_row_needs_its_key_words_inside_the_negation() -> None:
    row = [Row("x", "exam", "no tenderness lumbar spine", True, concept="tenderness", site="lumbar spine")]
    assert FC.missing_rows(row, "No tenderness of the lumbar spine.") == [], "control"
    assert ids(FC.missing_rows(row, "Tenderness of the lumbar spine, no tenderness of the knee.")) == ["x"]


def test_a_rows_numbers_must_share_a_sentence_with_its_own_words() -> None:
    rows = [Row("n", "complaint", "neck pain 8/10", False), Row("b", "complaint", "back pain 3/10", False)]
    assert ids(FC.missing_rows(rows, "Neck pain 3/10. Back pain 8/10.")) == ["n", "b"]
    assert FC.missing_rows(rows, "Neck pain 8/10. Back pain 3/10.") == [], "control"
    keyed = [Row("k", "complaint", "rated 8/10", False, concept="neck pain")]
    assert ids(FC.missing_rows(keyed, "Neck pain was rated. Back pain was rated 8/10.")) == ["k"], "concept anchors"


# verdict: how an entry carries a row the strict check refuses.
NECK = Row("n", "complaint", "Neck pain 8/10", False)
BACK = Row("b", "complaint", "Back pain 3/10", False)
LUMBAR = Row("t", "exam", "Tenderness of the lumbar spine", False)
NO_LUMBAR = Row("u", "exam", "No tenderness of the lumbar spine", True)


def test_verdict_stated_in_one_sentence_or_one_paragraph() -> None:
    assert FC.verdict(NECK, ["Neck pain was rated 8/10. (Exhibit 1 - p. 2)"], [NECK, BACK]) == "stated"
    assert FC.verdict(LUMBAR, ["Lumbar spine exam: tenderness was found."], [LUMBAR]) == "stated"
    row = Row("m", "exam", "Moderate tenderness of the lumbar spine", False, site="lumbar spine")
    assert FC.verdict(row, ["The lumbar spine was examined. Moderate tenderness was found."]) == "stated"
    row = Row("s", "exam", "Paraspinal muscle spasm with guarding and reduced rotation noted", False, concept="spasm")
    assert FC.verdict(row, ["Spasm was present on exam."]) == "stated", "its concept states it"


def test_verdict_absent_when_even_the_words_are_missing() -> None:
    assert FC.verdict(NECK, ["Back pain was rated 3/10."], [NECK, BACK]) == "absent"
    assert FC.verdict(NECK, ["Neck pain was reported."], [NECK]) == "absent", "its number is missing"
    assert FC.verdict(Row("m", "exam", "Moderate neck pain", False), ["Neck pain was reported."]) == "absent"
    assert FC.verdict(NECK, []) == "absent"


def test_verdict_loose_for_a_pronoun_after_the_row_is_named() -> None:
    para = "He reported neck pain after the collision. It was rated 8/10."
    assert FC.verdict(NECK, [para], [NECK, BACK]) == "loose"


def test_verdict_number_for_both_rows_of_a_swap() -> None:
    paras = ["Neck pain 3/10. Back pain 8/10."]
    assert [FC.verdict(r, paras, [NECK, BACK]) for r in (NECK, BACK)] == ["number", "number"]
    assert FC.verdict(NECK, paras) == "loose", "without the entry's rows no swap is named"


PULSE = Row("p", "vital", "Pulse 88 beats per minute", False)
RESP = Row("r", "vital", "Respiratory rate 18 breaths per minute", False)


def test_verdict_number_for_a_swap_across_sentences_that_share_a_word() -> None:
    swap = ["Pulse 18 beats per minute. Respiratory rate 88 breaths per minute."]
    assert [FC.verdict(r, swap, [PULSE, RESP]) for r in (PULSE, RESP)] == ["number", "number"]
    right = ["Pulse 88 beats per minute. Respiratory rate 18 breaths per minute."]
    assert [FC.verdict(r, right, [PULSE, RESP]) for r in (PULSE, RESP)] == ["stated", "stated"], "control"


def test_verdict_reads_whole_sentences_for_a_swap() -> None:
    one = ["Pulse was 88 beats per minute and respiratory rate 18 breaths per minute."]
    assert [FC.verdict(r, one, [PULSE, RESP]) for r in (PULSE, RESP)] == ["stated", "stated"]
    upper = Row("a", "result", "L4-5 disc bulge 3 mm", False, site="L4-5")
    lower = Row("b", "result", "L5-S1 disc bulge 4 mm", False, site="L5-S1")
    mri = ["MRI showed a disc bulge at L4-5 of 3 mm, L5-S1 bulge 4 mm."]
    assert [FC.verdict(r, mri, [upper, lower]) for r in (upper, lower)] == ["stated", "stated"]
    sitting = Row("s", "complaint", "Pain 7/10 worse with sitting", False, concept="sitting")
    stiff = Row("t", "exam", "Low back stiffness", False, concept="low back stiffness")
    para = ["Low back stiffness with pain 7/10, worse with sitting."]
    assert FC.verdict(sitting, para, [sitting, stiff]) == "stated", "the number's clause lacks 'sitting'"


def test_a_negation_covers_its_list_unless_a_later_item_has_its_own_cue() -> None:
    row = Row("n", "complaint", "Neck stiffness", False)
    assert FC.verdict(row, ["No fever, chills, neck stiffness."], [row]) == "polarity"
    assert FC.verdict(row, ["No fever, chills, or neck stiffness."], [row]) == "polarity"
    assert FC.verdict(row, ["No fever and neck stiffness."], [row]) == "polarity"
    assert FC.verdict(row, ["No fever, neck stiffness, and no nausea."], [row]) == "stated"
    assert FC.verdict(row, ["No fever, but neck stiffness."], [row]) == "stated"
    assert FC.verdict(row, ["No fever; neck stiffness present."], [row]) == "stated"
    assert FC.verdict(row, ["No fever, neck stiffness; no nausea."], [row]) == "polarity", "a cue past the list's end"
    assert FC.verdict(row, ["No fever, chills, but neck stiffness."], [row]) == "stated"
    assert FC.verdict(row, ["No fever, neck stiffness, but no nausea."], [row]) == "polarity", "'but' ends the list"
    assert FC.verdict(row, ["No chills, and neck stiffness without fever."], [row]) == "stated", "its own cue after it"
    assert FC.verdict(row, ["And neck stiffness was noted."], [row]) == "stated", "no list before it"
    assert FC.verdict(row, ["No neck stiffness, fever or nausea."], [row]) == "polarity", "the cue's first item"
    assert FC.verdict(row, ["Denied neck stiffness; no fever."], [row]) == "polarity"
    assert FC.verdict(row, ["Neck stiffness absent."], [row]) == "polarity", "a trailing cue"


def test_a_negated_row_worded_without_a_cue_needs_its_words_only() -> None:
    row = Row("f", "result", "Low suspicion for fracture", True)
    assert FC.verdict(row, ["Low suspicion for fracture on the films."], [row]) == "stated"
    assert FC.verdict(row, ["Films were read."], [row]) == "absent"
    assert FC.verdict(Row("h", "result", "Fracture unlikely", True), ["Fracture is unlikely."]) == "stated"
    loc = Row("l", "exam", "Loss of consciousness", True)
    assert FC.verdict(loc, ["He reported loss of consciousness."], [loc]) == "polarity", "no hedge: the flag rules"
    cued = Row("g", "result", "No fracture", True)
    assert FC.verdict(cued, ["A fracture was seen."], [cued]) == "polarity", "control: a cue in the row's own words"


def test_verdict_polarity_for_a_positive_row_only_negated() -> None:
    assert FC.verdict(LUMBAR, ["No tenderness of the lumbar spine."], [LUMBAR]) == "polarity"
    assert FC.verdict(NECK, ["No neck pain. Back ache 8/10."], [NECK, BACK]) == "polarity", "before number"


def test_verdict_polarity_for_a_negated_row_only_affirmed() -> None:
    assert FC.verdict(NO_LUMBAR, ["Tenderness of the lumbar spine."], [NO_LUMBAR]) == "polarity"
    assert FC.verdict(NO_LUMBAR, ["No tenderness of the lumbar spine."], [NO_LUMBAR]) == "stated"
    assert FC.verdict(NO_LUMBAR, ["Lumbar spine: no tenderness."], [NO_LUMBAR]) == "loose", "cue before, site after"


def test_verdict_loose_for_a_negated_row_split_across_sentences() -> None:
    para = "The lumbar spine was examined. It was not tender. Gait was steady."
    assert FC.verdict(Row("u", "exam", "No tenderness of the lumbar spine", True, concept="tenderness"), [para]) == (
        "loose"
    )


def test_verdict_takes_the_best_paragraph() -> None:
    paras = ["No tenderness of the lumbar spine.", "Lumbar spine: tenderness was found."]
    assert FC.verdict(LUMBAR, paras, [LUMBAR]) == "stated"
    paras = ["Neck pain 3/10. Back pain 8/10.", "He reported neck pain. It was rated 8/10."]
    assert FC.verdict(NECK, paras, [NECK, BACK]) == "loose"


def test_in_paragraph_and_loose_in() -> None:
    para = "He reported neck pain after the collision. It was rated 8/10."
    assert FC.loose_in(NECK, para) and not FC.in_paragraph(NECK, para)
    assert not FC.loose_in(Row("x", "exam", "Left neck pain 8/10", False), para), "side word missing"
    assert not FC.loose_in(Row("x", "exam", "Neck pain 8/10", False, site="shoulder"), para), "site missing"
    assert set(FC.VERDICTS) == {"stated", "absent", "polarity", "number", "loose"}
