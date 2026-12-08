"""The visit-facts method's repeat removal (packs/law_ca/chronology/repeats.py) removes what the old route's
assembly removed (jobs/stages/assemble_visits.drop_repeats), on made-up entries. Delete this file when the old
route is removed. Every value here is invented."""

from __future__ import annotations

import copy

import pytest

from jobs.stages import assemble_visits as OLD
from packs.law_ca.chronology import repeats as NEW

HEAD = "03/04/2025\nNorthgate | History"
P1 = "Neck pain after a rear-end collision at a stop light. (FILE: a.pdf, p. 1)"
P2 = "Blood pressure 142/90 and pulse 88 on arrival. (FILE: a.pdf, p. 1)"
P3 = "Cervical strain, ibuprofen 600 mg given. (FILE: a.pdf, p. 2)"
CASES = {
    "no repeat": [f"{HEAD}\n\n{P1}\n\nFindings\n\n{P2}"],
    "a repeat under another heading": [f"{HEAD}\n\n{P1}\n\nFindings\n\n{P2}\n\nRepeated\n\n{P1}"],
    "the first heading's only paragraph repeated in a later part": [
        f"{HEAD}\n\n{P1}\n\nFindings\n\n{P2}",
        f"03/04/2025\nNorthgate | History\n\n{P1}\n\nDiagnoses\n\n{P3}",
    ],
    "a later part that only repeats": [f"{HEAD}\n\n{P1}", f"03/04/2025\nNorthgate | History\n\n{P1}"],
    "a short sentence is never held": [f"{HEAD}\n\nStable. (FILE: a.pdf, p. 1)\n\nStable. (FILE: a.pdf, p. 2)"],
    "a paragraph partly new stays": [f"{HEAD}\n\n{P1}\n\n{P1[:-20]} Pain 6 of 10. (FILE: a.pdf, p. 2)"],
}


@pytest.mark.parametrize("texts", CASES.values(), ids=list(CASES))
def test_both_copies_remove_the_same_paragraphs(texts: list[str]) -> None:
    old = [{"text": t, "provider": "Northgate"} for t in texts]
    new = copy.deepcopy([{"text": t} for t in texts])
    assert NEW.drop_repeats(new) == OLD.drop_repeats(old)
    assert [f["text"] for f in new] == [f["text"] for f in old]


def test_the_cases_remove_something_so_the_comparison_is_not_empty() -> None:
    removed = [OLD.drop_repeats([{"text": t} for t in texts]) for texts in CASES.values()]
    assert sum(removed) >= 3
