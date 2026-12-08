"""Two false holds in the negotiation watch (2026-12-07). A read of its 118 held items found seven real events it
refused to enter: an amount written the short way ("15k" for $15,000.00) held as "not printed in the
document", and a carrier letter sending a policy-limits tender (and written confirmations of a settlement
reached by phone) held by review check 1 as a recital. Every name, number and date here is invented.
"""

from __future__ import annotations

import pytest

from jobs.negotiation import offer_check
from jobs.proof import checks

# -- 1. an amount the document writes the short way ---------------------------------------------------------


def _held(amount: float, text: str) -> list[str]:
    return offer_check.code_reasons({"amount": amount}, text, None)


@pytest.mark.parametrize(
    "text",
    [
        "We can offer 15k to resolve all claims.",
        "Our client authorizes 15K, new money.",
        "Offer: $15k inclusive of liens.",
        "We are at 15 k and no higher.",
        "The offer is 15,000.",
        "The offer is 15000.",
        "The offer is $15,000.00.",
        "The offer is 15 000.",
    ],
)
def test_fifteen_thousand_written_any_way_people_write_it_is_printed(text: str) -> None:
    assert _held(15_000, text) == []


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (1_500_000, "The carrier tenders its 1.5M limit."),
        (1_500_000, "We will accept $1.5 million."),
        (1_500_000, "Authority is 1.5 mil."),
        (1_500, "A nuisance offer of 1.5k."),
        (150_000, "The demand stands at 150k."),
    ],
)
def test_short_forms_carry_their_own_value(amount: float, text: str) -> None:
    assert _held(amount, text) == []


@pytest.mark.parametrize(
    "text",
    [
        "The demand stands at 150k.",
        "A nuisance offer of 1.5k.",
        "The carrier tenders its 1.5M limit.",
        "Weight of the vehicle: 15 kg of cargo was lost.",
        "Claim 15-000 was opened.",
    ],
)
def test_a_short_form_never_passes_a_different_amount(text: str) -> None:
    assert _held(15_000, text) == ["the amount $15,000.00 is not printed in the document"]


def test_the_shared_money_reader_used_by_other_lanes_is_unchanged() -> None:
    # The short forms are the watch's own: a demand or a draft's figure check still reads only what it read.
    assert checks.money_in_sources("We can offer 15k.") == set()


# -- 2. review check 1: a document that sends, accepts or confirms the offer is the offer ----------------------

#: Made-up documents for both sides of the rule; the review prompt must tell them apart.
TENDER = (
    "December 1, 2026. Re: our insured, claim 77-1. In response to your demand, enclosed please find our "
    "tender of the $15,000 policy limit and a release for your client's signature."
)
CONFIRMATION = (
    "December 2, 2026. This confirms the settlement we reached by phone today: $40,000, inclusive of all "
    "liens, in exchange for a full release."
)
LIENHOLDER = (
    "December 3, 2026. To: Valley Health Lien Recovery. From: our firm. The carrier offered $15,000 on "
    "October 7; please reduce your lien accordingly."
)
CHAIN = (
    "From: adjuster. Sent: December 4, 2026. Following up on the file. > On October 7 you wrote: our offer "
    "is $15,000. We have nothing new to add."
)


def test_check_1_says_a_document_that_sends_accepts_or_confirms_the_offer_is_the_offer() -> None:
    rule = offer_check.SYSTEM.split("\n2. Amount.")[0]
    for words in ("transmits", "encloses", "accepts", "confirms", "on its own date"):
        assert words in rule, words


def test_check_1_still_fails_a_recital_in_passing_the_firms_own_letter_and_a_lienholders() -> None:
    rule = offer_check.SYSTEM.split("\n2. Amount.")[0]
    assert "refers back to an earlier offer" in rule  # the email chain quoting an old offer
    assert "A letter the firm wrote (to anyone)" in rule and "lienholder" in rule  # the firm's lienholder letter
    assert "only recites an earlier offer second-hand, fails" not in rule  # the words that held TENDER


@pytest.mark.parametrize("doc", [TENDER, CONFIRMATION, LIENHOLDER, CHAIN])
def test_the_fixtures_print_their_amounts_so_only_the_review_decides_them(doc: str) -> None:
    amount = 40_000 if doc is CONFIRMATION else 15_000
    assert _held(amount, doc) == []
