"""Pulled files the extractor could not open because they are password-protected.

A password-protected PDF arrives intact (the bytes and hash match) and then
yields nothing: pypdf reports it was "not decrypted" and the extract stage
records that as the file's error. No unit can own a file with no text, so
before 2026-10-22 it reached the orphans decision as unexplained residue and
held the whole run (one large chronology, matter 299007, an emailed
"Hospital Encounters" PDF). The same class held another matter in August.

The reason is a measured fact about the file, not a judgement about its
content, so it is disclosed rather than held: the orphans decision explains
it with ``REASON`` and the Records Reviewed and Limitations section names it
to the reader. ``covered.covered_sets`` still counts it uncovered, so an
update reads it once the firm supplies the password.

Only the password class is explained here. Any other extract error (a broken
file, an unhandled type) stays residue and holds, because those are ours to
look at before a client reads that a document was skipped.
"""

from __future__ import annotations

from typing import Any

REASON = "password-protected; it could not be opened without the password"


class Locked(ValueError):
    """A PDF a reader opened and found locked with a password. Its message is
    ``REASON``, which is what a file's recorded error then says."""

    def __init__(self) -> None:
        super().__init__(REASON)


def locked(doc: Any) -> bool:
    """True for an open pymupdf document that needs a password an empty one
    does not satisfy. pymupdf opens such a file without complaint, reports its
    page count, and raises "document closed or encrypted" only when a page is
    touched, so every reader of a firm's file asks this before its first page.
    Encryption against editing alone opens with no password and is not locked."""
    return bool(doc.needs_pass) and not doc.authenticate("")


def refuse_locked(doc: Any) -> None:
    """Raise ``Locked`` when `doc` is locked; otherwise nothing. Closing the
    document stays the caller's (its ``with`` or ``finally``)."""
    if locked(doc):
        raise Locked()
