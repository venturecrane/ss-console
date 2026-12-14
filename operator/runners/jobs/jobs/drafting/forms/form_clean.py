"""A filled form keeps only the form (2026-12-14): an allowlist, not a blocklist.

A firm's served copy is the blank a new set is filled on, so whatever else that
copy carries would ride into the new filing: a button or a stamp printing the
served matter's text, a link, a script that rewrites a field when the file
opens (on the widget, on its parent field, in the calculation order, on the
page, on the document), an attached or embedded file, an older XFA data set.
Two reviews found two rounds of such misses in a list of things to remove, so
the rule is the other way round. ``keep_only_the_form(doc, keep)`` leaves:

* on each page, only the widgets whose xref is in ``keep`` (the layout's
  fields and boxes): links (``delete_link``), every other annotation and every
  other widget are dropped, and the page's /Annots is rewritten to exactly
  those widgets;
* in the field tree, only nodes that lead to one of those widgets;
* nothing active anywhere in the file: every object is walked, and every /AA
  and /JS key, and every /A whose value is an action, is removed, at any depth
  (``strip_active``); the catalogue loses /OpenAction, /AA, /AF and the
  /JavaScript and /EmbeddedFiles name trees; the AcroForm loses /CO and /XFA,
  and /NeedAppearances is false: a viewer shows the appearances this code
  drew from the values written, never ones it computes itself.

``strip_active`` is also run on the blank derived from a firm's copy
(``firm_blank.clear``), before any layout exists. Saving with garbage
collection (``form_fill.save``) then drops every object nothing refers to.

Pure code over an open PyMuPDF document; no model call, no network.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

#: The PDF action types (PDF 32000-1 12.6.4, and later additions): a /A whose
#: value is a dictionary with one of these as /S is an action. A structure
#: element's /A (its attributes) carries no such /S and is kept.
ACTION_TYPES = frozenset(
    {
        "GoTo", "GoToR", "GoToE", "GoToDp", "Launch", "Thread", "URI", "Sound", "Movie", "Hide", "Named",
        "SubmitForm", "ResetForm", "ImportData", "JavaScript", "SetOCGState", "Rendition", "Trans",
        "GoTo3DView", "RichMediaExecute",
    }
)  # fmt: skip
ALWAYS_REMOVED = frozenset({"AA", "JS"})
CATALOGUE_REMOVED = ("OpenAction", "AA", "AF")
NAMES_REMOVED = ("JavaScript", "EmbeddedFiles")
ACROFORM_REMOVED = ("CO", "XFA")

# -- a small reader and writer for PDF object syntax, as PyMuPDF prints it -----

_DELIM = "()<>[]{}/%"
_REF = re.compile(r"\s*(\d+)\s+(\d+)\s+R(?![A-Za-z0-9])")


class Name(str):
    """A PDF name, without its slash."""


class Ref(tuple):  # (xref, generation)
    """An indirect reference."""


class Raw(str):
    """A token kept exactly as read: a number, a string, true/false/null."""


def parse(text: str) -> Any:
    """One PDF object from ``text``: dicts as ``dict[str, Any]`` (insertion
    ordered), arrays as ``list``, names as ``Name``, references as ``Ref``,
    everything else as ``Raw``."""
    value, _ = _parse(text, _skip(text, 0))
    return value


def _skip(t: str, i: int) -> int:
    while i < len(t):
        if t[i] in " \t\r\n\f\0":
            i += 1
        elif t[i] == "%":
            while i < len(t) and t[i] not in "\r\n":
                i += 1
        else:
            break
    return i


def _parse(t: str, i: int) -> tuple[Any, int]:
    c = t[i]
    if t.startswith("<<", i):
        out: dict[str, Any] = {}
        i = _skip(t, i + 2)
        while not t.startswith(">>", i):
            key, i = _parse(t, i)
            i = _skip(t, i)
            out[str(key)], i = _parse(t, i)
            i = _skip(t, i)
        return out, i + 2
    if c == "[":
        items: list[Any] = []
        i = _skip(t, i + 1)
        while t[i] != "]":
            item, i = _parse(t, i)
            items.append(item)
            i = _skip(t, i)
        return items, i + 1
    if c == "/":
        j = i + 1
        while j < len(t) and t[j] not in " \t\r\n\f\0" and t[j] not in _DELIM:
            j += 1
        return Name(t[i + 1 : j]), j
    if c == "(":
        depth, j = 0, i
        while True:
            if t[j] == "\\":
                j += 2
                continue
            depth += {"(": 1, ")": -1}.get(t[j], 0)
            j += 1
            if depth == 0:
                return Raw(t[i:j]), j
    if c == "<":
        j = t.index(">", i) + 1
        return Raw(t[i:j]), j
    m = _REF.match(t, i)
    if m:
        return Ref((int(m.group(1)), int(m.group(2)))), m.end()
    j = i
    while j < len(t) and t[j] not in " \t\r\n\f\0" and t[j] not in _DELIM:
        j += 1
    return Raw(t[i:j]), j


def dump(v: Any) -> str:
    """``v`` written back as PDF object syntax."""
    if isinstance(v, dict):
        return "<<" + "".join(f"/{k} {dump(x)}" for k, x in v.items()) + ">>"
    if isinstance(v, list):
        return "[" + " ".join(dump(x) for x in v) + "]"
    if isinstance(v, Name):
        return f"/{v}"
    if isinstance(v, Ref):
        return f"{v[0]} {v[1]} R"
    return str(v)


# -- removing everything active ------------------------------------------------


def _is_action(v: Any, resolve: Any) -> bool:
    if isinstance(v, Ref):
        v = resolve(v[0])
    if isinstance(v, list):
        return any(_is_action(x, resolve) for x in v)
    return isinstance(v, dict) and isinstance(v.get("S"), Name) and str(v["S"]) in ACTION_TYPES


def _clean(v: Any, resolve: Any) -> Any:
    if isinstance(v, dict):
        return {
            k: _clean(x, resolve)
            for k, x in v.items()
            if k not in ALWAYS_REMOVED and not (k == "A" and _is_action(x, resolve))
        }
    if isinstance(v, list):
        return [_clean(x, resolve) for x in v]
    return v


def _object(doc: Any, x: int) -> Any:
    try:
        return parse(doc.xref_object(x, compressed=True))
    except (IndexError, ValueError):
        return None


def strip_active(doc: Any) -> int:
    """Remove every action and script from every object of an open PDF, at any
    depth, and the catalogue's and AcroForm's active entries. Returns how many
    objects changed."""
    cache: dict[int, Any] = {}

    def resolve(x: int) -> Any:
        if x not in cache:
            cache[x] = _object(doc, x)
        return cache[x]

    changed = 0
    for x in range(1, doc.xref_length()):
        obj = resolve(x)
        if obj is None or not isinstance(obj, (dict, list)):
            continue
        clean = _clean(obj, resolve)
        if clean == obj:
            continue
        changed += 1
        _write(doc, x, obj, clean)
    _catalogue(doc)
    return changed


def _write(doc: Any, x: int, obj: Any, clean: Any) -> None:
    """Object ``x`` rewritten as ``clean``: whole, or key by key for a stream
    (whose dictionary alone is rewritten, so it keeps its stream)."""
    if not doc.xref_is_stream(x):
        doc.update_object(x, dump(clean))
        return
    for k in obj:
        if k not in clean:
            doc.xref_set_key(x, k, "null")
        elif clean[k] != obj[k]:
            doc.xref_set_key(x, k, dump(clean[k]))


def drop_keys(doc: Any, x: int, keys: Iterable[str]) -> None:
    """Object ``x`` without ``keys`` (absent, not null)."""
    obj = _object(doc, x)
    if isinstance(obj, dict):
        clean = {k: v for k, v in obj.items() if k not in set(keys)}
        if clean != obj:
            _write(doc, x, obj, clean)


def _catalogue(doc: Any) -> None:
    cat = doc.pdf_catalog()
    kind, names = doc.xref_get_key(cat, "Names")
    if kind == "xref":
        drop_keys(doc, int(names.split()[0]), NAMES_REMOVED)
    elif kind == "dict":
        left = {k: v for k, v in parse(names).items() if k not in NAMES_REMOVED}
        doc.xref_set_key(cat, "Names", dump(left) if left else "null")
    drop_keys(doc, cat, CATALOGUE_REMOVED)
    acro = acroform(doc)
    if acro is not None:
        drop_keys(doc, acro, ACROFORM_REMOVED)


def acroform(doc: Any) -> int | None:
    kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    return int(ref.split()[0]) if kind == "xref" else None


# -- keeping only the form's own widgets ------------------------------------------


def drop_links(doc: Any) -> None:
    for page in doc:
        for link in page.get_links():
            page.delete_link(link)


def keep_only_the_form(doc: Any, keep: Iterable[int]) -> None:
    """The open PDF reduced to the widgets ``keep`` (xrefs) and the form they
    make: no other annotation, link, field-tree node, action, script, attached
    or embedded file, XFA or calculation order; appearances as drawn."""
    kept = set(keep)
    drop_links(doc)
    for page in doc:
        own = [x for x in (w.xref for w in page.widgets()) if x in kept]
        doc.xref_set_key(page.xref, "Annots", "[" + " ".join(f"{x} 0 R" for x in own) + "]")
    prune_fields(doc, kept)
    strip_active(doc)
    acro = acroform(doc)
    if acro is not None:
        doc.xref_set_key(acro, "NeedAppearances", "false")


def prune_fields(doc: Any, kept: set[int]) -> None:
    """The field tree keeps only nodes that lead to a kept widget."""
    acro = acroform(doc)
    if acro is None:
        return

    def leads(x: int) -> bool:
        if x in kept:
            return True
        kind, kids = doc.xref_get_key(x, "Kids")
        if kind != "array":
            return False
        left = [r for r in parse(kids) if isinstance(r, Ref) and leads(r[0])]
        doc.xref_set_key(x, "Kids", dump(left))
        return bool(left)

    kind, fields = doc.xref_get_key(acro, "Fields")
    if kind == "array":
        doc.xref_set_key(acro, "Fields", dump([r for r in parse(fields) if isinstance(r, Ref) and leads(r[0])]))


__all__ = [
    "ACTION_TYPES",
    "acroform",
    "drop_keys",
    "drop_links",
    "dump",
    "keep_only_the_form",
    "parse",
    "prune_fields",
    "strip_active",
]
