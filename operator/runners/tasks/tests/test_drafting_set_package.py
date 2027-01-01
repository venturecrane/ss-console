""" "Sets of discovery" naming no kind, to parties named by a short reference.

The 2026-11-23 request (every value here invented): an attorney replied in a
matter's thread "Please also prepare sets of discovery to the middle school
and school district." No kind of set was named and the firm had authored no
default sets, so the plan made one document of no kind; the task read the
whole file for 42 minutes, then held ``request_incomplete`` with a question
for the attorney. The falsifiers:

1. The request plans the standard package (special interrogatories, requests
   for admission, requests for production) to EACH party it names, with no
   question; on main it planned one document of no kind and no party.
2. "The middle school" and "the school district" name the caption's parties
   whose last words they are, only where the request sends something and the
   phrase ends there; a fact ("the middle school playground", "the district
   attorney", "the school district's counsel") names no one; a short
   reference two parties share, or one no party has, stops ``party_unknown``.
3. Only a request to propound new discovery is a package: a redo, a response,
   "a set", a deposition is not, and goes to SMD as before.
4. "Also" in the asking clause takes the kinds the same requester's newest
   earlier set task on the matter planned, within 30 days.
5. The attorney notes say which, in one line, never a question.
6. ``request_incomplete`` is SMD's: never relayed, and SMD's triage line
   never says to tell the requester.
"""

from __future__ import annotations

import pytest
from tasks.drafting import endings, parties
from test_drafting_review import Client, pricing  # noqa: F401 - pytest finds the fixture by this import

from bin.lib import work_health_drafting as triage

ASK = "Please also prepare sets of discovery to the middle school and school district.\n\nThanks,\nChris"
SCHOOL, DISTRICT = "NORTHWOOD EXAMPLE MIDDLE SCHOOL", "RIVERBEND EXAMPLE UNIFIED SCHOOL DISTRICT"
PEOPLE = ["ROE, ALEX", "POE, CASEY"]
VALUES = [SCHOOL, DISTRICT, *PEOPLE]


# ---- 2. short references to a caption party ---------------------------------------------------


def _named(text: str, values: list[str] = VALUES) -> list[str]:
    return [c.text for c in parties.named_in(text, parties.candidates(values))]


def test_the_middle_school_and_school_district_name_the_two_caption_parties():
    assert parties.resolve(ASK, VALUES).planned == [SCHOOL, DISTRICT]


@pytest.mark.parametrize(
    "text, want",
    [
        ("SROGs to Alex Roe about the injury on the middle school playground.", ["ROE, ALEX"]),
        ("RFAs to Alex Roe about what he told to the district attorney.", ["ROE, ALEX"]),
        ("RFPs to Alex Roe for the records for the school district.", ["ROE, ALEX"]),
        ("RFAs to Alex Roe, with a copy to the school district attorney.", ["ROE, ALEX"]),
        ("SROGs to Alex Roe about his duties for the district.", ["ROE, ALEX"]),
        ("RFAs to Alex Roe; send them to the school district's counsel.", ["ROE, ALEX"]),
    ],
)
def test_a_school_or_district_in_the_facts_is_never_a_party_served(text, want):
    """FALSIFIER (bug review, 11-24): each of these added the school or the
    district as a party served."""
    assert _named(text) == want


def test_a_short_reference_two_parties_share_stops():
    values = ["ALDER EXAMPLE SCHOOL DISTRICT", "BIRCH EXAMPLE SCHOOL DISTRICT", "ROE, ALEX"]
    with pytest.raises(parties.PartyUnknown, match="could be"):
        parties.resolve("Please prepare sets of discovery to the school district.", values)


def test_a_one_word_reference_another_partys_name_carries_stops():
    """FALSIFIER: "to the school" is the middle school's last word and a word of the district's name."""
    with pytest.raises(parties.PartyUnknown, match="could be"):
        _named("Please prepare sets of discovery to the school.")


def test_a_short_reference_no_party_has_stops():
    with pytest.raises(parties.PartyUnknown, match="names none"):
        parties.resolve("Please prepare sets of discovery to the high school.", VALUES)


def test_a_to_x_only_line_takes_a_short_reference():
    """FALSIFIER: the scope line was read without its "to", so it stopped as no party."""
    assert parties.resolve("Please draft RFAs to the School District only.", VALUES).planned == [DISTRICT]


# ---- 5. the notes line, 6. the ending and SMD's triage line ------------------------------------


def test_request_incomplete_is_smds_and_relays_nothing_to_the_firm():
    e = endings.ending("request_incomplete")
    assert (e.owner, e.message) == ("smd", "none") and endings.FIRM_MESSAGES[e.message] == ""


def test_smds_triage_line_for_request_incomplete_never_says_to_tell_the_requester():
    """FALSIFIER (bug review, 11-24): it shared smd_check, "... or tell the requester"."""
    step = triage.next_step("drafting", "request_incomplete") or ""
    assert step and "tell the requester" not in step
