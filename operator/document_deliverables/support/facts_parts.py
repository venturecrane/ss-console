"""Every paragraph a filed Word file prints, for the facts checker (facts_question.py) and its count of what is asked
(facts_tables ``conserve``).

:func:`paragraphs` is result_sweep ``paragraphs`` (the body, its table cells and nested tables, content controls,
headers, footers, footnotes and endnotes, part by part, a highlighted placeholder left out), with one change: a text
box is its own part, ``textbox``, each of its paragraphs numbered in order, and the body paragraph that anchors it
says only its own words (result_sweep reads a text box into its anchor's text, twice where Word keeps a fallback copy,
glued to it). :func:`read` is result_check ``_changed`` on these paragraphs: a new document's every paragraph, a
revision's paragraphs its base does not hold. No name, value or document is typed in.
"""

from __future__ import annotations

import re
import zipfile
from io import BytesIO

from records_contract import word_compare, wordxml
from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs

BODY = "word/document.xml"
_FALLBACK = re.compile(r"<mc:Fallback\b.*?</mc:Fallback>", re.S)


def _text(xml: str, start: int, end: int) -> str:
    out = ""
    for r in wordxml.spans(xml, "w:r", start, end):
        run = xml[r.start : r.end]
        shown = wordxml.runs_text(run)
        out += "" if "<w:highlight" in run and word_compare._placeholder(shown) else shown
    return out


def _boxes(xml: str) -> tuple[dict[int, str], list[str]]:
    """(each body paragraph that anchors a text box, by its number, to its own words; every text box paragraph's
    text, in order), the fallback copy left out."""
    own: dict[int, str] = {}
    boxed: list[str] = []
    for n, p in enumerate(wordxml.spans(xml, "w:p"), 1):
        if "<w:txbxContent" not in xml[p.start : p.end]:
            continue
        inner = _FALLBACK.sub("", xml[p.start : p.end])
        for box in wordxml.spans(inner, "w:txbxContent"):
            boxed += [_text(inner, q.start, q.end) for q in wordxml.spans(inner, "w:p", box.start, box.end)]
        bare = inner
        for box in reversed(wordxml.spans(inner, "w:txbxContent")):
            bare = bare[: box.start] + bare[box.end :]
        own[n] = _text(bare, 0, len(bare))
    return own, boxed


def paragraphs(data: bytes | None) -> list[rs.Paragraph]:
    """Every paragraph the file prints (module doc); none for a file that is no Word file."""
    got = rs.paragraphs(data) if data else None
    if not got:
        return []
    try:
        xml = zipfile.ZipFile(BytesIO(data or b"")).read(BODY).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        return got
    if "<w:txbxContent" not in xml:
        return got
    own, boxed = _boxes(xml)
    out = [rs.Paragraph(p.part, p.n, own[p.n]) if p.part == "body" and p.n in own else p for p in got]
    return out + [rs.Paragraph("textbox", i, t) for i, t in enumerate(boxed, 1)]


def read(data: bytes, base: bytes | None) -> list[rs.Paragraph]:
    """The paragraphs to read (module doc)."""
    now = paragraphs(data)
    if base is None:
        return now
    had = {(p.part, vs.flat(p.text)) for p in paragraphs(base)}
    return [p for p in now if (p.part, vs.flat(p.text)) not in had]


__all__ = ["paragraphs", "read"]
