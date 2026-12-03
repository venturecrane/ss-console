"""A stable fingerprint per unit of a read paper, so a later change can tell
which units staff edited after the paper was filed.

A unit is a numbered item (keyed as filed: "4", "2.1") or a region that holds
blocks ("caption", "title", "ident", "front", "definitions", "instructions",
"closing", "declaration", "verification", "index", "service", "notes"). Its
fingerprint is a hash of what its Word blocks print and how they are laid out:
per paragraph, its paragraph properties and its runs' text with each run's
properties; per table row, the row's and each cell's properties and the cell
paragraphs the same way.

What Word changes without anyone editing is left out, so the same paper
saved again hashes the same: the revision-session ids (``w:rsid*``), the
paragraph ids (``w14:paraId``, ``w14:textId``), bookmarks, comment anchors and
proofing marks, how the text is split into runs (neighbouring runs that look
the same are one), and where the unit sits (a paragraph added in another unit
moves every block id after it, and changes no other unit's fingerprint).

Pure: the paper and the file it was read from in, the fingerprints out.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod
from .model import Paper

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_ID = re.compile(r"^(?:p|t)(\d+)(?:\.(x|r)(\d+))?$")
#: Attributes Word rewrites on a save that changes nothing a reader sees: the
#: revision-session and paragraph ids, and a relationship id (``r:id``), which
#: Word renumbers when it rewrites the package's relationships.
_VOLATILE = re.compile(
    r"\}(?:rsid\w*|paraId|textId)$|^\{http://schemas\.openxmlformats\.org/officeDocument/2006/relationships\}id$"
)
#: Run content that is not text and not layout: skipped.
_SKIP = {f"{_W}rPr", f"{_W}lastRenderedPageBreak", f"{_W}commentReference"}


class NotThisFile(ValueError):
    """A block of the paper is not in the file given."""


def _props(el: Any) -> str:
    """``el`` (a pPr, rPr, trPr or tcPr) as canonical XML, volatile attributes
    dropped; exclusive, so a namespace Word declares on the document root and
    the element never uses changes nothing."""
    if el is None:
        return ""
    from lxml import etree

    clean = etree.fromstring(etree.tostring(el))
    for x in clean.iter():
        for k in [k for k in x.attrib if _VOLATILE.search(k)]:
            del x.attrib[k]
    return etree.tostring(clean, method="c14n", exclusive=True).decode()


def _content(run: Any) -> str:
    out = []
    for c in run:
        if c.tag == f"{_W}t":
            out.append(c.text or "")
        elif c.tag == f"{_W}tab":
            out.append("\t")
        elif c.tag in (f"{_W}br", f"{_W}cr"):
            out.append("\n")
        elif c.tag == f"{_W}instrText":
            out.append(f"{{field:{c.text or ''}}}")
        elif c.tag not in _SKIP:
            out.append(f"{{{c.tag.rsplit('}', 1)[-1]}}}")
    return "".join(out)


def paragraph(p: Any) -> list[Any]:
    """One paragraph's fingerprint: its properties, then (run properties, text)
    with neighbouring runs of the same properties joined. Runs in a text box
    anchored here are the box's own blocks, not this paragraph's."""
    runs: list[list[str]] = []
    for r in p.iter(f"{_W}r"):
        if blocks_mod._in_box(r, p):
            continue
        look, text = _props(r.find(f"{_W}rPr")), _content(r)
        if not text:
            continue
        if runs and runs[-1][0] == look:
            runs[-1][1] += text
        else:
            runs.append([look, text])
    ppr = p.find(f"{_W}pPr")
    return [_props(ppr), runs]


def _row(tr: Any) -> list[Any]:
    cells = [[_props(tc.find(f"{_W}tcPr")), [paragraph(p) for p in tc.iter(f"{_W}p")]] for tc in tr.iter(f"{_W}tc")]
    return [_props(tr.find(f"{_W}trPr")), cells]


def _block(body: list[Any], bid: str) -> list[Any]:
    m = _ID.match(bid)
    if m is None or int(m.group(1)) >= len(body):
        raise NotThisFile(f"no block {bid} in the file")
    top = body[int(m.group(1))]
    if m.group(2) is None:
        return paragraph(top)
    k = int(m.group(3))
    found = blocks_mod._textboxes(top) if m.group(2) == "x" else list(top.iterchildren(f"{_W}tr"))
    if k >= len(found):
        raise NotThisFile(f"no block {bid} in the file")
    return paragraph(found[k]) if m.group(2) == "x" else _row(found[k])


def units(paper: Paper) -> dict[str, list[str]]:
    """Each unit's block ids, in order; a region with no blocks is no unit."""
    out: dict[str, list[str]] = {}
    for reg in (paper.caption, paper.title, paper.ident, paper.front, paper.definitions_region, paper.instructions):
        out[reg.name] = list(reg.ids)
    for it in paper.items:
        out[it.key] = list(it.ids)
    out["closing"] = list(paper.closing.ids)
    out["declaration"] = list(paper.declaration.ids) if paper.declaration else []
    for reg in (paper.verification, paper.index, paper.service, paper.notes):
        out[reg.name] = list(reg.ids)
    return {k: v for k, v in out.items() if v}


def fingerprints(paper: Paper, source: Path | bytes) -> dict[str, str]:
    """Each unit's fingerprint (a sha256 hex digest), by unit. ``NotThisFile``
    when any block of the paper is missing from ``source`` or reads there as
    other words: the paper was not read from this file."""
    import docx

    blob = source if isinstance(source, bytes) else Path(source).read_bytes()
    doc = docx.Document(io.BytesIO(blob))
    there = {b.id: b.text for b in blocks_mod.from_document(doc)}
    for b in paper.blocks:
        if there.get(b.id) != b.text:
            raise NotThisFile(f"block {b.id} is not in the file as the paper read it")
    body = list(doc.element.body)
    return {
        name: hashlib.sha256(json.dumps([_block(body, b) for b in ids]).encode()).hexdigest()
        for name, ids in units(paper).items()
    }


def of_file(source: Path | bytes) -> dict[str, str] | None:
    """A filed version's fingerprints, read from the file itself; None when it
    is not a Word file or the reader does not read it as a paper (nothing to
    compare a later change to). Never raises for what it cannot read: filing
    calls it after the version is proven."""
    import zipfile

    import docx

    from . import read as read_mod

    blob = source if isinstance(source, bytes) else Path(source).read_bytes()
    if not zipfile.is_zipfile(io.BytesIO(blob)):
        return None
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if "word/document.xml" not in z.namelist():
            return None
    got = read_mod.read(blocks_mod.from_document(docx.Document(io.BytesIO(blob))))
    return fingerprints(got, blob) if isinstance(got, Paper) else None


__all__ = ["NotThisFile", "fingerprints", "of_file", "paragraph", "units"]
