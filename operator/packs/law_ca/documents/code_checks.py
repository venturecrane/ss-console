"""A Word file's visible text as code reads it, and the marks of ours that text may not carry.

- ``markup_in``: visible words that are Word's own markup ("<w:t>", "&lt;w:p", "xml:space"), or a fill mark left
  as words. A real propounded set showed 129 such paragraphs (2026-12-07). Read from word/document.xml with the
  standard library: the pack may not import python-docx.
- ``ids_in``: one of our own ids in the visible words: a case system file id (a GUID, or the 24-character hex the
  seat lays matter files out under), a sha256 or a prefix of one, a job id (a ULID). A real index of exhibits
  carried 15 file-id prefixes into the firm's document (2026-12-09).
"""

from __future__ import annotations

import html
import io
import re
import zipfile


from packs.law_ca.documents import rendered, word_parts

#: Visible text that is Word's markup, as python-docx would read it, once or twice escaped.
#: And a fill mark never filled: [[SERVED n]] or [[COPY file | n]] left as words.
MARKUP = ("<w:", "</w:", "&lt;w:", "&lt;/w:", "xml:space")
#: A fill mark as written: [[SERVED n]] or [[COPY file | n]], any spacing or case.
MARK = re.compile(r"(?i)\[\[\s*(SERVED|COPY)\s+([^\]]*?)\s*\]\]")
_RUN_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")

#: Our own ids as the runner and the seat write them, as whole words. A hex or ULID word must mix letters and
#: digits, so a Bates number, a date or a word in capitals is never one.
INTERNAL_ID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
    r"|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12,64}\b"
    r"|\b(?=[0-9A-Z]*[A-Z])(?=[0-9A-Z]*[0-9])[0-7][0-9A-HJKMNP-TV-Z]{25}\b"
)


def paragraphs(data: bytes) -> list[str] | None:
    """A Word file's visible text, one string per paragraph (table cells included), or None when it is not
    a readable Word file. A numbered paragraph's text starts with the label Word shows for it (rendered.py:
    a request numbered "REQUEST FOR ADMISSION NO. 1:" by its list, not typed), then a tab."""
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
        xml = parts.read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError, OSError):
        return None
    numbering = word_parts.part(parts, rendered.PART)  # the one guarded reader: refused when unsafe
    chunks = xml.split("</w:p>")
    lists = rendered.levels(numbering)
    shown = rendered.labels((rendered.chunk_key(c) for c in chunks), lists) if lists else [None] * len(chunks)
    out = []
    for chunk, label in zip(chunks, shown, strict=True):
        words = html.unescape("".join(_RUN_TEXT.findall(chunk)))
        out.append(f"{label.text}{rendered.GAP}{words}" if label is not None else words)
    return out


def markup_in(data: bytes) -> bool:
    """True when a Word file's visible text, paragraph by paragraph, holds Word markup. A file that is not
    a readable Word file is the checker's to read, not this check's."""
    return any(any(mark in text for mark in MARKUP) or MARK.search(text) for text in paragraphs(data) or [])


def ids_in(data: bytes) -> list[str]:
    """Every internal id in a Word file's visible text, in order; none for a file that is not readable."""
    return [m.group(0) for text in paragraphs(data) or [] for m in INTERNAL_ID.finditer(text)]
