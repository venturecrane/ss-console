"""Write the firm's measured format (``example_format.profile``) onto a document
we wrote, then say what still differs. Bytes in, bytes out; no model call.

Only a property whose effective value is not the firm's is touched, and it is
set as direct formatting on that paragraph or run, so a document already in
the firm's format comes out byte for byte the same. Each role is found in our
document exactly as ``example_format`` found it in the firm's, so the firm's
signature block spacing lands on our signature block, its table sizes on our
tables, and so on. The blank paragraphs above a line are made the firm's count:
a signed letter that spaces its signature with paragraph spacing gets no blank
lines from us, and one that uses blank lines gets them.

What this cannot write (a signature block of another line count, a role our
document lacks) stays a difference; the caller refuses the document on it.
Shared by every old-route document that was written in a house template: it
reads no kind of document, only the structure ``example_format`` measures.
"""

from __future__ import annotations

import copy
import io
import zipfile
from typing import Any

from lxml import etree

from . import example_format as F
from .example_format import W

_PPR_ORDER = ("pStyle", "keepNext", "keepLines", "numPr", "spacing", "ind", "jc")


def _ppr(p: etree._Element) -> etree._Element:
    ppr = p.find(f"{W}pPr")
    if ppr is None:
        ppr = p.makeelement(f"{W}pPr", {})
        p.insert(0, ppr)
    return ppr


def _child(parent: etree._Element, tag: str) -> etree._Element:
    el = parent.find(f"{W}{tag}")
    if el is None:
        el = parent.makeelement(f"{W}{tag}", {})
        # Schema order matters to Word: put it after what precedes it.
        before = _PPR_ORDER[: _PPR_ORDER.index(tag)] if tag in _PPR_ORDER else ()
        at = 0
        for i, kid in enumerate(parent):
            if etree.QName(kid).localname in before:
                at = i + 1
        parent.insert(at, el)
    return el


def _rpr(r: etree._Element) -> etree._Element:
    rpr = r.find(f"{W}rPr")
    if rpr is None:
        rpr = r.makeelement(f"{W}rPr", {})
        r.insert(0, rpr)
    return rpr


def _set_size(r: etree._Element, size: int) -> None:
    rpr = _rpr(r)
    for tag in ("sz", "szCs"):
        el = rpr.find(f"{W}{tag}")
        if el is None:
            el = rpr.makeelement(f"{W}{tag}", {})
            rpr.append(el)
        el.set(f"{W}val", str(size))


def _set_align(p: etree._Element, align: str) -> None:
    _child(_ppr(p), "jc").set(f"{W}val", {"justify": "both"}.get(align, align))


def _set_line(doc: F.Doc, p: etree._Element, want: dict[str, Any]) -> None:
    """The firm's spacing, indent, alignment and run size on one paragraph, where ours differs."""
    have = doc.line(p)
    if any(k in want and want[k] != have[k] for k in ("before", "after")):
        sp = _child(_ppr(p), "spacing")
        for k in ("before", "after"):
            if k in want:
                sp.set(f"{W}{k}", str(want[k]))
                sp.attrib.pop(f"{W}{k}Autospacing", None)
                sp.attrib.pop(f"{W}{k}Lines", None)
    if any(k in want and want[k] != have[k] for k in ("indent", "first")):
        ind = _child(_ppr(p), "ind")
        ind.attrib.pop(f"{W}start", None)
        ind.attrib.pop(f"{W}hanging", None)
        ind.attrib.pop(f"{W}firstLine", None)
        ind.set(f"{W}left", str(want.get("indent", have["indent"])))
        first = want.get("first", have["first"])
        if first:
            ind.set(f"{W}firstLine" if first > 0 else f"{W}hanging", str(abs(first)))
    if "align" in want and want["align"] != have["align"]:
        _set_align(p, want["align"])
    if "size" in want and have["size"] is not None and want["size"] != have["size"]:
        for r in F.text_runs(p):
            _set_size(r, want["size"])


