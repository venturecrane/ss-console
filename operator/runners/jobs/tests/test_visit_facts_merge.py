"""The fact-list writer's row merge, at $0.

Every name, word and number here is invented.
"""

from __future__ import annotations

import pytest

from jobs.medchron.visits import facts_merge as FM
from jobs.medchron.visits.facts_merge import Row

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
    assert stats == {"rows_in": 3, "rows_out": 1, "merged_groups": 1}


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


def test_the_fuller_row_is_kept_with_its_category_and_every_cite() -> None:
    rows = [
        row("Whiplash", "history", cites=(A,), id="short"),
        row("Whiplash injury of the neck after the collision", "impression", cites=(B,), id="full"),
    ]
    out, stats = FM.merge(rows)
    assert [(r.id, r.cat) for r in out] == [("full", "impression")] and out[0].cites == (A, B)
    assert stats == {"rows_in": 2, "rows_out": 1, "merged_groups": 1}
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
