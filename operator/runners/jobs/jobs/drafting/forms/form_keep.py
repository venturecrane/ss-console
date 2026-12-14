"""A filled form keeps only the form (2026-12-14): an allowlist, not a blocklist.

A firm's served copy is the blank a new set is filled on, so whatever else
that copy carries would ride into the new filing: a button, stamp, note or
link printing or holding the served matter's text, a script, an attached or
embedded file, a bookmark title, a thumbnail, an undrawn picture in the page's
resources, a widget's pressed or rollover look, a field's default or rich-text
value, the document's properties. Three reviews found three rounds of such
misses in lists of things to remove, so every dictionary that reaches the
filled form is rebuilt from the keys this form needs, and nothing else:

* the catalogue: Type, Pages, AcroForm, Lang, MarkInfo, StructTreeRoot, and
  OCProperties only when a kept page's content marks optional content;
* each page: Type, Parent, Resources, Contents, MediaBox, CropBox, Rotate,
  Annots, Group, StructParents, Tabs; its /Annots exactly the kept widgets
  (links removed with ``delete_link``); its resources' XObjects only those its
  content draws (and theirs, down);
* each kept widget and each field-tree node that leads to one: the keys of a
  field and its look (``FIELD_KEYS``), its appearance the normal one only
  (/AP /N; a checkbox keeps its /N state dictionary), its /MK colours and
  check character; no default value, rich value, tooltip or rich style;
* the AcroForm: Fields, DA, DR, Q and NeedAppearances false (a viewer shows
  the appearances drawn from the values written); DR's fonts only those a
  kept DA names;
* the document information and XMP: none;
* then ``form_clean.strip_active`` (no action or script at any depth), and
  every reference to an annotation that was dropped (a structure element's
  /OBJR) is set null, so saving with garbage collection (``form_fill.save``)
  leaves no object nothing in the form refers to.

Pure code over an open PyMuPDF document; no model call, no network.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .form_clean import Name, Raw, Ref, acroform, drop_links, dump, parse, prune_fields, strip_active

CATALOGUE_KEYS = ("Type", "Pages", "AcroForm", "Lang", "MarkInfo", "StructTreeRoot")
PAGE_KEYS = (
    "Type", "Parent", "Resources", "Contents", "MediaBox", "CropBox", "Rotate", "Annots", "Group",
    "StructParents", "Tabs",
)  # fmt: skip
#: A kept widget's and field node's keys: what the field is and how it looks.
FIELD_KEYS = (
    "Type", "Subtype", "Rect", "F", "P", "AP", "AS", "DA", "Q", "MK", "BS", "Border", "H", "FT", "Ff", "T", "V",
    "Parent", "Kids", "MaxLen", "Opt", "StructParent",
)  # fmt: skip
MK_KEYS = ("BC", "BG", "CA", "R")
ACROFORM_KEYS = ("Fields", "DA", "DR", "Q")
ANNOT_SUBTYPES = frozenset(
    {
        "Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight", "Underline",
        "Squiggly", "StrikeOut", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound", "Movie", "Widget",
        "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "Redact", "RichMedia", "Projection",
    }
)  # fmt: skip
_DO = re.compile(r"/([^\s/\[\]()<>{}%]+)\s+Do\b")
_TF = re.compile(r"/([^\s/\[\]()<>{}%]+)\s+[-\d.]+\s+Tf\b")


def _obj(doc: Any, x: int) -> Any:
    try:
        return parse(doc.xref_object(x, compressed=True))
    except (IndexError, ValueError):
        return None


def _put(doc: Any, x: int, old: Any, new: dict[str, Any]) -> None:
    """Dictionary object ``x`` (or a stream's dictionary) set to ``new``."""
    if new == old:
        return
    if not doc.xref_is_stream(x):
        doc.update_object(x, dump(new))
        return
    for k in old:
        if k not in new:
            doc.xref_set_key(x, k, "null")
        elif new[k] != old[k]:
            doc.xref_set_key(x, k, dump(new[k]))


def _keep(doc: Any, x: int, keys: Iterable[str]) -> dict[str, Any]:
    obj = _obj(doc, x)
    if not isinstance(obj, dict):
        return {}
    allowed = set(keys)
    new = {k: v for k, v in obj.items() if k in allowed}
    _put(doc, x, obj, new)
    return new


def _value(doc: Any, v: Any) -> Any:
    return _obj(doc, v[0]) if isinstance(v, Ref) else v


def _set_entry(doc: Any, holder: int, key: str, value: dict[str, Any]) -> None:
    """``holder``'s entry ``key`` set to ``value``: in the object it refers to
    when the entry is a reference, else in place."""
    kind, ref = doc.xref_get_key(holder, key)
    if kind == "xref":
        x = int(ref.split()[0])
        _put(doc, x, _obj(doc, x), value)
    else:
        doc.xref_set_key(holder, key, dump(value))


# -- pages and what they draw ------------------------------------------------------


def _drawn(content: bytes) -> set[str]:
    return set(_DO.findall(content.decode("latin-1")))


def _prune_xobjects(doc: Any, holder: int, content: bytes, seen: set[int]) -> None:
    """``holder``'s resources keep only the XObjects ``content`` draws; each
    kept form XObject's own resources the same, down."""
    kind, _ = doc.xref_get_key(holder, "Resources")
    if kind == "null":
        return
    res = _value(doc, parse(doc.xref_get_key(holder, "Resources")[1]))
    if not isinstance(res, dict) or "XObject" not in res:
        return
    xobjects = _value(doc, res["XObject"])
    if not isinstance(xobjects, dict):
        return
    drawn = _drawn(content)
    kept = {k: v for k, v in xobjects.items() if k in drawn}
    res_holder = int(doc.xref_get_key(holder, "Resources")[1].split()[0]) if kind == "xref" else holder
    path = "XObject" if kind == "xref" else "Resources/XObject"
    _set_entry(doc, res_holder, path, kept)
    for v in kept.values():
        if isinstance(v, Ref) and v[0] not in seen and doc.xref_is_stream(v[0]):
            seen.add(v[0])
            sub = _obj(doc, v[0])
            if isinstance(sub, dict) and sub.get("Subtype") == "Form":
                _prune_xobjects(doc, v[0], doc.xref_stream(v[0]) or b"", seen)


def _marks_optional_content(doc: Any, page: Any) -> bool:
    res = _value(doc, parse(doc.xref_get_key(page.xref, "Resources")[1] or "null"))
    return isinstance(res, dict) and bool(_value(doc, res.get("Properties")))


def _pages(doc: Any, kept: set[int]) -> bool:
    """Every page rebuilt; True when a page's content marks optional content."""
    optional = False
    for page in doc:
        own = [w.xref for w in page.widgets() if w.xref in kept]
        doc.xref_set_key(page.xref, "Annots", dump([Ref((x, 0)) for x in own]))
        _keep(doc, page.xref, PAGE_KEYS)
        _prune_xobjects(doc, page.xref, page.read_contents(), set())
        optional = optional or _marks_optional_content(doc, page)
    return optional


# -- fields --------------------------------------------------------------------------


def _field(doc: Any, x: int) -> None:
    new = _keep(doc, x, FIELD_KEYS)
    ap = _value(doc, new.get("AP"))
    if isinstance(ap, dict) and set(ap) != {"N"}:
        if "N" in ap:
            _set_entry(doc, x, "AP", {"N": ap["N"]})
        else:
            doc.xref_set_key(x, "AP", "null")
    mk = _value(doc, new.get("MK"))
    if isinstance(mk, dict) and set(mk) - set(MK_KEYS):
        _set_entry(doc, x, "MK", {k: v for k, v in mk.items() if k in MK_KEYS})


def _fonts_named(doc: Any, xs: Iterable[int], acro: int) -> set[str]:
    names: set[str] = set()
    for x in [*xs, acro]:
        kind, da = doc.xref_get_key(x, "DA")
        if kind == "string":
            names |= set(_TF.findall(da))
    return names


def _acroform(doc: Any, acro: int, nodes: set[int]) -> None:
    new = _keep(doc, acro, ACROFORM_KEYS)
    doc.xref_set_key(acro, "NeedAppearances", "false")
    dr = _value(doc, new.get("DR"))
    if isinstance(dr, dict):
        fonts = _value(doc, dr.get("Font"))
        named = _fonts_named(doc, nodes, acro)
        kept = {k: v for k, v in fonts.items() if k in named} if isinstance(fonts, dict) else {}
        _set_entry(doc, acro, "DR", {"Font": kept} if kept else {})


# -- references to what was dropped ---------------------------------------------------


def _is_annotation(obj: Any) -> bool:
    return isinstance(obj, dict) and (
        (isinstance(obj.get("Subtype"), Name) and str(obj["Subtype"]) in ANNOT_SUBTYPES and "Rect" in obj)
        or ("FT" in obj and "Rect" in obj)
    )


def _cut(v: Any, dead: set[int]) -> Any:
    if isinstance(v, Ref):
        return Raw("null") if v[0] in dead else v
    if isinstance(v, dict):
        return {k: _cut(x, dead) for k, x in v.items()}
    if isinstance(v, list):
        return [_cut(x, dead) for x in v]
    return v


def _cut_dropped_annotations(doc: Any, kept: set[int]) -> None:
    objs = {x: _obj(doc, x) for x in range(1, doc.xref_length())}
    dead = {x for x, o in objs.items() if x not in kept and _is_annotation(o)}
    for x, o in objs.items():
        if x in dead or not isinstance(o, (dict, list)):
            continue
        new = _cut(o, dead)
        if new != o:
            if isinstance(o, dict):
                _put(doc, x, o, new)
            elif not doc.xref_is_stream(x):
                doc.update_object(x, dump(new))


# -- the whole --------------------------------------------------------------------------


def keep_only_the_form(doc: Any, keep: Iterable[int]) -> None:
    """The open PDF reduced to the widgets ``keep`` (xrefs) and the form they
    make, every dictionary on the way rebuilt from the keys it needs."""
    kept = set(keep)
    drop_links(doc)
    optional = _pages(doc, kept)
    nodes = prune_fields(doc, kept)
    for x in sorted(nodes | kept):
        _field(doc, x)
    acro = acroform(doc)
    if acro is not None:
        _acroform(doc, acro, nodes | kept)
    _keep(doc, doc.pdf_catalog(), (*CATALOGUE_KEYS, *(("OCProperties",) if optional else ())))
    doc.set_metadata({})
    doc.del_xml_metadata()
    if doc.xref_get_key(-1, "Info")[0] != "null":
        doc.xref_set_key(-1, "Info", "null")
    strip_active(doc)
    _cut_dropped_annotations(doc, kept)


__all__ = ["CATALOGUE_KEYS", "FIELD_KEYS", "PAGE_KEYS", "keep_only_the_form"]
