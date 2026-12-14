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
  (links removed with ``delete_link``); each XObject dictionary only the
  names some content that uses it draws (the union over the whole document,
  so a dictionary two pages share keeps what both draw);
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

from .form_clean import (
    Name,
    Raw,
    Ref,
    acroform,
    drop_links,
    dump,
    exists,
    get_key,
    parse,
    prune_fields,
    read_object,
    strip_active,
)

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


_obj = read_object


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
    kind, ref = get_key(doc, holder, key)
    if kind == "xref" and exists(doc, int(ref.split()[0])):
        x = int(ref.split()[0])
        _put(doc, x, _obj(doc, x), value)
    else:
        doc.xref_set_key(holder, key, dump(value))


# -- pages and what they draw ------------------------------------------------------


def _drawn(content: bytes) -> set[str]:
    return set(_DO.findall(content.decode("latin-1")))


#: Where an XObject dictionary lives: ("x", xref) when it is its own object,
#: ("in", holder xref, path) when it sits inside another object.
Where = tuple[Any, ...]


def _has_resources(doc: Any, x: int) -> bool:
    return get_key(doc, x, "Resources")[0] not in ("null", "")


def _resources_of(doc: Any, user: int, page: bool) -> int | None:
    """The object whose /Resources ``user`` uses: itself, or for a page the
    nearest page-tree ancestor that has them; None when there are none."""
    x: int | None = user
    for _ in range(64 if page else 1):
        if x is None:
            return None
        if _has_resources(doc, x):
            return x
        kind, parent = get_key(doc, x, "Parent")
        x = int(parent.split()[0]) if page and kind == "xref" else None
    return None


def _xobject_dict(doc: Any, holder: int) -> tuple[Where | None, dict[str, Any] | None]:
    """Where ``holder``'s resources keep their XObject dictionary, and that
    dictionary; (None, None) when they have none."""
    kind, raw = get_key(doc, holder, "Resources")
    res_holder, prefix = (int(raw.split()[0]), "") if kind == "xref" else (holder, "Resources/")
    kind, raw = get_key(doc, res_holder, f"{prefix}XObject")
    if kind == "xref":
        x = int(raw.split()[0])
        found = _obj(doc, x)  # None for a dangling reference: no XObject dictionary
        return (("x", x), found) if isinstance(found, dict) else (None, None)
    if kind == "dict":
        return ("in", res_holder, f"{prefix}XObject"), parse(raw)
    return None, None


User = tuple[int, bytes, "Where | None", "dict[str, Any] | None"]


def _users(doc: Any) -> list[User]:
    """Every content stream the pages draw, down through form XObjects: (its
    xref, its content, where its XObject names resolve, that dictionary). A
    page without resources of its own uses its page-tree ancestor's; a form
    XObject without resources of its own uses its drawer's, so it is walked
    once for each dictionary it is drawn under (2026-12-14: a resource-less
    form drawn from two pages was walked from the first only)."""
    out: list[User] = []
    queue: list[tuple[int, bytes, tuple[Where | None, dict[str, Any] | None]]] = []
    for page in doc:
        holder = _resources_of(doc, page.xref, page=True)
        queue.append((page.xref, page.read_contents(), _xobject_dict(doc, holder) if holder else (None, None)))
    seen: set[tuple[int, Any]] = set()
    while queue:
        x, content, (where, xobjects) = queue.pop(0)
        out.append((x, content, where, xobjects))
        for name in sorted(_drawn(content)):
            ref = (xobjects or {}).get(name)
            if not (isinstance(ref, Ref) and exists(doc, ref[0]) and doc.xref_is_stream(ref[0])):
                continue
            sub = _obj(doc, ref[0])
            if not (isinstance(sub, dict) and sub.get("Subtype") == "Form"):
                continue
            own = _has_resources(doc, ref[0])
            key = (ref[0], None if own else where)
            if key not in seen:
                seen.add(key)
                under = _xobject_dict(doc, ref[0]) if own else (where, xobjects)
                queue.append((ref[0], doc.xref_stream(ref[0]) or b"", under))
    return out


