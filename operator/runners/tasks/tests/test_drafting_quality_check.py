"""The quality check stops holding a draft on what code can repair or answer.

Eleven real discovery requests (10-08 to 12-01) ended with a draft that
failed its own audit after its repairs, so a person drafted by hand. Three
changes, each with a falsifier here:

1. Code repairs a response's restatements, and settles
   the audit rows it can answer exactly (``repair_code``): a restatement off
   the served request only in case, spacing or punctuation is set back to it
   (never one with a word changed), a NOT_VERBATIM or MISSING_ITEM row code
   finds untrue is settled (a heading with nothing under it is no response). Before, both went to the
   model and, unrepaired, held the task.
2. A model repair is handed only the requests its findings sit on and can
   change only those (``repair_items``). Before, a set's whole section went
   and came back, and a request the model reworded unasked was read again.
3. A quotation inside a restated served request is the other side's words,
   not a quotation of our record (``audit_accept.unquote_served``).

Every name, number and sentence is invented.
"""

from __future__ import annotations


from tasks.drafting import asked, repair_code
from test_drafting_uncoded_rule_stop import _checker, pricing

__all__ = ["_checker", "pricing"]  # fixtures, used by name

SPECIAL = "special_interrogatories"
LABEL = "SPECIAL INTERROGATORY"
SERVED = {
    "set_type": SPECIAL,
    "count": 3,
    "requests": {
        1: "State the date of the INCIDENT.",
        2: "IDENTIFY each witness to the INCIDENT, including: (a) name; (b) address.",
        3: "Describe each injury YOU claim.",
    },
}


def _doc(restated: dict[int, str], headings: dict[int, int] | None = None) -> str:
    heads = headings or {}
    return "# RESPONSES\n\n" + "\n\n".join(
        f"**{LABEL} NO. {n}:**\n{t}\n\n**RESPONSE TO {LABEL} NO. {heads.get(n, n)}:**\nResponding party responds."
        for n, t in restated.items()
    )


# ---- 1. code repairs and settles ---------------------------------------------------------------


def test_a_restatement_off_only_in_case_spacing_or_punctuation_is_set_back_keeping_its_lines():
    doc = _doc(
        {
            1: "State the date of the incident",
            2: "IDENTIFY each witness to the INCIDENT, including:\n(a) name;  (b) address",
            3: "Describe each injury YOU claim.",
        }
    )
    out, fixed = repair_code.restore(doc, SERVED)
    assert fixed == [1, 2]
    assert "State the date of the INCIDENT." in out
    assert "including:\n(a) name;  (b) address." in out  # its own line break and spacing kept
    assert repair_code.restore(out, SERVED) == (out, [])  # idempotent


def test_a_restatement_with_a_word_added_dropped_or_changed_is_never_rewritten():
    """2026-12-02 review: the served request says NOT; the draft dropped it
    and admits. Set back, the document would admit the opposite. FALSIFIER: a
    similarity threshold, which set this one back."""
    served = {
        "set_type": "requests_for_admission",
        "count": 1,
        "requests": {1: "Admit that YOU were NOT wearing a seatbelt."},
    }
    doc = "# RESPONSES\n\nREQUEST FOR ADMISSION NO. 1:\nAdmit that YOU were wearing a seatbelt.\n\nRESPONSE TO REQUEST FOR ADMISSION NO. 1:\nAdmit.\n"
    assert repair_code.restore(doc, served) == (doc, [])
    doc2 = _doc({1: "Describe each injury YOU claim.", 2: "Something else entirely.", 3: SERVED["requests"][3]})
    assert repair_code.restore(doc2, SERVED) == (doc2, [])


def test_a_response_heading_numbered_for_another_request_is_never_renumbered_and_is_a_gap():
    """2026-12-02 review: the answer under "NO. 3" may be request 3's. FALSIFIER:
    renumber it to the request above, and request 3's answer reads as 2's."""
    doc = _doc({n: t for n, t in SERVED["requests"].items()}, headings={2: 3})
    assert not hasattr(repair_code, "align")
    assert repair_code.restore(doc, SERVED) == (doc, [])
    g = asked.gaps(doc, SERVED)
    assert g is not None and g.missing == ("2",)


def _audit(*rows: str) -> str:
    return "# Audit v1\n\nTallies: {}\n\n## AUDIT: RESPONSES\n\n" + "\n".join(rows) + "\n"


# ---- 3. the other side's quotations --------------------------------------------------------------


# ---- 2. a repair changes only the requests its findings sit on ------------------------------------


# ---- end to end, through the real response kind ---------------------------------------------------


# ---- the repair guard's two misreads (newfacts.py, 2026-12-01) ------------------------------------


# ---- every asked number answered, by code (asked.py) ----------------------------------------------


def test_every_asked_number_has_a_response_and_no_response_answers_an_unasked_one():
    doc = _doc({1: SERVED["requests"][1], 3: SERVED["requests"][3], 4: "An extra one."})
    g = asked.gaps(doc, SERVED)
    assert g is not None and (g.missing, g.unasked) == (("2",), ("4",))
    assert asked.problems(doc, SERVED) == [
        "no response to asked number 2",
        "a response to number 4, which the served set does not ask",
    ]
    whole = _doc(dict(SERVED["requests"]))
    assert not asked.gaps(whole, SERVED) and asked.problems(whole, SERVED) == []
    # an amended or continued set asks only its own numbers
    later = {**SERVED, "numbers": [25, 26]}
    assert asked.gaps(_doc({25: "a", 26: "b"}), later) == asked.Gaps((), ())
    assert asked.gaps(_doc({1: "a", 25: "b"}), later) == asked.Gaps(("26",), ("1",))


