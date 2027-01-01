"""The matter-records contract (ADR 0102): one copy, imported by the overlay, the task runner and the workspace's agents.

* :mod:`records_contract.review_row`: the SMD review row, its digest, the root decision file.
* :mod:`records_contract.both_names`: a stored name said two ways, heard as one.
* :mod:`records_contract.batches`: how staged files split into replies.
* :mod:`records_contract.facts`: the facts block rendered from the page finder's results.
* :mod:`records_contract.limits`: what one paper of a reply may be.
* :mod:`records_contract.filing_check`: the one check before any firm document is filed.
* :mod:`records_contract.wall`: the privilege wall on an email's parties, decided by addresses alone.
* :mod:`records_contract.exhibits`: a chronology's exhibits as the firm names and numbers them.
* :mod:`records_contract.providers`: which provider a chronology's records file is, by the firm's rules.
* :mod:`records_contract.file_marks`: no mark of ours inside a Word file a kind files.
* :mod:`records_contract.changed_since`: what was changed in a paper of ours since we delivered it.
* :mod:`records_contract.first_copy`: which copy of a client's file a request's work was begun from.
* :mod:`records_contract.older_names`: what a tool or a broker verb was called before it was renamed.
* :mod:`records_contract.safe_xml`: an Office part read as XML that expands and fetches nothing.
* :mod:`records_contract.case_words`: whether a file is a Word file, by its bytes, and its words for who reads it.
* :mod:`records_contract.wordxml`: a Word file's own text, cut into its elements by the standard library alone.
* :mod:`records_contract.word_compare`: the paragraphs of a Word file, and one Word file beside another.
* :mod:`records_contract.left_out`: what a document leaves out of the Library paper it was started from, unaccounted for.
* :mod:`records_contract.money`: amounts of money as code reads them, and a total beside its parts.
* :mod:`records_contract.plan_refusals`: the one closed registry of why a seat's plan read refuses.

Stdlib only, by rule (see README.md).
"""

from records_contract import (
    batches,
    both_names,
    exhibits,
    facts,
    file_marks,
    filing_check,
    first_copy,
    limits,
    older_names,
    providers,
    review_row,
    safe_xml,
    wall,
)

__all__ = [
    "batches",
    "both_names",
    "exhibits",
    "facts",
    "file_marks",
    "filing_check",
    "first_copy",
    "limits",
    "older_names",
    "providers",
    "review_row",
    "safe_xml",
    "wall",
]
