"""A person names a document on the list the way people do, and never gets one they did not name. Made-up firm."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.library_setup_choose import choice_of, read_acts


def _c(fid: str, matter: str, saved: str) -> dict[str, str]:
    return {"file_id": fid, "matter_id": f"m-{fid}", "matter_number": matter, "saved_on": saved, "sha256": "a" * 64}


MEMOS = [_c("f-a", "24-102", "2026-03-02"), _c("f-b", "24-117", "2026-01-09"), _c("f-c", "1003", "2025-11-20")]
ASK, TWO = (None, "refused_no_choice"), (None, "refused_two")


@pytest.mark.parametrize(
    "text, picked",
    [
        # FALSIFIER: read a date's day as a number on the list, and this makes the file from the wrong document.
        ("the one from March 2, 2026", 0),
        ("The one saved January 9", 1),
        ("the Jan. 9th one please", 1),
        ("the 20th of November 2025 one", 2),
        ("3/2/2026", 0),
        ("the one from 11/20/25", 2),
        ("2026-01-09", 1),
        ("The second one, please", 1),
        ("the 3rd", 2),
        ("Second", 1),
        ("number two", 1),
        ("Two.", 1),
        ("24-117", 1),
        ("Use 24-117.", 1),
        ("1003 please", 2),
        ("The most recent one", 0),
        ("the oldest document", 2),
        ("Yes, the one you recommend", 0),
        ("Yes, let's go with the second one. Thanks!", 1),
        ("We'd like the one saved on January 9, please", 1),
        ("no. 3", 2),
        ("Use 2. Can you have it done today?", 1),
        ("2. It has our current footer.", 1),
        ("That one's right: 2", 1),
        ("Use 2\nPat Lee\nBar No. 012345", 1),
        ("Use 2.\n\nThis email is confidential. If you are not the recipient, do not read it.", 1),
        ("#2", 1),
        ("2 is fine", 1),
        ("Hi,\n\nThe second one looks right to me.\n\nBest,\nDana", 1),
        ("Go ahead with 2", 1),
        ("I think the newest is best", 0),
        ("The one in matter 1003", 2),
        ("Use 2.\n\nThanks,\nPat Lee\n100 Main St, Suite 1\n(602) 555-0100", 1),
    ],
)
def test_the_ways_people_name_a_listed_document(text, picked):
    assert choice_of(text, MEMOS) == (picked, "")


@pytest.mark.parametrize(
    "text, answer",
    [
        ("The March 3 one", ASK),
        ("March 2, 2025", ASK),
        ("Not the second one", ASK),
        ("Don't use 2", ASK),
        ("We need this by January 9", ASK),
        ("First, thank you for doing this.", ASK),
        ("Give me a second", ASK),
        ("24-118", ASK),
        # FALSIFIER: count a name said beside anything else, and each of these makes a file nobody asked for.
        ("Anything but the second one", ASK),
        ("The first one, but let me check with Pat", ASK),
        ("The first one, but let me\ncheck with Pat", ASK),
        ("The second one, no wait", ASK),
        ("The second one, unless Pat objects", ASK),
        ("The first one - wrong format", ASK),
        ("Please avoid: the January 9 one", ASK),
        ("What is the first one for", ASK),
        ("No, 3", ASK),
        ("The second one isn't ours", ASK),
        ("no to the second one", ASK),
        ("The first one is wrong, what else do you have?", ASK),
        ("The oldest one is no good", ASK),
        ("Is the second one signed by Pat?", ASK),
        ("The second one?", ASK),
        ("Which one do you recommend?", ASK),
        ("None of these. We recommend something else", ASK),
        ("I have no recommendation", ASK),
        ("No. One of them is a draft", ASK),
        ("Let me check with Pat on January 9 and get back to you", ASK),
        ("I'm back on March 2", ASK),
        ("3/2 works for a call", ASK),
        ("the second newest", TWO),
        ("The one after the first one", ASK),
        ("The second one from the bottom", ASK),
        ("Give me 2 days", ASK),
        ("Skip number 2", ASK),
        ("Suite 3", ASK),
        ("Matter 24-117 is closed", ASK),
        ("the eighth one", (None, "refused_not_listed")),
        ("the first one or 3", ASK),
        ("2 and 3", TWO),
        ("2, the one from March 2", TWO),
        ("7", (None, "refused_not_listed")),
    ],
)
def test_what_names_nothing_on_the_list_is_asked_again(text, answer):
    assert choice_of(text, MEMOS) == answer


@pytest.mark.parametrize("text, answer", [("Yes, please.", (0, "")), ("Thanks", ASK), ("Yes, but not yet", ASK)])
def test_a_yes_to_a_list_of_one_is_that_one(text, answer):
    assert choice_of(text, MEMOS[:1]) == answer
    assert choice_of(text, MEMOS) == ASK


def test_a_date_two_documents_share_is_asked_again():
    assert choice_of("the March 2 one", [*MEMOS, _c("f-d", "1009", "2026-03-02")]) == TWO


BRIEFS = [_c("f-e", "2001", "2026-04-01"), _c("f-f", "2002", "2026-02-03")]
KINDS = [{"kind": "memo", "candidates": MEMOS}, {"kind": "mediation_brief", "candidates": BRIEFS}]
LIBRARY_LIST = {"document_class": "library", "report_json": json.dumps({"setup_outcome": "library", "kinds": KINDS})}


@pytest.mark.parametrize(
    "text, acts",
    [
        ("memos 2, briefs 1", {"memo": 1, "mediation_brief": 0}),
        ("Use the second memo and the first brief", {"memo": 1, "mediation_brief": 0}),
        ("The memo from March 2, 2026 and brief 2", {"memo": 0, "mediation_brief": 1}),
        ("the most recent memo", {"memo": 0}),
        ("memos: the one you recommend", {"memo": 0}),
        # Both kinds, one number: never the last kind alone.
        ("memos and briefs: 2", {"memo": 1, "mediation_brief": 1}),
        ("memos: 2\nbriefs: keep", {"memo": 1, "mediation_brief": -1}),
    ],
)
def test_one_line_may_answer_several_kinds(text, acts):
    got = read_acts(text, [LIBRARY_LIST])
    assert isinstance(got, list), got
    assert {a.kind: a.index for a in got} == acts


@pytest.mark.parametrize(
    "text",
    [
        "Use what you recommend for all but the memos",
        "The first and second memos",
        "Use the first for every kind, not the memos",
        "The first one for each, except the memos",
    ],
)
def test_an_exception_or_two_of_a_kind_is_asked_again(text):
    assert read_acts(text, [LIBRARY_LIST]) == ("refused_no_choice", "")


def test_a_kind_with_nothing_said_for_it_is_not_guessed():
    assert read_acts("memos, briefs", [LIBRARY_LIST]) == ("refused_no_choice", "")


@pytest.mark.parametrize("text", ["the second one", "the one from March 2"])
def test_a_choice_with_no_kind_on_a_library_list_is_asked_which_kind(text):
    assert read_acts(text, [LIBRARY_LIST]) == ("refused_which_kind", "")