def test_a_bare_response_heading_answers_the_request_restated_above_it():
    doc = "\n\n".join(f"{LABEL} NO. {n}:\n{t}\n\nRESPONSE:\nResponds." for n, t in SERVED["requests"].items())
    assert asked.gaps(doc, SERVED) == asked.Gaps((), ())


def test_a_form_set_with_no_checked_numbers_says_it_cannot_be_checked():
    form = {"set_type": "form_interrogatories", "count": 63}
    assert asked.gaps("anything", form) is None
    assert asked.problems("anything", form) == [
        "the numbers this set asks are not known (a form set with no checked numbers): check it by hand"
    ]


def test_a_form_set_missing_one_checked_number_is_found():
    """The 2026-11-25 shape: one checked interrogatory with no response.
    FALSIFIER: count responses against the request count only."""
    from tasks.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    nums = [n for n in ("1.1", "2.1", "2.2") if cat.has(n)]
    assert len(nums) == 3
    body = "\n\n".join(
        f"FORM INTERROGATORY NO. {n}:\n{cat.get(n).text}\n\nRESPONSE TO FORM INTERROGATORY NO. {n}:\nResponds."
        for n in nums[:2]
    )
    form = {"set_type": "form_interrogatories", "count": 3, "checked": nums}
    g = asked.gaps(body, form)
    assert g is not None and g.missing == (nums[2],) and g.unasked == ()


def _form_body(nums, cat, answer=lambda n: "Responds.", colon=":", bold=False):
    mark = "**" if bold else ""
    return "\n\n".join(
        f"{mark}FORM INTERROGATORY NO. {n}{colon}{mark}\n{cat.get(n).text}\n\n"
        f"{mark}RESPONSE TO FORM INTERROGATORY NO. {n}{colon}{mark}\n{answer(n)}"
        for n in nums
    )


def test_a_form_heading_without_its_colon_is_still_a_response():
    """The real shape (2026-12-02): bold headings with no colon read as every
    checked number unanswered. FALSIFIER: QC_OFF=formheads."""
    from tasks.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    nums = ["1.1", "2.1", "2.2"]
    form = {"set_type": "form_interrogatories", "count": 3, "checked": nums}
    for colon in ("", "."):
        assert asked.gaps(_form_body(nums, cat, colon=colon, bold=True), form) == asked.Gaps((), ())
    assert asked.gaps(_form_body(nums[:2], cat, colon=""), form) == asked.Gaps(("2.2",), ())


def test_a_no_to_8_1_means_8_2_through_8_8_are_not_gaps_and_a_yes_means_they_are():
    """The form's own instruction (8.1: if "no", do not answer 8.2 through
    8.8), read from the catalogue. FALSIFIER: QC_OFF=skipno."""
    from tasks.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    run = [n for n in cat.numbers if n.startswith("8.")]
    assert run[0] == "8.1" and len(run) == 8
    form = {"set_type": "form_interrogatories", "count": 8, "checked": run}
    no = _form_body(["8.1"], cat, answer=lambda n: "No.")
    assert asked.gaps(no, form) == asked.Gaps((), ())
    yes = _form_body(["8.1"], cat, answer=lambda n: "Yes. Responding party attributes a loss of income.")
    assert asked.gaps(yes, form) == asked.Gaps(tuple(run[1:]), ())
    nothing = _form_body(["8.1"], cat, answer=lambda n: "Not applicable at this time.")
    assert asked.gaps(nothing, form) == asked.Gaps(tuple(run[1:]), ())  # only a "No" skips


def test_a_no_that_goes_on_to_answer_the_run_skips_nothing():
    """The review's inputs: a response that opens "No objection" and then says
    yes, and a "No." that goes on to describe what 6.2 asks. FALSIFIER:
    QC_OFF=firstword (the first build: the first word is "no")."""
    from tasks.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    form = {"set_type": "form_interrogatories", "count": 3, "checked": ["6.1", "6.2", "6.3"]}
    for said in (
        "No objection to this interrogatory. Yes, neck and back.",
        "No. The injuries to the neck and back are described in 6.2.",
    ):
        assert asked.gaps(_form_body(["6.1"], cat, answer=lambda n, s=said: s), form) == asked.Gaps(("6.2", "6.3"), ())
    assert asked.gaps(_form_body(["6.1"], cat, answer=lambda n: "NO"), form) == asked.Gaps((), ())


def _review(text: str, checked: list[str]):
    from tasks.drafting import review

    paper = review.Paper(key="set-1", label="Form Interrogatories, Set One", text=text, paper="pleading")
    unit = {"set_type": "form_interrogatories", "count": len(checked), "checked": checked}
    return [f for f in review.response_findings([paper], {"set-1": unit}) if "response numbering" in str(f)]


def test_the_review_delivers_a_correct_no_draft_and_holds_a_no_that_goes_on_to_say_yes():
    """The Operator's own form review reads a form response as the hand-filing
    check does (``asked.form_structure``): a plain "No" to 6.1 with 6.2 and
    6.3 skipped, under bold headings with no colon, is not held; "No
    objection ... Yes" without 6.2 and 6.3 still is. FALSIFIER: QC_OFF=review
    (the review on ``forms.checks.structure`` alone)."""
    from tasks.drafting.forms import catalog

    cat = catalog.load(catalog.DISC_001, catalog.CURRENT)
    checked = ["6.1", "6.2", "6.3"]
    no = _form_body(["6.1"], cat, answer=lambda n: "No.", colon="", bold=True)
    assert _review(no, checked) == []
    yes = _form_body(["6.1"], cat, answer=lambda n: "No objection to this interrogatory. Yes, neck and back.")
    held = _review(yes, checked)
    assert any("6.2" in str(f) for f in held) and any("6.3" in str(f) for f in held)