def _blanks(doc: F.Doc, p: etree._Element, want: int) -> None:
    """Exactly ``want`` blank paragraphs directly above ``p``."""
    have = doc.blank_before(p)
    i = doc.blocks.index(p)
    for b in doc.blocks[i - have : i][want:] if have > want else []:
        b.getparent().remove(b)
        doc.blocks.remove(b)
    for _ in range(max(0, want - have)):
        blank = p.makeelement(f"{W}p", {})
        ppr = p.find(f"{W}pPr")
        if ppr is not None:
            kept = copy.deepcopy(ppr)
            for tag in ("numPr", "spacing"):
                el = kept.find(f"{W}{tag}")
                if el is not None:
                    kept.remove(el)
            blank.append(kept)
        p.addprevious(blank)
        doc.blocks.insert(doc.blocks.index(p), blank)


def _role(example: dict[str, Any], role: str) -> dict[str, Any]:
    return {k: example[f"{role}.{k}"] for k in F.LINE_PROPS if f"{role}.{k}" in example}


def _line_role(doc: F.Doc, p: etree._Element | None, want: dict[str, Any]) -> None:
    if p is None or not want:
        return
    if "blank_before" in want:
        _blanks(doc, p, int(want["blank_before"]))
    _set_line(doc, p, want)


def _tables(doc: F.Doc, example: dict[str, Any]) -> None:
    for kind, n, j, p in list(F.table_cells(doc)):
        align = F.expected(example, f"table.{kind}.col.{n}.{j}.align")
        if align is not None and (doc.styles.para(p, F.align_of) or "left") != align:
            _set_align(p, align)
        size = example.get(f"table.{kind}.size")
        if size is None:
            continue
        for r in F.text_runs(p):
            if (doc.styles.run(p, r, F.size_of) or 20) != size:
                _set_size(r, int(size))


def _exhibits(doc: F.Doc, example: dict[str, Any]) -> None:
    head = F.exhibits_head(doc)
    if head is None:
        return
    _line_role(doc, head, _role(example, "exhibits"))
    runs = F.text_runs(head)
    label = example.get("exhibits.text")
    if label and runs and F.text(head) != label and F.EXHIBITS.match(label):
        for t in runs[0].iter(f"{W}t"):
            t.text = ""
        runs[0].find(f"{W}t").text = label
        for r in runs[1:]:
            r.getparent().remove(r)
        runs = runs[:1]
    for flag, tag, on in (("bold", "b", None), ("underline", "u", "single"), ("caps", "caps", None)):
        want = example.get(f"exhibits.{flag}")
        if want is None:
            continue
        for r in runs:
            rpr = _rpr(r)
            for el in rpr.findall(f"{W}{tag}"):
                rpr.remove(el)
            el = rpr.makeelement(f"{W}{tag}", {})
            el.set(f"{W}val", (on or "1") if want else ("none" if tag == "u" else "0"))
            rpr.append(el)


def apply(blob: bytes, example: dict[str, Any]) -> bytes:
    """``blob`` with the firm's format written onto every role it shows."""
    doc = F.Doc.read(blob)
    _tables(doc, example)
    body_want = {
        k: example[f"body.{k}"] for k in ("before", "after", "align", "size", "first") if f"body.{k}" in example
    }
    for p in F.body_paragraphs(doc) if body_want else []:
        _set_line(doc, p, body_want)
    at = doc.find(F.SALUTATION)
    _line_role(doc, doc.blocks[at] if at is not None else None, _role(example, "salutation"))
    lines, initials = F.sign_lines(doc)
    for n, p in enumerate(lines):
        _line_role(doc, p, _role(example, f"sign.{n}"))
    _line_role(doc, initials, _role(example, "initials"))
    _exhibits(doc, example)
    return _repack(blob, etree.tostring(doc.root, xml_declaration=True, encoding="UTF-8", standalone=True))


def _repack(blob: bytes, document: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            dst.writestr(info, document if info.filename == F.DOCUMENT else src.read(info.filename))
    return out.getvalue()


def follow(blob: bytes, example_blob: bytes) -> tuple[bytes, list[str]]:
    """(our document in the firm's format, what still differs). An empty list is the pass."""
    example = F.profile(example_blob)
    made = apply(blob, example)
    return made, F.differences(example, F.profile(made))


__all__ = ["apply", "follow"]
