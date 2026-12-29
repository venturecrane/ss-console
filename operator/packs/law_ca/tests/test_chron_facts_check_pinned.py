"""``facts.check``'s verdicts are pinned to the ones the old route's entries were written and scored against.

Ported unchanged from the old route's ``runners/tasks/tests/test_visit_facts_check_pinned.py``.

A held chronology resumes from entries already written and checked; a verdict that moves
under them asks the writer again and pays again. The page check (visit_check) may read
lists, labels and spaced scores more loosely; facts_check keeps its own reading. The table
was recorded from facts_check at 86c9c748d. Invented values only.
"""

from __future__ import annotations

import pytest

from packs.law_ca.chronology.facts import check as FC, rows as FM
from packs.law_ca.chronology.facts.rows import Row

ROWS = [
    Row("a", "exam", "Itching", False),
    Row("b", "exam", "Eye itching", False),
    Row("c", "complaint", "Neck stiffness", False),
    Row("d", "exam", "Redness", False),
    Row("e", "complaint", "Neck pain 6/10", False),
    Row("f", "result", "Strain of muscle of neck", False),
    Row("g", "exam", "Tenderness of the lumbar spine", False, site="lumbar spine"),
    Row("n1", "exam", "No itching", True),
    Row("n2", "exam", "No eye itching", True),
    Row("n3", "exam", "No neck stiffness", True),
    Row("n4", "exam", "No tenderness of the lumbar spine", True, site="lumbar spine"),
    Row("n5", "result", "No fracture", True),
    Row("n6", "exam", "Loss of consciousness", True),
    Row("n7", "exam", "No redness", True),
]

#: One letter per row of ROWS, in order: stated, absent, polarity, number, loose.
TABLE = [
    ("Negative for redness, swelling, and itching.", "ppapaaallaaaas"),
    ("Negative for redness, swelling, or itching.", "ppapaaallaaaas"),
    ("No fever, chills, or neck stiffness.", "aapaaaaaalaaaa"),
    ("No fever, chills, and neck stiffness.", "aapaaaaaalaaaa"),
    ("No fever, neck stiffness, and no nausea.", "aasaaaaaasaaaa"),
    ("No fever, chills, neck stiffness.", "aapaaaaaasaaaa"),
    ("No fever and neck stiffness.", "aapaaaaaasaaaa"),
    ("No fever, but neck stiffness.", "aasaaaaaalaaaa"),
    ("Eyes: negative for redness and itching.", "psapaaaslaaaas"),
    ("EYES:\nNegative for redness and itching.", "psapaaaslaaaas"),
    ("Eyes: itching present. Skin: no redness.", "ssapaaappaaaas"),
    ("Lumbar spine: no tenderness.", "aaaaaasaaalaaa"),
    ("No tenderness of the lumbar spine.", "aaaaaapaaasaaa"),
    ("Tenderness of the lumbar spine.", "aaaaaasaaapaaa"),
    ("S16.1XXA Strain of muscle of neck without fracture, initial encounter.", "aasaasaaalasaa"),
    ("Strain of muscle of neck without fracture, initial encounter.", "aasaasaaalasaa"),
    ("Concussion without loss of consciousness, initial encounter.", "aaaaaaaaaaaasa"),
    ("Do not stop the antibiotic early. Itching resolved.", "ssaaaaappaaaaa"),
    ("Neck pain 6 /10.", "aasaaaaaapaaaa"),
    ("Neck pain rated 6 of 10.", "aasaaaaaapaaaa"),
    ("Neck pain 6/10, no itching, redness, or swelling.", "ppspsaasllaaas"),
    ("Itching. No redness, swelling, or eye itching.", "ssapaaallaaaas"),
    ("No fever, chills, and denies itching, redness present.", "ppapaaaslaaaas"),
    ("No fever, chills,, and itching.", "ssaaaaallaaaaa"),
]


@pytest.mark.parametrize(("text", "want"), TABLE)
def test_a_written_entry_keeps_the_verdict_it_was_written_against(text: str, want: str) -> None:
    got = "".join(FC.verdict(r, [text], ROWS)[0] for r in ROWS)
    assert got == want


def test_saved_rows_merge_on_the_numbers_they_merged_on() -> None:
    """facts_merge keeps the same reading: a date's, a bare comma's and a spaced score's."""
    assert FM.numbers("Seen 05-Sep-2024, vitals 68,21, pain 6 /10") == {"10", "2024", "5", "6", "68,21"}
