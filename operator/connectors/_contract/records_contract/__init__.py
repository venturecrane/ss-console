"""The matter-records contract (ADR 0102): one copy, imported by the overlay and the records lane.

* :mod:`records_contract.review_row`: the SMD review row, its digest, the root decision file.
* :mod:`records_contract.batches`: how staged files split into replies.
* :mod:`records_contract.facts`: the facts block rendered from the page finder's results.
* :mod:`records_contract.replies`: a reply's sentence for each item's outcome.
* :mod:`records_contract.asked`: an item held to the request's own words.
* :mod:`records_contract.internal`: the internal papers never sent unless named.
* :mod:`records_contract.limits`: what one request may carry and cut.
* :mod:`records_contract.relate`: how a file's name relates to the record's words.
* :mod:`records_contract.whole`: whether a record names a file whole, or asks for a part of one.
* :mod:`records_contract.matters`: which matter a request's own new words name.
* :mod:`records_contract.picks`: each item's one outcome, settled by code from independent reads.
* :mod:`records_contract.filing_check`: the one check before any firm document is filed.

Stdlib only, by rule (see README.md).
"""

from records_contract import (
    asked,
    batches,
    facts,
    filing_check,
    internal,
    limits,
    matters,
    picks,
    relate,
    replies,
    review_row,
    whole,
)

__all__ = [
    "asked",
    "batches",
    "facts",
    "filing_check",
    "internal",
    "limits",
    "matters",
    "picks",
    "relate",
    "replies",
    "review_row",
    "whole",
]
