"""The fact list's row merge (``facts.rows``), at $0.

Ported unchanged from the old route's ``runners/tasks/tests/test_visit_facts_merge.py``.

Every name, word and number here is invented.
"""

from __future__ import annotations

import pytest

from packs.law_ca.chronology.facts import rows as FM
from packs.law_ca.chronology.facts.rows import Row

A, B = ("f1", "ed-a.pdf", 1), ("f2", "ed-b.pdf", 4)


def row(fact: str, cat: str = "impression", neg: bool = False, cites: tuple = (A,), id: str = "r") -> Row:
    return Row(id, cat, fact, neg, cites)


def merged(*facts: str | Row) -> list[Row]:
    rows = [
        f if isinstance(f, Row) else row(f, id=f"r{i}", cites=((f"f{i}", "x.pdf", i),)) for i, f in enumerate(facts)
    ]
    return FM.merge(rows)[0]


# ---- must merge ------------------------------------------------------------------
@pytest.mark.parametrize(
    "a, b",
    [
        ("Admission diagnosis: cervical strain", "Final diagnosis: cervical strain"),
        ("Visit diagnosis: cervical strain", "Admission diagnosis: cervical strain"),
        ("Triage vitals: BP 124/88, HR 92", "Vital signs: BP 124/88, HR 92"),
        ("Allergies: penicillin", "Allergy: penicillin"),
        (
            "Follow up with the clinic in 3 days if pain persists",
            "Follow up with the clinic in 3 days if pain persists",
        ),
    ],
    ids=["admission and final", "visit and admission", "triage and vitals block", "allergy twice", "same follow-up"],
)
def test_one_fact_printed_twice_merges(a: str, b: str) -> None:
    out = merged(a, b)
    assert len(out) == 1 and out[0].fact == a and out[0].id == "r0"
    assert out[0].cites == (("f0", "x.pdf", 0), ("f1", "x.pdf", 1)), "a tie keeps the first, the other's cites appended"


def test_three_diagnosis_labels_are_one_row_and_the_category_is_ignored() -> None:
    rows = [
        row("Admission diagnosis: cervical strain", "history", cites=(A,)),
        row("Final diagnosis: cervical strain", "impression", cites=(B,)),
        row("Visit diagnosis: cervical strain", "impression", cites=(A,)),
    ]
    out, stats = FM.merge(rows)
    assert [r.cat for r in out] == ["history"] and out[0].cites == (A, B)
    assert stats == {"rows_in": 3, "rows_out": 1, "merged_groups": 1, "merged_by_key": 0, "merged_by_words": 2}


# ---- must not merge ----------------------------------------------------------------
@pytest.mark.parametrize(
    "a, b",
    [
        ("Exacerbation of asthma", "History of asthma"),
        ("Continue ibuprofen, continue ice packs", "Follow up with Dr. Vale"),
        ("Reason for visit: neck pain after the collision", "Reason for visit: low back pain after the collision"),
        ("Inform the PCP of the visit", "PCP follow-up in 3 days"),
        ("Tenderness of the left shoulder", "Tenderness of the right shoulder"),
        ("Tenderness of the left shoulder", "Tenderness of the shoulder"),
        ("BP 124/88", "BP 134/88"),
        ("BP 124/88 at 14:10", "BP 124/88 at 15:30"),
        ("Follow-up in 2 days", "Follow-up in 3 days"),
    ],
    ids=[
        "exacerbation vs history",
        "continue vs follow up",
        "second reason",
        "inform vs follow-up",
        "left vs right",
        "left vs none",
        "numbers differ",
        "same reading two times",
        "follow-up 2 vs 3 days",
    ],  # fmt: skip
)
def test_different_facts_stay_two(a: str, b: str) -> None:
    assert len(merged(a, b)) == 2


def test_a_laterality_word_one_row_lacks_blocks_even_a_containment_merge() -> None:
    plain = "Tenderness paraspinal muscles cervical region lower side"
    assert len(merged(plain, plain + " noted")) == 1, "control: contained at 1.0"
    assert len(merged(plain, plain + " left")) == 2
    assert len(merged(plain + " left", plain + " right")) == 2


def test_a_negated_row_never_merges_with_its_positive() -> None:
    assert len(merged(row("Loss of consciousness", neg=True), row("Loss of consciousness"))) == 2