def _prune_xobjects(doc: Any) -> None:
    """Every XObject dictionary keeps the names that any content using it
    draws: the union over the whole document, computed first, written once
    (2026-12-14: one dictionary shared by two pages lost the image the other
    page draws when each page trimmed it in turn)."""
    union: dict[Where, set[str]] = {}
    dicts: dict[Where, dict[str, Any]] = {}
    for _x, content, where, xobjects in _users(doc):
        if where is None or xobjects is None:
            continue
        union.setdefault(where, set()).update(_drawn(content))
        dicts[where] = xobjects
    for where, xobjects in dicts.items():
        kept = {k: v for k, v in xobjects.items() if k in union[where]}
        if kept == xobjects:
            continue
        if where[0] == "x":
            _put(doc, where[1], xobjects, kept)
        else:
            doc.xref_set_key(where[1], where[2], dump(kept))


def render_misses(pdf: bytes) -> list[str]:
    """Every page of ``pdf`` drawn by MuPDF itself, independent of the walk
    above: one sentence per page on which MuPDF cannot find a resource the
    page draws (so a fault in the walk cannot hide itself)."""
    import pymupdf

    tools = pymupdf.TOOLS
    shown = tools.mupdf_display_errors()
    tools.mupdf_display_errors(False)
    out: list[str] = []
    try:
        tools.mupdf_warnings(reset=True)
        with pymupdf.open(stream=pdf, filetype="pdf") as doc:
            for page in doc:
                page.get_pixmap(dpi=24, annots=True)
                said = tools.mupdf_warnings(reset=True) or ""
                out += [f"page {page.number + 1}: {ln.strip()}" for ln in said.splitlines() if "cannot find" in ln]
    finally:
        tools.mupdf_display_errors(shown)
    return out


def unresolved_draws(pdf: bytes) -> list[str]:
    """Every XObject a page or a form it draws names with ``Do`` that does not
    resolve to an object in ``pdf``: one sentence each, by page and name."""
    import pymupdf

    out: list[str] = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        pages = {page.xref: page.number + 1 for page in doc}
        for x, content, _where, xobjects in _users(doc):
            for name in sorted(_drawn(content)):
                ref = (xobjects or {}).get(name)
                ok = isinstance(ref, Ref) and exists(doc, ref[0]) and doc.xref_is_stream(ref[0])
                if not ok:
                    at = f"page {pages[x]}" if x in pages else f"the form object {x}"
                    out.append(f"{at} draws /{name}, which the file does not carry")
    return out


def _marks_optional_content(doc: Any, page: Any) -> bool:
    res = _value(doc, parse(get_key(doc, page.xref, "Resources")[1] or "null"))
    return isinstance(res, dict) and bool(_value(doc, res.get("Properties")))


def _pages(doc: Any, kept: set[int]) -> bool:
    """Every page rebuilt; True when a page's content marks optional content."""
    optional = False
    for page in doc:
        own = [w.xref for w in page.widgets() if w.xref in kept]
        doc.xref_set_key(page.xref, "Annots", dump([Ref((x, 0)) for x in own]))
        _keep(doc, page.xref, PAGE_KEYS)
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
        kind, da = get_key(doc, x, "DA")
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
    _prune_xobjects(doc)
    nodes = prune_fields(doc, kept)
    for x in sorted(nodes | kept):
        _field(doc, x)
    acro = acroform(doc)
    if acro is not None:
        _acroform(doc, acro, nodes | kept)
    _keep(doc, doc.pdf_catalog(), (*CATALOGUE_KEYS, *(("OCProperties",) if optional else ())))
    doc.set_metadata({})
    doc.del_xml_metadata()
    if doc.xref_get_key(-1, "Info")[0] != "null":  # the trailer, always there
        doc.xref_set_key(-1, "Info", "null")
    strip_active(doc)
    _cut_dropped_annotations(doc, kept)


__all__ = ["CATALOGUE_KEYS", "FIELD_KEYS", "PAGE_KEYS", "keep_only_the_form", "render_misses", "unresolved_draws"]
