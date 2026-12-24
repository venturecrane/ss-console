"""Whether a library BASE shows another matter's data in what a reader sees (2026-12-23).

WHY. The filing check's reset (``borrowed.reset``) removes a file's hidden data and LOCKS every field that reads it,
so the words a field or a bound content control shows stay as they are. A draft's displayed field is excused when
the same field in the firm's accepted library base shows the same words (``borrowed._base_shown``). So a base that
itself shows a former client's name in such a field would, once cleaned, lock that name in and excuse it in every
draft. This decides it from the file alone, by structure, with no list of names:

* a field or bound control SHOWS words when its visible result is not empty (``borrowed._shown``, the filing check's
  own reader of fields and bound controls in every story part: body, headers, footers, notes, the glossary);
* the words are another matter's data when they hold a case-system id (``borrowed.CASE_ID``), or equal (folded for
  case and white space) a value the file keeps where a case system keeps a matter's data: its custom properties,
  custom XML data or document variables (``borrowed._pairs``, every part but the core and application properties).

WHAT IT CANNOT CATCH. A matter's words shown from a DESCRIBING property (the title, subject or company), which a
firm also uses for its own name and its form titles, so equality there decides nothing; a field result left from a
property since emptied or overwritten (the words match nothing the file holds); and words typed, not shown by a
field (the base makers' judges and the root writer's no-client-text check read those). :func:`shows_text` counts
the first two as a fact, so a reader can judge them.

Read the same everywhere: the base makers refuse such a file (``jobs.library_setup``), the re-clean leaves it
untouched (``establish_intake.library_reclean``), and the held-file report counts it
(``workrunner_adapters.stock_hidden``, which sends this module's source to the seat). Stdlib only.
"""

from __future__ import annotations

from records_contract import borrowed

CODE = "shows_removed_data"


def _words(data: bytes) -> tuple[set[str], set[str]]:
    """(the folded words each reading field and bound control shows, the folded values of the file's matter stores)."""
    read = borrowed._parts(data)  # the filing check's own package reader
    if read is None:
        return set(), set()
    parts = read[1]
    shows = {w for _kind, _reads, w in borrowed._shown(parts) if w}
    kept = (borrowed.CORE, borrowed.APP)
    matter = {borrowed._fold(v) for p, _k, v in borrowed._pairs(parts) if p not in kept}
    return shows, matter - {""}


def shows_text(data: bytes) -> bool:
    """Whether any reading field or bound content control of ``data`` shows words."""
    return bool(_words(data)[0])


def shows_removed(data: bytes) -> bool:
    """Whether a reading field or bound content control of ``data`` shows another matter's data (module doc)."""
    shows, matter = _words(data)
    return any(borrowed.CASE_ID.search(w) or w in matter for w in shows)


__all__ = ["CODE", "shows_removed", "shows_text"]
