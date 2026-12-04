"""Every word of a Word package, in order: the proof a formatting change
changed no word.

``sequence`` reads every XML part of the package and, inside each in document
order, every piece of text Word shows or keeps: ``w:t`` (the text), ``w:delText``
(deleted text a tracked change keeps), ``w:instrText`` (a field's code), and
the characters that are not text but place it (a tab, a break, a carriage
return, a symbol, a hard or soft hyphen). ``same_words`` holds two packages to
the same sequence, part by part, with zero tolerance: one letter, one tab or one
break different is a difference, and the formatting revision is not filed.

A tab stop's definition (``w:tabs/w:tab`` in paragraph properties) is layout,
not text, and is not read.
"""

from __future__ import annotations

import io
import zipfile

from lxml import etree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_TEXT = {f"{_W}t": "t", f"{_W}delText": "delText", f"{_W}instrText": "instrText"}
_MARKS = {
    f"{_W}tab": "tab",
    f"{_W}br": "br",
    f"{_W}cr": "cr",
    f"{_W}ptab": "ptab",
    f"{_W}sym": "sym",
    f"{_W}noBreakHyphen": "noBreakHyphen",
    f"{_W}softHyphen": "softHyphen",
}
Token = tuple[str, str]


def _tokens(root: etree._Element) -> list[Token]:
    out: list[Token] = []
    for el in root.iter():
        tag = el.tag
        if not isinstance(tag, str):
            continue
        if tag in _TEXT:
            out.append((_TEXT[tag], el.text or ""))
        elif tag in _MARKS:
            parent = el.getparent()
            if tag == f"{_W}tab" and parent is not None and parent.tag == f"{_W}tabs":
                continue  # a tab stop's definition, not a tab character
            attrs = "|".join(f"{etree.QName(k).localname}={v}" for k, v in sorted(el.attrib.items()))
            out.append((_MARKS[tag], attrs))
    return out


def sequence(blob: bytes) -> dict[str, list[Token]]:
    """Each XML part's text and text marks, in order; a part with none is left out."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    out: dict[str, list[Token]] = {}
    for name in sorted(z.namelist()):
        if not name.endswith(".xml"):
            continue
        try:
            root = etree.fromstring(z.read(name))
        except etree.XMLSyntaxError:
            out[name] = [("unreadable", name)]
            continue
        got = _tokens(root)
        if got:
            out[name] = got
    return out


def same_words(filed: bytes, revised: bytes) -> list[str]:
    """Where the revised package's words differ from the filed one's; empty
    is the proof that no word, tab or break changed anywhere."""
    a, b = sequence(filed), sequence(revised)
    out: list[str] = []
    for part in sorted(set(a) | set(b)):
        x, y = a.get(part, []), b.get(part, [])
        if x == y:
            continue
        at = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
        was = x[at] if at < len(x) else ("end", "")
        now = y[at] if at < len(y) else ("end", "")
        out.append(f"{part}: piece {at + 1} was {was[0]} {was[1][:40]!r}, is {now[0]} {now[1][:40]!r}")
    return out


__all__ = ["same_words", "sequence"]
