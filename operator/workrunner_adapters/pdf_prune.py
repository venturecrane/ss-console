"""A page made ready to be copied alone: its resources cut to what it uses, its drawing left as it is.

Why (2026-12-09). A page is copied with every object its resource dictionary names, and a scanner's pages all
name one pool of every page's images: a workspace's driver was killed at 11 GB copying them page by page.
MuPDF's own sanitize (``clean_contents``, and ``save(clean=True)``) prunes that, but it does so by rewriting the
page's drawing instructions, and the rewrite moves text: it folds ``14 TL 72 700 Td`` into ``72 700 TD``,
which sets the leading to -700, so every following ``'``, ``"`` or ``T*`` line lands off the page (a real
exhibit page lost 20 characters and showed it). Here nothing is rewritten: the names the page's content
stream uses are read, and its resource dictionary (and each form's or tiling pattern's it draws, in turn)
is replaced, in the open source document only, by one holding just those names. The bytes that draw the
page are the source's own.

``carry_layers``: a cut copies pages, never the document's optional-content table (``/OCProperties``), so a
layer hidden in the source drew as visible in the cut. Each source's table is copied through the same graft
map its pages were copied through, so its layers are the cut's own copied layers, merged with any other
source's.
"""

from __future__ import annotations

import re
from typing import Any

#: The resource kinds a content stream names an entry of.
KINDS = ("XObject", "Font", "ExtGState", "ColorSpace", "Pattern", "Shading", "Properties")
_NAME = re.compile(rb"/([^\s/\[\]()<>{}%]+)")
_HEX = re.compile(r"#([0-9A-Fa-f]{2})")


def names_in(data: bytes) -> set[str]:
    """Every name a content stream spells, as written and with its #xx escapes read."""
    out: set[str] = set()
    for raw in _NAME.findall(data):
        name = raw.decode("latin-1")
        out.add(name)
        out.add(_HEX.sub(lambda m: chr(int(m.group(1), 16)), name))
    return out


def _value(doc: Any, xref: int, key: str) -> str:
    kind, value = doc.xref_get_key(xref, key)
    if kind == "string":
        return "(" + value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"
    return value


def _as_object(doc: Any, kind: str, value: str) -> int:
    """The xref of a dictionary given as a reference, or of a scratch copy of one given inline; 0 for neither."""
    if kind == "xref":
        return int(value.split()[0])
    if kind == "dict":
        scratch = doc.get_new_xref()
        doc.update_object(scratch, value)
        return scratch
    return 0


def _resources_of(doc: Any, xref: int) -> tuple[str, str]:
    """A page's /Resources, inherited from its page tree when it carries none."""
    seen = set()
    while xref and xref not in seen:
        seen.add(xref)
        kind, value = doc.xref_get_key(xref, "Resources")
        if kind != "null":
            return kind, value
        parent = doc.xref_get_key(xref, "Parent")
        xref = int(parent[1].split()[0]) if parent[0] == "xref" else 0
    return "null", "null"


def _pruned(doc: Any, kind: str, value: str, used: set[str]) -> tuple[str, list[int]]:
    """The resource dictionary holding only ``used`` names, and the xrefs of what it keeps."""
    res = _as_object(doc, kind, value)
    if not res:
        return value, []
    parts, kept = [], []
    for key in doc.xref_get_keys(res):
        if key not in KINDS:
            parts.append(f"/{key} {_value(doc, res, key)}")
            continue
        sub = _as_object(doc, *doc.xref_get_key(res, key))
        if not sub:
            parts.append(f"/{key} {_value(doc, res, key)}")
            continue
        entries = []
        for name in doc.xref_get_keys(sub):
            if name in used:
                entries.append(f"/{name} {_value(doc, sub, name)}")
                ref = doc.xref_get_key(sub, name)
                if ref[0] == "xref" and key in ("XObject", "Pattern"):
                    kept.append(int(ref[1].split()[0]))
        parts.append(f"/{key} <<{' '.join(entries)}>>")
    return "<<" + " ".join(parts) + ">>", kept


def _prune_drawn(doc: Any, xrefs: list[int], seen: set[int]) -> None:
    """Each kept form or tiling pattern's own resources cut to the names its own stream uses."""
    while xrefs:
        xref = xrefs.pop()
        if xref in seen or not doc.xref_is_stream(xref):
            continue
        seen.add(xref)
        kind, value = doc.xref_get_key(xref, "Resources")
        if kind == "null":
            continue
        resources, kept = _pruned(doc, kind, value, names_in(doc.xref_stream(xref) or b""))
        doc.xref_set_key(xref, "Resources", resources)
        xrefs.extend(kept)


def prune_page(doc: Any, page: Any) -> None:
    """``page``'s resources, in the open ``doc`` only, cut to what its content stream names; never its stream."""
    kind, value = _resources_of(doc, page.xref)
    if kind == "null":
        return
    resources, kept = _pruned(doc, kind, value, names_in(page.read_contents()))
    doc.xref_set_key(page.xref, "Resources", resources)
    _prune_drawn(doc, kept, set())


def carry_layers(pymupdf: Any, out: Any, source: Any, graft: Any) -> None:
    """``source``'s optional-content table into ``out``, through ``graft`` (the map its pages were copied
    through), merged with what ``out`` already has: its layers, the ones on and the ones off."""
    m = pymupdf.mupdf
    src_root = m.pdf_dict_get(m.pdf_trailer(m.pdf_document_from_fz_document(source.this)), m.PDF_ENUM_NAME_Root)
    table = m.pdf_dict_get(src_root, m.PDF_ENUM_NAME_OCProperties)
    if not table.m_internal:
        return
    copied = m.pdf_graft_mapped_object(graft.this, table)
    out_root = m.pdf_dict_get(m.pdf_trailer(m.pdf_document_from_fz_document(out.this)), m.PDF_ENUM_NAME_Root)
    have = m.pdf_dict_get(out_root, m.PDF_ENUM_NAME_OCProperties)
    if not have.m_internal:
        m.pdf_dict_put(out_root, m.PDF_ENUM_NAME_OCProperties, copied)
        return
    _merge(m, have, copied)


def _merge(m: Any, have: Any, more: Any) -> None:
    """``more``'s layers, and its default on and off lists, appended to ``have``'s."""
    pairs = [(m.pdf_dict_get(have, m.PDF_ENUM_NAME_OCGs), m.pdf_dict_get(more, m.PDF_ENUM_NAME_OCGs))]
    have_d, more_d = m.pdf_dict_get(have, m.PDF_ENUM_NAME_D), m.pdf_dict_get(more, m.PDF_ENUM_NAME_D)
    if have_d.m_internal and more_d.m_internal:
        for key in (m.PDF_ENUM_NAME_OFF, m.PDF_ENUM_NAME_ON):
            target = m.pdf_dict_get(have_d, key)
            if not target.m_internal:
                target = m.pdf_dict_put_array(have_d, key, 0)
            pairs.append((target, m.pdf_dict_get(more_d, key)))
    for target, extra in pairs:
        if target.m_internal and extra.m_internal:
            for i in range(m.pdf_array_len(extra)):
                m.pdf_array_push(target, m.pdf_array_get(extra, i))
