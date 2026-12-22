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
* :mod:`records_contract.wall`: the privilege wall on an email's parties, decided by addresses alone.
* :mod:`records_contract.exhibits`: a chronology's exhibits as the firm names and numbers them.
* :mod:`records_contract.providers`: which provider a chronology's records file is, by the firm's rules.
* :mod:`records_contract.file_marks`: no mark of ours inside a Word file a lane files.
* :mod:`records_contract.safe_xml`: an Office part read as XML that expands and fetches nothing.
* :mod:`records_contract.plan_refusals`: the one closed registry of why a seat's plan read refuses.
* :mod:`records_contract.page_reading`: whether a records page is read from its text layer or its image.

Stdlib only, by rule (see README.md).
"""

from records_contract import (
    asked,
    batches,
    exhibits,
    facts,
    file_marks,
    filing_check,
    internal,
    limits,
    matters,
    page_reading,
    picks,
    providers,
    relate,
    replies,
    review_row,
    safe_xml,
    wall,
    whole,
)

__all__ = [
    "asked",
    "batches",
    "exhibits",
    "facts",
    "file_marks",
    "filing_check",
    "internal",
    "limits",
    "matters",
    "page_reading",
    "picks",
    "providers",
    "relate",
    "replies",
    "review_row",
    "safe_xml",
    "wall",
    "whole",
]
