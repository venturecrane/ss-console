"""A reply that changes filed discovery is never a new job because a "to" follows the set (second design pass, (E)).

drafting_new_ask read any words after "<a set> to" as a party, so "Correct all of the discovery to reflect that"
became a new job, and "Change the definition of YOU in each set to the owner of the truck" became a change plus
a new job. The "to" after a set names a party only when the last verb before the set makes papers (send,
prepare, draft, propound, serve) or there is none ("We need sets of discovery to the school district"). Every
party and file name is invented.
"""

from __future__ import annotations

import json

import pytest

from workspace_broker.drafting_new_ask import asks_new

FILED = [
    {
        "request_words": "Please prepare the usual discovery to Dana Roe and Roe Hauling.",
        "delivery_json": json.dumps(
            {
                "files": [
                    {"name": f"{kind} to {party}, Set One.docx", "role": "draft"}
                    for party in ("Dana Roe", "Roe Hauling")
                    for kind in ("Special Interrogatories", "Requests for Admission", "Requests for Production")
                ]
            }
        ),
    }
]


@pytest.mark.parametrize(
    "reply",
    [
        "Dana Roe owned the truck and Lee Park drove it. Correct all of the discovery to reflect that.",
        "Change the definition of YOU in each set to the owner of the truck.",
        "Please revise the special interrogatories to state that Lee Park was the driver.",
        "Fix the RFAs to say the collision was on Main Street.",
        "Update the requests for production to cover the trucking logs.",
        "Reword the SROGs directed to Roe Hauling for its employer role.",  # a filed party: a change either way
    ],
)
def test_a_change_to_filed_sets_with_a_to_after_the_set_is_not_a_new_job(reply: str) -> None:
    """FALSIFIER: drop the change-verb check in asks_new and the first two read "reflect that" and "the owner of
    the truck" as new parties."""
    assert asks_new(reply, FILED) is False


@pytest.mark.parametrize(
    "reply",
    [
        "Also prepare sets of discovery to the school district.",
        "Please send RFAs to Lee Park as well.",
        "We need sets of discovery to the school district.",  # no verb: a party, as before
        "Fix RFA 3, and please draft special interrogatories to the city.",  # the make verb governs the set
    ],
)
def test_a_set_made_for_a_new_party_is_still_a_new_job(reply: str) -> None:
    assert asks_new(reply, FILED) is True
