"""Amended responses after the other side's meet-and-confer letter (``challenge.py``,
``amended.py``, ``meetconfer/memo.py``).

Every name, number and date is invented. The letter shapes follow the
2026-11-23 count of the three letters on one real matter: text PDFs that name numbers as
lists and ranges ("Nos. 1-9", "1, 2, 4-8, 10"), dotted form numbers, never
"all". The reads are injected: no test calls a model.
"""

from __future__ import annotations


from test_drafting_served_find import DEF, srog

from tasks.drafting import review, served

SROG = "special_interrogatories"


# ---- numbers in prose ------------------------------------------------------------------------


# ---- one read per letter, checked by code ----------------------------------------------------


# ---- the trigger -----------------------------------------------------------------------------


# ---- the review counts the subset -----------------------------------------------------------


def _paper(numbers: list[int]) -> review.Paper:
    body = "\n".join(f"SPECIAL INTERROGATORY NO. {n}:\nState example fact {n}.\nRESPONSE TO SPECIAL INTERROGATORY "
                     f"NO. {n}:\nAnswer {n}." for n in numbers)  # fmt: skip
    return review.Paper("set-1", "Amended Responses", body, "plain")


def test_the_review_accepts_exactly_the_challenged_subset():
    s = served.ServedSet(SROG, 1, DEF, "Gamma Example", 9, "\n".join(srog(9)[1:2]), "operator")
    plan = [{"key": "set-1", "variant": SROG, "label": "Amended", "served": 0, "numbers": ["4", "7", "8", "9"]}]
    m = served.review_map([s], plan)
    assert review.response_findings([_paper([4, 7, 8, 9])], m) == []
    found = review.response_findings([_paper([4, 7, 8])], m)
    assert found and "no response to number 9" in found[0].finding
    assert review.response_findings([_paper([4, 5, 7, 8, 9])], m)


# ---- the memo ---------------------------------------------------------------------------------
