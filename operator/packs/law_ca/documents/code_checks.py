"""What code checks in a draft itself, beside the checker's advice: findings it can verify, never judge.

Each is code's own finding, like an exhibit a document names and never made: it is sent back to the
drafter for the one revision with a plain "say". What it does after that revision is the code's kind:
``HOLD`` codes keep the draft from being filed (the job waits for a person); the others are written into
the note beside the filed documents.

- ``markup_in_text``: a Word file whose visible words carry Word's own markup ("<w:t>", "&lt;w:p",
  "xml:space"). A real propounded set showed 129 such paragraphs (2026-12-07): the drafter had written the
  file's XML as text. Read from word/document.xml with the standard library: the pack may not import
  python-docx, and the step process has no promise of it (only the walled agent's python does).
- ``internal_mark_in_file``: a Word file that carries a mark of ours in ANY part (records_contract.file_marks:
  our name, domain or tools, or one of our internal ids, in the text, a field code, a header, a shape, style
  or bookmark name, or the document properties) that code cannot scrub. What code can scrub (the properties
  python-docx writes, a drawing's name, the role styles' old names) is scrubbed before filing (``job.py``),
  never sent back. A real brief carried "SMD Pleading Line Numbers" as its box's name (2026-12-09).
- ``count_short``: a kind that counts (a propounded set) gives in result.json the count of requests the
  firm asked for and the count it wrote; fewer written than asked is short. The firm's own number or range
  is the firm's word (a real request asked for 125 to 150 and got 75, 2026-12-07).
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from typing import Any

from records_contract import file_marks

#: Code's findings that keep a draft from being filed when the one revision leaves them.
HOLD = ("exhibit_not_made", "markup_in_text", "placeholder_in_paper", file_marks.CODE)
#: Visible text that is Word's markup, as python-docx would read it, once or twice escaped.
MARKUP = ("<w:", "</w:", "&lt;w:", "&lt;/w:", "xml:space")
_RUN_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")

MARKUP_SAY = (
    "The document shows Word markup (text such as <w:t> or xml:space) as visible words. Build the Word file "
    "with python-docx and put plain text in its paragraphs and table cells; never write the file's XML as text."
)
MARK_SAY = (
    "The Word file carries a mark of ours: {marks}. Build it with no mark of ours anywhere in it: never SMD, our "
    "domain, our tools or an internal id, in the text, a header, a field, or the name of a style, shape or "
    "bookmark. Name each style and shape plainly, as the firm would."
)
COUNT_SAY = (
    "The request asks for at least {asked} requests and this set has {written}. Write the set to the count "
    "the request asks for, every request numbered in order."
)


def paragraphs(data: bytes) -> list[str] | None:
    """A Word file's visible text, one string per paragraph (table cells included), or None when it is not
    a readable Word file."""
    try:
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError, OSError):
        return None
    return [html.unescape("".join(_RUN_TEXT.findall(paragraph))) for paragraph in xml.split("</w:p>")]


def markup_in(data: bytes) -> bool:
    """True when a Word file's visible text, paragraph by paragraph, holds Word markup. A file that is not
    a readable Word file is the checker's to read, not this check's."""
    return any(any(mark in text for mark in MARKUP) for text in paragraphs(data) or [])


def markup_findings(documents: list[dict[str, Any]], read: Any) -> list[dict[str, Any]]:
    """One finding per made Word file whose visible text holds markup; ``read(ref)`` gives its bytes."""
    return [
        {"file": d["name"], "request": None, "code": "markup_in_text", "rule": None, "say": MARKUP_SAY}
        for d in documents
        if str(d.get("name", "")).lower().endswith(".docx") and markup_in(read(d))
    ]


def _count(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def count_findings(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One finding per listed document that says the firm asked for more requests than it wrote. A document
    that states a count asked and no count written is short too: it cannot be shown to meet the ask."""
    out = []
    for d in listed:
        asked, written = _count(d.get("count_asked")), _count(d.get("count_written"))
        if asked is not None and (written is None or written < asked):
            say = COUNT_SAY.format(asked=asked, written=written if written is not None else "no stated count")
            out.append({"file": d["file"], "request": None, "code": "count_short", "rule": None, "say": say})
    return out


def mark_findings(documents: list[dict[str, Any]], read: Any) -> list[dict[str, Any]]:
    """One finding per made Word file or workbook that keeps a mark of ours code cannot scrub; ``read(ref)`` gives its bytes."""
    out = []
    for d in documents:
        left = file_marks.left_after_scrub(read(d)) if file_marks.is_office(str(d.get("name", ""))) else []
        if left:
            marks = "; ".join(m.line() for m in left[:3])
            say = MARK_SAY.format(marks=marks)
            out.append({"file": d["name"], "request": None, "code": file_marks.CODE, "rule": None, "say": say})
    return out
