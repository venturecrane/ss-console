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

from records_contract import set_names
from workspace_broker import drafting_revise_units as revise_units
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


def _delivery(names_roles: list[tuple[str, str]]) -> list[dict]:
    files = [{"name": n, "role": r} for n, r in names_roles]
    return [{"id": "j1", "request_words": "Please propound discovery to John Roe.",
             "delivery_json": json.dumps({"files": files})}]  # fmt: skip


#: A delivery of the three Word sets to one defendant, with the attorney notes beside them (second review, F1).
THREE_WORD = _delivery(
    [
        ("Plaintiff's Special Interrogatories, Set One - JOHN ROE (driver).docx", "draft"),
        ("Plaintiff's Requests for Admission, Set One - JOHN ROE (driver).docx", "draft"),
        ("Plaintiff's Requests for Production, Set One - JOHN ROE (driver).docx", "draft"),
        ("Check before serving.docx", "attorney_notes"),
    ]
)


@pytest.mark.parametrize(
    "reply",
    [
        "Thanks. We already served form interrogatories last month, so no need for those.",
        "Looks good. No FROGs this time.",
        "Please tighten the definitions section; we already served form interrogatories so skip those.",
        "Great work. Skip the form rogs, we sent them in March.",  # a variation: a refusal before the set
        "Form interrogatories were already served, so just the definitions need a look.",  # "already served" after
    ],
)
def test_a_set_never_filed_but_refused_is_no_new_request(reply: str) -> None:
    """Second review F1: a set named only in a negated or refusing clause is never a reason for a new job (it
    filed duplicate Word sets and lost the revision). FALSIFIER: read never-filed sets from mentions alone."""
    assert asks_new(reply, THREE_WORD) is False


@pytest.mark.parametrize(
    "reply",
    ["Can you add form rogs to these?", "Thanks. Please do FROGs too.",
     "Looks good, but we need the form interrogatories as well.", "Please prepare the F-ROGs for him as well."],
)  # fmt: skip
def test_a_word_draft_named_only_interrogatories_never_counts_as_the_form_filed(reply: str) -> None:
    """Second review F2: a filed Word draft named "Plaintiff's Interrogatories" is special interrogatories (the
    Operator never files the court's form as Word), so asking for the form on it is a new request. FALSIFIER:
    read a filed file's kind with the reply's either-set reading of the bare noun."""
    bare = _delivery(
        [
            ("Plaintiff's Interrogatories, Set One - JOHN ROE (driver).docx", "draft"),
            ("Plaintiff's Requests for Admission, Set One - JOHN ROE (driver).docx", "draft"),
            ("Check before serving.docx", "attorney_notes"),
        ]
    )
    assert asks_new(reply, bare) is True


def test_a_filed_files_kind_comes_from_what_the_job_recorded() -> None:
    """One rule (records_contract.set_names ``filed_kind``), read by the broker's filed kinds and the pack's
    revision stop alike."""
    kind = set_names.filed_kind
    assert kind("Plaintiff's Interrogatories, Set One.docx", "draft") == ("special_interrogatories",)
    assert kind("Plaintiff_s_Interrogatories_Set_One.docx") == ("special_interrogatories",)  # role defaults to draft
    assert kind("Interrogatories - ROE.pdf", "form") == ("form_interrogatories",)
    assert kind("DISC-001 for John Roe.pdf", "form") == ("form_interrogatories",)
    assert kind("Responses to Form Interrogatories, Set One.docx", "draft") == ("form_interrogatories",)
    assert kind("Check the Interrogatories before serving.docx", "attorney_notes") == ()
    assert kind("Exhibit A - Requests for Admission.pdf", "exhibit") == ()
    row = _delivery([("Plaintiff's Interrogatories - ROE.docx", "draft"), ("Interrogatories - ROE.pdf", "form")])[0]
    assert revise_units.filed_kinds(row) == {"special_interrogatories", "form_interrogatories"}
