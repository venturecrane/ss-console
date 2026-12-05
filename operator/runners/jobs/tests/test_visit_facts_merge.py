"""The fact-list writer's row merge and word mending, at $0.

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
    assert out[0].cites == (("f0", "x.pdf", 0), ("f1", "x.pdf", 1)), "the first kept, the other's cites appended"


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
    ],
    ids=[
        "exacerbation vs history",
        "continue vs follow up",
        "second reason",
        "inform vs follow-up",
        "left vs right",
        "left vs none",
        "numbers differ",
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


def test_containment_merges_at_ninety_percent_with_three_tokens_or_more() -> None:
    long = "Paraspinal muscle spasm cervical region moderate tenderness range motion reduced flexion extension"
    assert len(merged(long, long + " noted")) == 1, "10 of 10 inside 11"
    assert len(merged("neck pain", "neck pain radiating")) == 2, "a 2-token clause never merges by containment"


def test_number_words_count_as_their_digits() -> None:
    assert len(merged("Return in three days", "Return in 3 days")) == 1
    assert len(merged("Return in three days", "Return in 4 days")) == 2


# ---- clean_words -------------------------------------------------------------------
PAGES = [
    "Cyclobenzaprine 10 mg given. Cyclobenzaprine continued.",
    "Home on cyclobenzaprine. Ibuprofen and naproxen listed; naproxen held.",
    "Naproxen allergy denied. Hydrocodone and hydromorphone discussed.",
]


def test_a_garbled_drug_name_takes_its_clean_twin_in_its_own_case() -> None:
    out, done = FM.clean_words([row("Cyclobenzaprlne 10 mg by mouth")], PAGES, set())
    assert out[0].fact == "Cyclobenzaprine 10 mg by mouth" and done == [("Cyclobenzaprlne", "Cyclobenzaprine")]
    out, _ = FM.clean_words([row("NAPROXFN held")], PAGES, set())
    assert out[0].fact == "NAPROXEN held"


def test_known_words_digit_tokens_and_ambiguous_twins_are_untouched() -> None:
    known = {"hydrocodone", "hydromorphone"}
    pages = [*PAGES, "hydrocodone hydrocodone hydrocodone hydromorphone hydromorphone hydromorphone"]
    assert FM.clean_words([row("hydromorphone 2 mg")], pages, known)[1] == []
    assert FM.clean_words([row("Cyclobenzaprin3 10 mg")], PAGES, set())[1] == []
    twins = ["coldpack coldpack coldpack coldpick coldpick coldpick"]
    assert FM.clean_words([row("coldpuck applied")], twins, set())[1] == [], "two twins at distance 1: untouched"
    one = ["coldpack coldpack coldpack"]
    assert FM.clean_words([row("coldpuck applied")], one, set())[1] == [("coldpuck", "coldpack")], "control"


def test_a_real_near_twin_pair_of_known_words_is_untouched() -> None:
    pages = ["Zentrafan 5 mg. Zentrafan held. Zentrafan resumed."]
    assert FM.clean_words([row("Zentrafen 5 mg")], pages, {"zentrafen", "zentrafan"})[1] == []
    assert FM.clean_words([row("Zentrafen 5 mg")], pages, set())[1] == [("Zentrafen", "Zentrafan")], "control"


def test_a_word_seen_twice_on_the_pages_is_not_garbled() -> None:
    pages = [*PAGES, "Cyclobenzaprlne once. Cyclobenzaprlne twice."]
    assert FM.clean_words([row("Cyclobenzaprlne 10 mg")], pages, set())[1] == []
