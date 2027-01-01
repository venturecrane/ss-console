"""A firm's Word file as text: the two forms the kinds of work read with.

They are two DECLARED forms, not one reader, because each kind's later stages
were written against its own (``policy``'s ``word`` column; wave 5 keeps both
byte for byte; one reader in document order is a later, reviewed step):

* ``paragraphs-then-rows`` (:func:`docx_text`): every paragraph, blank ones
  included, then each table row as its cells joined with `` | ``, from the
  file's bytes. The litigation kind of work and the negotiation watch (an email's
  Word attachment included).
* ``nonblank-paragraphs-then-stripped-rows`` (:func:`record_docx_text`): the
  paragraphs that carry text, then each table row with its cells stripped,
  from a path. The chronology and demand.
* :func:`cells_once_docx_text` (no policy row names it): the
  body paragraphs, then every table cell once (a merged cell repeats in
  python-docx's rows), blank lines dropped, from a path or the file's bytes. A
  hand-filed document's words (``note_by_hand``, ``drafting.filed_answers``).
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any


def docx_text(data: bytes) -> str:
    import docx

    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)


def record_docx_text(path: Path) -> str:
    import docx

    d = docx.Document(str(path))
    out = [p.text for p in d.paragraphs if p.text.strip()]
    for tb in d.tables:
        for row in tb.rows:
            out.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(out)


def cells_once_docx_text(path: Path | bytes) -> str:
    """The text of a Word file as a reader meets it: body paragraphs and every
    table cell once (a merged cell repeats in python-docx's rows). Given the
    file's bytes, those exact bytes are read (a caller that hashed them reads
    the words of what it hashed, never a second read of the path)."""
    import docx

    d = docx.Document(io.BytesIO(path) if isinstance(path, bytes) else str(path))
    out = [p.text for p in d.paragraphs]
    # The elements themselves, held: lxml keeps one proxy per live element, so
    # identity is stable while referenced (an id() of a dropped proxy is reused
    # and silently skipped most of the table here once).
    seen: set[Any] = set()
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                if c._tc in seen:
                    continue
                seen.add(c._tc)
                out.append(c.text)
    return "\n".join(s for s in out if s.strip())


#: Each declared form, by the name ``policy`` rows use.
FORMS = {"paragraphs-then-rows": docx_text, "nonblank-paragraphs-then-stripped-rows": record_docx_text}

__all__ = ["FORMS", "cells_once_docx_text", "docx_text", "record_docx_text"]
