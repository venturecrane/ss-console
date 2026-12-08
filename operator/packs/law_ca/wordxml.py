"""A Word file's own text, read and written by code with the standard library only.

The pack may not import python-docx, and code owns what a document it changes says. So a Word file is
handled as its ``word/document.xml``: cut into elements by their tags (``spans``), its words read from its
text runs (``text_of``), the part replaced whole while every other part of the package is copied as it was
(``with_xml``), and a change proven to have moved nothing outside the spans it was allowed to change
(``outside_unchanged``). A revision of a delivered document (documents/revise) works this way; the
chronology's table (chronology/table.py) reads its Word file the same way with its own copy of these, the
same rules (``spans`` with the fix for an element lost when a tag of the same prefix followed its closing tag).
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass

DOCUMENT = "word/document.xml"
TEXT_RUN = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:t(?:\s[^>]*)?/>")


class WordError(ValueError):
    """Not a Word file code can read."""


@dataclass(frozen=True)
class Span:
    start: int
    end: int


def _opens(xml: str, tag: str, at: int) -> bool:
    nxt = xml[at + len(tag) + 1 : at + len(tag) + 2]
    return nxt in (">", " ", "/", "\t", "\n", "\r")


def spans(xml: str, tag: str, start: int = 0, end: int | None = None) -> list[Span]:
    """The outermost ``<tag>`` elements between ``start`` and ``end``; nested ones stay inside their parent."""
    end = len(xml) if end is None else end
    out: list[Span] = []
    depth, here, open_at = 0, start, -1
    opener, closer = f"<{tag}", f"</{tag}>"
    while True:
        o = xml.find(opener, here, end)
        c = xml.find(closer, here, end)
        if o != -1 and (c == -1 or o < c) and not _opens(xml, tag, o):
            # Another tag that starts with this one's name (<w:pPr> or <w:proofErr> for <w:p>). Skipped only
            # when it comes before the next closer: skipping one that comes after it skipped the closer too,
            # and lost the element (the body's last paragraph before <w:pgMar>; a cell's paragraphs on each
            # side of a proofing mark, read as one line).
            here = o + len(opener)
            continue
        if c == -1 and o == -1:
            return out
        if o != -1 and (c == -1 or o < c):
            gt = xml.index(">", o)
            if xml[gt - 1] == "/":  # an empty element: a whole one at this depth
                if depth == 0:
                    out.append(Span(o, gt + 1))
                here = gt + 1
                continue
            if depth == 0:
                open_at = o
            depth += 1
            here = gt + 1
            continue
        depth -= 1
        here = c + len(closer)
        if depth == 0 and open_at != -1:
            out.append(Span(open_at, here))
            open_at = -1


def first(xml: str, tag: str) -> str:
    """The first ``<tag>`` element's bytes, or "" when there is none."""
    found = spans(xml, tag)
    return xml[found[0].start : found[0].end] if found else ""


def runs_text(xml: str) -> str:
    """The words of the text runs in ``xml``, as one line."""
    return html.unescape("".join(m.group(1) or "" for m in TEXT_RUN.finditer(xml)))


def text_of(xml: str) -> str:
    """An element's visible words: its paragraphs' text runs, one line per paragraph."""
    paragraphs = spans(xml, "w:p") or [Span(0, len(xml))]
    return "\n".join(runs_text(xml[p.start : p.end]) for p in paragraphs)


def read_xml(docx: bytes) -> str:
    try:
        return zipfile.ZipFile(io.BytesIO(docx)).read(DOCUMENT).decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as exc:
        raise WordError(f"not a readable Word file: {exc}") from exc


def parts_of(docx: bytes) -> dict[str, bytes]:
    """Every part of the package by name, ``word/document.xml`` included."""
    try:
        source = zipfile.ZipFile(io.BytesIO(docx))
        return {info.filename: source.read(info.filename) for info in source.infolist()}
    except zipfile.BadZipFile as exc:
        raise WordError(f"not a readable Word file: {exc}") from exc


def with_xml(docx: bytes, xml: str) -> bytes:
    """The Word file with its document.xml replaced; every other part copied as it was."""
    source = zipfile.ZipFile(io.BytesIO(docx))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            data = xml.encode("utf-8") if info.filename == DOCUMENT else source.read(info.filename)
            out.writestr(info, data)
    return buffer.getvalue()


def outside_unchanged(before: str, after: str, pairs: Sequence[tuple[Span, Span]]) -> bool:
    """Whether ``after`` is ``before`` with only the paired spans changed.

    ``pairs`` are (span in before, span in after), in document order and not overlapping. Every byte between
    consecutive spans, before the first and after the last, must be identical; what is inside them is the
    caller's to judge.
    """
    b = a = 0
    for was, now in pairs:
        if was.start < b or now.start < a or before[b : was.start] != after[a : now.start]:
            return False
        b, a = was.end, now.end
    return before[b:] == after[a:]
