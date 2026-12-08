"""The matter-records contract (ADR 0102): one copy, imported by the overlay and the records lane.

* :mod:`records_contract.review_row`: the SMD review row, its digest, the root decision file.
* :mod:`records_contract.batches`: how staged files split into replies.
* :mod:`records_contract.facts`: the facts block rendered from the page finder's results.
* :mod:`records_contract.replies`: a reply's sentence for each item's outcome.
* :mod:`records_contract.asked`: an item held to the request's own words.
* :mod:`records_contract.internal`: the internal papers never sent unless named.
* :mod:`records_contract.limits`: what one request may carry and cut.
* :mod:`records_contract.relate`: how a file's name relates to the record's words.

Stdlib only, by rule (see README.md).
"""

from records_contract import asked, batches, facts, internal, limits, relate, replies, review_row

__all__ = ["asked", "batches", "facts", "internal", "limits", "relate", "replies", "review_row"]