def test_the_fuller_row_is_kept_with_every_cite() -> None:
    rows = [
        row("Whiplash", cites=(A,), id="short"),
        row("Whiplash injury of the neck after the collision", cites=(B,), id="full"),
    ]
    out, stats = FM.merge(rows)
    assert [r.id for r in out] == ["full"] and out[0].cites == (A, B)
    assert stats == {"rows_in": 2, "rows_out": 1, "merged_groups": 1, "merged_by_key": 0, "merged_by_words": 1}
    out, _ = FM.merge(list(reversed(rows)))
    assert [r.id for r in out] == ["full"] and out[0].cites == (B, A), "either order keeps the fuller"


def test_a_row_wholly_inside_another_joins_it_with_no_token_minimum() -> None:
    assert len(merged("neck pain", "neck pain radiating to the arm")) == 1
    assert len(merged("Ibuprofen", "Ibuprofen 600 mg by mouth every 8 hours as needed")) == 1
    assert len(merged("Cervical strain", "Visit diagnosis: cervical strain with paraspinal spasm")) == 1
    assert merged("neck pain", "neck pain radiating to the arm")[0].fact == "neck pain radiating to the arm"


def test_a_contained_row_needs_every_token_and_its_numbers_inside() -> None:
    assert len(merged("neck pain radiating", "neck pain after the collision")) == 2, "one token outside"
    assert len(merged("Ibuprofen 800 mg", "Ibuprofen 600 mg by mouth every 8 hours")) == 2, "800 not in B"
    assert len(merged("BP 124/88 seated", "BP 124/88 at 14:10 seated in triage")) == 1, "control: a number subset joins"
    ten = "paraspinal spasm cervical region moderate tenderness reduced flexion extension rotation"
    assert len(merged(ten, ten.replace("rotation", "guarding") + " noted on exam")) == 2, "9 of 10 inside is not inside"


def test_a_lone_generic_word_never_vanishes_into_a_fuller_row() -> None:
    assert len(merged("pain", "neck pain radiating to the arm")) == 2
    assert len(merged("Normal", "Normal gait and station")) == 2
    assert len(merged("tenderness", "paraspinal tenderness of the cervical spine")) == 2
    assert len(merged("Seated", "BP 124/88 seated in triage")) == 2, "not a drug or finding word"
    assert len(merged("whiplash", "whiplash injury of the neck")) == 1, "control: a finding word joins"


def test_a_lone_word_must_still_match_polarity_and_side() -> None:
    assert len(merged(row("Whiplash", neg=True), row("Whiplash injury of the neck"))) == 2
    assert len(merged("Strain", "Strain of the left trapezius")) == 2


def test_number_words_count_as_their_digits() -> None:
    assert len(merged("Return in three days", "Return in 3 days")) == 1
    assert len(merged("Return in three days", "Return in 4 days")) == 2


# ---- round 3: containment only within a category, in order -------------------------
def test_containment_never_crosses_categories() -> None:
    pairs = [
        (row("Cervical strain", "impression"), row("Reports a cervical strain years ago, treated with therapy", "history")),
        (row("Neck pain after the collision", "complaint"), row("Handout on neck pain after the collision and when to return", "plan")),
        (row("Zentrafan", "medication"), row("Zentrafan injection to the knee in 2019", "history")),
    ]  # fmt: skip
    for a, b in pairs:
        assert len(merged(a, b)) == 2, a.fact
    assert len(merged(row("Cervical strain", "history"), row("Final diagnosis: cervical strain"))) == 1, (
        "control: equal clauses still join across categories"
    )


def test_containment_needs_the_same_word_order() -> None:
    assert len(merged(row("Gait normal", "exam"), row("Normal gait and station, steady", "exam"))) == 2
    assert len(merged(row("Gait normal", "exam"), row("Gait normal and station steady", "exam"))) == 1, "control"


def test_a_bare_drug_name_joins_its_own_full_line_only_as_its_first_word() -> None:
    full = row("Zentrafan 5 mg by mouth daily", "medication")
    assert len(merged(row("Zentrafan", "medication"), full)) == 1, "a drug not in the word list"
    assert (
        len(merged(row("Zentrafan", "medication"), row("Korvalin started after Zentrafan stopped", "medication"))) == 2
    )
    assert len(merged(row("Pain", "complaint"), row("Pain in the neck after the collision", "complaint"))) == 2


