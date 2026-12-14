"""Nothing active in a form PDF, and the object syntax to see it (2026-12-14).

A firm's served copy is the blank a new set is filled on, so whatever else that
copy carries would ride into the new filing: a button or a stamp printing the
served matter's text, a link, a script that rewrites a field when the file
opens (on the widget, on its parent field, in the calculation order, on the
page, on the document), an attached or embedded file, an older XFA data set.
Two reviews found two rounds of such misses in a list of things to remove, so
the rule is the other way round (``form_keep.keep_only_the_form``). This
module holds the parts that need no layout: a reader and writer for PDF object
syntax, and ``strip_active``, which leaves nothing active anywhere in the
file: every object is walked, and every /AA and /JS key, and every /A whose
value is an action, is removed, at any depth; the catalogue loses /OpenAction,
/AA, /AF and the /JavaScript and /EmbeddedFiles name trees; the AcroForm loses
/CO and /XFA.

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


def exists(doc: Any, x: int) -> bool:
    """Whether ``x`` is an object number the file has. A reference to one it
    does not have reads as null (PDF 32000-1 7.3.10), never as an error
    (2026-12-14: PyMuPDF raises "bad xref" for one, and a served copy carrying
    a dangling /A was refused as a file that does not open). So does an entry
    the file lists but whose object cannot be loaded (an incremental save's
    deleted or lost object: MuPDF raises "cannot find object in xref" or
    "cannot load object stream"): every read below answers null for it."""
    return 0 < x < doc.xref_length()


def is_stream(doc: Any, x: int) -> bool:
    """Whether object ``x`` is a stream; False for one the file does not have or cannot load."""
    if not exists(doc, x):
        return False
    try:
        return bool(doc.xref_is_stream(x))
    except RuntimeError:
        return False


def stream_of(doc: Any, x: int) -> bytes:
    """Object ``x``'s stream, or empty when it has none the file can load."""
    if not is_stream(doc, x):
        return b""
    try:
        return bytes(doc.xref_stream(x) or b"")
    except RuntimeError:
        return b""


def read_object(doc: Any, x: int) -> Any:
    """Object ``x`` parsed, or None when the file has no such object or it
    cannot be read."""
    if not exists(doc, x):
        return None
    try:
        return parse(doc.xref_object(x, compressed=True))
    except (IndexError, ValueError, RuntimeError):
        return None


_object = read_object


def get_key(doc: Any, x: int, key: str) -> tuple[str, str]:
    """``doc.xref_get_key``, with an object the file does not have, or an entry
    that cannot be read, answering null (a dangling reference is null)."""
    if not exists(doc, x):
        return ("null", "null")
    try:
        return doc.xref_get_key(x, key)
    except RuntimeError:
        return ("null", "null")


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
    if not is_stream(doc, x):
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
    kind, names = get_key(doc, cat, "Names")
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
    kind, ref = get_key(doc, doc.pdf_catalog(), "AcroForm")
    x = int(ref.split()[0]) if kind == "xref" else None
    return x if x is not None and exists(doc, x) else None


# -- keeping only the form's own widgets ------------------------------------------


def drop_links(doc: Any) -> None:
    for page in doc:
        for link in page.get_links():
            page.delete_link(link)


def prune_fields(doc: Any, kept: set[int]) -> set[int]:
    """The field tree keeps only nodes that lead to a kept widget. Returns the
    nodes kept (the kept widgets among them)."""
    acro = acroform(doc)
    nodes: set[int] = set()
    if acro is None:
        return nodes

    def leads(x: int) -> bool:
        if not exists(doc, x):
            return False
        if x in kept:
            nodes.add(x)
            return True
        kind, kids = get_key(doc, x, "Kids")
        if kind != "array":
            return False
        left = [r for r in parse(kids) if isinstance(r, Ref) and leads(r[0])]
        doc.xref_set_key(x, "Kids", dump(left))
        if left:
            nodes.add(x)
        return bool(left)

    kind, fields = get_key(doc, acro, "Fields")
    if kind == "array":
        doc.xref_set_key(acro, "Fields", dump([r for r in parse(fields) if isinstance(r, Ref) and leads(r[0])]))
    return nodes


__all__ = [
    "ACTION_TYPES",
    "acroform",
    "drop_keys",
    "drop_links",
    "exists",
    "get_key",
    "is_stream",
    "stream_of",
    "read_object",
    "dump",
    "parse",
    "prune_fields",
    "strip_active",
]
