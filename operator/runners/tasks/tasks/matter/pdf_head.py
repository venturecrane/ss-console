"""Whether a file is a PDF, by its bytes, for a file whose name is no known kind.

A file the connector fetches is named as the firm listed it, often with no ".pdf" ending, so its name cannot say it is
a PDF. Its bytes can: a PDF's header (``%PDF-``) sits within its first 1024 bytes, as poppler looks for it; mupdf and
pypdf read a PDF with bytes before the header too (NULs, a text line, a byte-order mark). A name that is a known kind
(a picture, a Word file, an email) keeps its own route, whatever its bytes hold: an email can quote a PDF's header.

The one home of the rule. Standard library only: the workspace adapters load it by its path
(``document_deliverables/support/chron_records.py`` ``is_pdf``), never putting the task runner on their path.
"""

from __future__ import annotations

from pathlib import Path

HEAD = b"%PDF-"
#: How far into a file the header is looked for (poppler's own reach).
WITHIN = 1024
PDF = ".pdf"


def is_pdf(path: Path) -> bool:
    """Whether the file's first :data:`WITHIN` bytes hold a PDF header; False when it cannot be read."""
    try:
        with Path(path).open("rb") as fh:
            return HEAD in fh.read(WITHIN)
    except OSError:
        return False


def ending(path: Path, known: frozenset[str] | set[str]) -> str:
    """The file's kind by its ending, lower-cased, when that ending is one of ``known``; else ``.pdf`` when its
    bytes are a PDF's (:func:`is_pdf`), else its ending as it is (an unknown kind, or none)."""
    ext = Path(path).suffix.lower()
    return ext if ext in known else PDF if is_pdf(path) else ext


__all__ = ["HEAD", "PDF", "WITHIN", "ending", "is_pdf"]