def test_a_row_that_fits_several_joins_the_fullest() -> None:
    out = merged("neck pain radiating", "neck pain worse at night after work", "neck pain")
    assert [len(r.cites) for r in out] == [1, 2], "the bare row joins the fuller of the two it fits"
    out = FM.merge(
        [row("neck spasm", id="a"), row("back stiffness", id="b"), row("neck spasm and back stiffness", id="c")]
    )
    assert len(out[0]) == 2, "a fuller row joins one kept row; the other repeat stays"


def test_one_vital_reading_under_two_frames_is_one_row() -> None:
    def v(fact: str) -> Row:
        return row(fact, "vital")

    assert len(merged(v("Triage BP 124/88 HR 92 sitting"), v("ED vitals: BP 124/88, HR 92"))) == 1
    assert len(merged(v("Temp 98.6 F tympanic"), v("Temp 98.6 F oral"))) == 1
    assert len(merged(v("Triage BP 124/88"), v("Supine BP 130/88"))) == 2, "another number"
    assert len(merged(v("BP 124/88 at 14:10 sitting"), v("BP 124/88 at 15:30"))) == 2, "another time"
    assert len(merged(v("BP 124/88"), v("Triage BP 124/88 HR 92"))) == 2, "a vital needs equal numbers"
    assert len(merged(v("SpO2 98% on room air"), v("SpO2 98% on oxygen"))) == 2, "room air kept for oxygen"
    assert len(merged(v("Pulse 92 room air"), v("Pulse 92"))) == 1, "room air framing elsewhere"


# ---- round 5: the narrow key ---------------------------------------------------------
def k(
    fact: str,
    concept: str,
    cat: str = "medication",
    id: str = "r",
    cites: tuple = (A,),
    neg: bool = False,
    **key: str,
) -> Row:
    return Row(id, cat, fact, neg, cites, concept=concept, **key)


def n_out(*rows: Row) -> int:
    return len(FM.merge(rows)[0])


def test_one_dose_printed_twice_in_another_word_order_merges_by_key() -> None:
    rows = [
        k("10 mg of Zentrafan", "zentrafan", value="10 mg"),
        k("Zentrafan tablet 10mg", "Zentrafan ", cites=(B,), value="10 MG"),
    ]
    out, stats = FM.merge(rows)
    assert len(out) == 1 and out[0].cites == (A, B)
    assert (stats["merged_by_key"], stats["merged_by_words"]) == (1, 0)


def test_one_vital_reading_with_and_without_a_time_merges_by_key() -> None:
    def bp(fact: str, **key: str) -> Row:
        return k(fact, "blood pressure", "vital", **key)

    out, stats = FM.merge(
        [bp("Triage BP 124/88", value="124/88"), bp("BP 124/88 at 14:10", value="124/88", when="14:10", cites=(B,))]
    )  # type: ignore[arg-type]
    assert len(out) == 1 and stats["merged_by_key"] == 1
    assert (
        n_out(
            bp("BP 124/88 at 14:10", value="124/88", when="14:10"),
            bp("BP 124/88 at 15:30", value="124/88", when="3:30 PM"),
        )
        == 2
    )
    assert (
        n_out(
            bp("BP 124/88 at 14:10", value="124/88", when="14:10"),
            bp("BP 124/88 noted 2:10 PM", value="124/88", when="2:10 PM"),
        )
        == 1
    )
    assert n_out(bp("BP 124/88 at 14:10", value="124/88"), bp("BP recorded at 15:00")) == 2, (
        "an empty value never merges by key"
    )


def test_one_concept_with_another_dose_status_site_or_side_stays_apart() -> None:
    """Each pair would merge by key (nested words in another order) but for one field."""
    short, full = "10 mg of Zentrafan", "Zentrafan tablet 10 mg"
    base = dict(concept="zentrafan", value="10 mg")
    assert n_out(k(short, **base), k(full, **base)) == 1, "control"
    for change in (
        dict(concept="korvalin"),
        dict(value="10 mcg"),
        dict(status="held"),
        dict(site="neck"),
        dict(side="left"),
        dict(neg=True),
    ):
        other = {**base, **change}
        assert n_out(k(short, **base), k(full, **other)) == 2, change  # type: ignore[arg-type]


def test_two_rows_dated_differently_never_merge_even_by_words() -> None:
    a = k("Zentrafan 10 mg", "zentrafan", value="10 mg", when="12/04/2026")
    assert n_out(a, k("Zentrafan 10 mg dose", "zentrafan", value="10 mg", when="12/05/2026")) == 2
    assert n_out(a, k("Zentrafan 10 mg dose", "korvalin", when="12/05/2026")) == 2
    assert n_out(a, k("Zentrafan 10 mg dose", "korvalin")) == 1, "control: one when empty"


def test_a_coarse_concept_with_no_number_never_merges_by_key() -> None:
    assert (
        n_out(
            k("Colonoscopy with removal of one polyp", "colonoscopy", "treatment"),
            k("Colonoscopy scheduled next month", "colonoscopy", "treatment"),
        )
        == 2
    )
    advice = ["Keep a regular bedtime", "Avoid screens before bed", "Limit caffeine after noon"]
    assert n_out(*(k(a, "sleep hygiene", "plan") for a in advice)) == 3
    assert (
        n_out(
            k("Neck pain after the collision", "cervical strain", "complaint"),
            k("Cervical strain", "cervical strain", "impression"),
        )
        == 2
    )
    neg = dict(value="negative")
    assert (
        n_out(
            k("CT of the head negative", "imaging", "result", **neg),
            k("Chest film negative", "imaging", "result", **neg),
        )
        == 2
    )


def test_the_word_rules_apply_whatever_the_concept() -> None:
    assert n_out(k("Zentrafan 10 mg", "zentrafan"), k("Zentrafan 10 mg", "korvalin")) == 1
    out, stats = FM.merge([k("Zentrafan", ""), k("Zentrafan 10 mg by mouth daily", "korvalin", cites=(B,))])
    assert len(out) == 1 and stats["merged_by_words"] == 1


def test_the_fuller_row_is_kept_and_takes_the_missing_when() -> None:
    rows = [
        k("Zentrafan 10 mg", "zentrafan", id="short", value="10 mg", when="12/04/2026"),
        k("Zentrafan by mouth 10 mg twice daily for spasm", "zentrafan", id="full", cites=(B,), value="10 mg"),
    ]
    out, _ = FM.merge(rows)
    assert [(r.id, r.when) for r in out] == [("full", "12/04/2026")] and out[0].cites == (A, B)


# ---- review fixes: order, negation inside, key nesting ---------------------------------
def test_equal_word_sets_in_another_order_stay_apart() -> None:
    assert (
        n_out(
            k("decreased flexion, normal extension", "", "exam"), k("normal flexion, decreased extension", "", "exam")
        )
        == 2
    )
    assert n_out(k("left knee pain, right hip pain", "", "exam"), k("right knee pain, left hip pain", "", "exam")) == 2
    assert n_out(k("Cervical strain", "", "history"), k("Final diagnosis: cervical strain", "", "impression")) == 1, (
        "control"
    )


def test_a_row_is_never_absorbed_by_a_row_that_negates_beside_it() -> None:
    a = k("tenderness lumbar spine", "", "exam")
    assert n_out(a, k("tenderness cervical spine, no tenderness lumbar spine", "", "exam")) == 2
    assert n_out(a, k("tenderness lumbar spine, no swelling", "", "exam")) == 2, "a negation word A lacks"
    assert n_out(k("Zentrafan", ""), k("Zentrafan held, not Korvalin", "")) == 2, "one-word A too"
    neg = k("no tenderness lumbar", "", "exam", neg=True)
    assert n_out(neg, k("no tenderness cervical, no tenderness lumbar region", "", "exam", neg=True)) == 2, "between"
    assert n_out(a, k("tenderness lumbar spine on palpation", "", "exam")) == 1, "control"


def test_a_key_merge_needs_one_category_and_nested_words() -> None:
    dose = dict(value="800 mg")
    assert (
        n_out(
            k("Ibuprofen 800 mg every 8 hours", "ibuprofen", **dose),
            k("Ibuprofen 800 mg, 30 tablets", "ibuprofen", **dose),
        )
        == 2
    )
    assert (
        n_out(k("800 mg of Zentrafan", "zentrafan", **dose), k("Zentrafan 800 mg", "zentrafan", "plan", **dose)) == 2
    ), "category"
    out, stats = FM.merge(
        [k("800 mg of Zentrafan", "zentrafan", **dose), k("Zentrafan tablet 800 mg", "zentrafan", **dose)]
    )
    assert len(out) == 1 and stats["merged_by_key"] == 1, "control: nested words, another order"
