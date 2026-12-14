"""A fillable court form, filled in code on the firm's own blank, for any form
with a ``FormSpec`` (``form_spec.py``; DISC-001's is ``disc001.spec``).

``fill(blank, spec, values, boxes)`` looks up the blank's layout by its
sha256, writes each text field by role, and sets EVERY checkbox: the planned
ones on, every other one explicitly off. The result is saved unflattened, so
the attorney can still change a box; the XFA copy of the form is dropped so
every viewer shows the fields this code wrote and the gate read back
(``form_gate.py``), and unreferenced objects are collected so nothing of an
earlier filling survives in the bytes. A role the spec marks never typed is
refused, never written.

``check_blank`` is the blank check, run when a firm blank is recorded and
again before every fill: a layout for this blank, the page count, each page's
printed text (widgets removed) against the spec, each layout checkbox and
field present exactly once where the layout puts it, no widget the layout
does not name (a push button is accepted only on the court's catalogued
blank, whose Print and Reset are the court's own; a firm blank carries none),
and every field empty.

``remove_push_buttons`` and ``strip_actions`` run on every derived firm blank
(``firm_blank.clear``) and again on every filled form: a filed form carries no
push button (whose caption or image could print the served matter's text over
the form) and no action or script, at the document, page or field level. A blank that fails is
refused with a sentence per problem.

No model call, no network: a pure function of the bytes and the plan.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Mapping

from ...matter import pdf as matter_pdf
from .blank_layout import is_push_button
from .catalog import ws
from .form_spec import FormSpec, Layout, SpecError

#: Rectangles read back from a saved PDF match the layout's to this many points.
RECT_TOLERANCE = 0.5
OFF = "Off"


class FillError(ValueError):
    """The blank or the plan cannot be filled; ``problems`` says why, one sentence each."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Planned:
    """What one filled form must carry: the blank it is filled on (its
    sha256), each typed role's string (roles not listed stay empty), and the
    boxes checked, in form order (every other box stays empty)."""

    blank_sha256: str
    values: Mapping[str, str]
    boxes: tuple[str, ...]

    @property
    def on(self) -> frozenset[str]:
        return frozenset(self.boxes)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_pdf(data: bytes) -> Any:
    import pymupdf

    return pymupdf.open(stream=data, filetype="pdf")


def same_rect(a: Iterable[float], b: Iterable[float]) -> bool:
    return all(abs(float(x) - float(y)) <= RECT_TOLERANCE for x, y in zip(a, b, strict=True))


def is_checkbox(w: Any) -> bool:
    return str(w.field_type_string) == "CheckBox"


def is_value_field(w: Any) -> bool:
    """A widget that holds a value (push buttons, the court form's Print and Reset, hold none)."""
    return str(w.field_type_string) not in ("Button", "PushButton")


def is_on(w: Any) -> bool:
    return str(w.field_value or OFF) not in (OFF, "", "False", "false", "0")


def has_value(w: Any) -> bool:
    return is_value_field(w) and bool(is_on(w) if is_checkbox(w) else w.field_value)


def widgets(doc: Any) -> Iterator[tuple[int, Any]]:
    """(0-based page, widget) in page order. A generator, so each widget's page
    stays open while the caller writes to it (a widget whose page object is
    gone cannot be updated); a reader that lists them reads attributes only."""
    for pi, page in enumerate(doc):
        for w in page.widgets():
            yield pi, w


def printed_only(data: bytes) -> bytes:
    """A copy with every widget removed: what the page itself prints. A
    widget's appearance is part of a page's text layer (a court blank's Print
    button prints "Print"), and two builds of the form differ there, never in
    the printed form; the field check reads the widgets on its own."""
    with open_pdf(data) as doc:
        for page in doc:
            for xref in [w.xref for w in page.widgets()]:
                page.delete_widget(page.load_widget(xref))
        return bytes(doc.tobytes())


def printed_text_sha256(data: bytes) -> list[str]:
    """Each page's printed text (widgets removed), whitespace normalised, as sha256."""
    return [sha256(ws(t).encode("utf-8")) for t in matter_pdf.page_texts(printed_only(data))]


def _page_problems(data: bytes, doc: Any, spec: FormSpec) -> list[str]:
    if doc.page_count != spec.pages:
        return [f"the blank has {doc.page_count} pages, not the form's {spec.pages}"]
    hashes = printed_text_sha256(data)
    return [
        f"page {i + 1}'s printed text is not the catalogued form's"
        for i, (got, want) in enumerate(zip(hashes, spec.page_text_sha256, strict=True))
        if got != want
    ]


def _widget_problems(found: list[tuple[int, Any]], lay: Layout) -> list[str]:
    out: list[str] = []
    for key, b in lay.boxes.items():
        n = sum(
            1
            for pi, w in found
            if is_checkbox(w) and (pi, w.field_name) == (b.page, b.name) and same_rect(b.rect, w.rect)
        )
        if n != 1:
            out.append(f"box {key}'s checkbox is found {n} times on page {b.page + 1}, not once")
    for role, f in lay.fields.items():
        n = sum(1 for pi, w in found if (pi, w.field_name) == (f.page, f.name) and same_rect(f.rect, w.rect))
        if n != 1:
            out.append(f"the {role} field ({f.label}) is found {n} times, not once")
    for pi, w in found:
        if (
            not (lay.kind == "court" and is_push_button(w))
            and lay.key_of(pi, w.field_name) is None
            and lay.role_of(pi, w.field_name) is None
            and w.field_name not in lay.extras
        ):
            out.append(f"the widget {w.field_name} on page {pi + 1} is not a field of this blank's layout")
    out += [f"the field {name} is not empty" for name in sorted({w.field_name for _, w in found if has_value(w)})]
    return out


def check_blank(blank: bytes, spec: FormSpec) -> tuple[str, ...]:
    """The blank check: () when ``blank`` is a recorded blank of the form,
    every field empty; else one sentence per problem."""
    try:
        lay = spec.layout(sha256(blank))
    except SpecError as exc:
        return (str(exc),)
    try:
        doc = open_pdf(blank)
    except Exception as exc:  # noqa: BLE001 - any open failure is one named refusal, never a crash
        return (f"the blank does not open as a PDF ({type(exc).__name__})",)
    with doc:
        pages = _page_problems(blank, doc, spec)
        if doc.page_count != spec.pages:
            return tuple(pages)
        return tuple(pages + _widget_problems(list(widgets(doc)), lay))


def _value_problems(values: Mapping[str, str], spec: FormSpec, lay: Layout) -> list[str]:
    out: list[str] = []
    for role, value in values.items():
        if role in spec.never_typed:
            out.append(f"the {role} line is never typed on {spec.form}")
        elif role not in lay.fields:
            out.append(f"{role!r} is not a field role of this blank")
        elif not isinstance(value, str):
            out.append(f"the {role} value is not text")
        elif value != value.strip() or (role not in spec.multiline and "\n" in value):
            out.append(f"the {role} value has stray line breaks or edge spaces")
    return out


def plan(spec: FormSpec, blank_sha256: str, values: Mapping[str, str], boxes: Iterable[str]) -> Planned:
    """``Planned`` for the blank ``blank_sha256``, or ``FillError`` naming every
    problem: the spec's field plan, its boxes, and the form's own rules."""
    try:
        lay = spec.layout(blank_sha256)
    except SpecError as exc:
        raise FillError([str(exc)]) from None
    keys = tuple(boxes)
    typed = {k: v for k, v in values.items() if v != ""}
    problems = _value_problems(typed, spec, lay)
    problems += [f"{k} is not a box on {spec.form}" for k in keys if k not in spec.box_keys]
    problems += [f"{k} is listed more than once" for k in sorted({k for k in keys if keys.count(k) > 1})]
    problems += spec.rules(typed, keys)
    if problems:
        raise FillError(problems)
    return Planned(blank_sha256, dict(typed), tuple(k for k in spec.box_keys if k in keys))


def set_widget(w: Any, value: str | bool) -> None:
    """One widget's value, its appearance redrawn (``True``/``False`` for a
    checkbox). PyMuPDF ignores an empty string as a new value, so emptying a
    text field writes an empty ``/V`` itself and redraws from a fresh load."""
    if is_checkbox(w):
        w.field_value = w.on_state() if value else OFF
    elif value == "":
        page = w.parent
        page.parent.xref_set_key(w.xref, "V", "()")
        w = page.load_widget(w.xref)
    else:
        w.field_value = value
    w.update()


def drop_xfa(doc: Any) -> None:
    """Remove the form's XFA copy, so a viewer shows the AcroForm fields (what
    this code writes and the gate reads) and never an older XFA data set."""
    kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    if kind == "xref":
        doc.xref_set_key(int(ref.split()[0]), "XFA", "null")


def write(doc: Any, lay: Layout, planned: Planned) -> None:
    """Every value field of an open blank set from ``planned``."""
    for pi, w in widgets(doc):
        key, role = lay.key_of(pi, w.field_name), lay.role_of(pi, w.field_name)
        if key is not None and is_checkbox(w):
            set_widget(w, key in planned.on)
        elif role is not None and not is_checkbox(w):
            set_widget(w, planned.values.get(role, ""))


def remove_push_buttons(doc: Any) -> int:
    """Delete every push button of an open PDF: the widget, its entry in the
    form's field tree, and with it its caption, image and actions. Field-tree
    nodes left with no kids go too. Returns how many were deleted."""
    n = 0
    for page in doc:
        for xref in [w.xref for w in page.widgets() if is_push_button(w)]:
            page.delete_widget(page.load_widget(xref))
            n += 1
    if n:
        _prune_fields(doc)
    return n


def _ref(value: str) -> int | None:
    parts = value.split()
    return int(parts[0]) if len(parts) == 3 and parts[2] == "R" and parts[0].isdigit() else None


def _refs(array: str) -> list[int]:
    return [int(m) for m in re.findall(r"(\d+)\s+\d+\s+R", array)]


def _prune_fields(doc: Any) -> None:
    """Drop from the AcroForm field tree every node that is no longer a widget
    on a page and has no kids left (a push button's parents)."""
    kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    if kind != "xref" or (acro := _ref(ref)) is None:
        return
    on_pages = {w.xref for page in doc for w in page.widgets()}

    def keep(x: int) -> bool:
        k, kids = doc.xref_get_key(x, "Kids")
        if k == "array":
            left = [c for c in _refs(kids) if keep(c)]
            doc.xref_set_key(x, "Kids", "[" + " ".join(f"{c} 0 R" for c in left) + "]")
            return bool(left)
        return x in on_pages

    k, fields = doc.xref_get_key(acro, "Fields")
    if k == "array":
        left = [f for f in _refs(fields) if keep(f)]
        doc.xref_set_key(acro, "Fields", "[" + " ".join(f"{f} 0 R" for f in left) + "]")


def strip_actions(doc: Any) -> None:
    """Remove every action and script: the document's open action, its
    additional actions and its JavaScript name tree; each page's additional
    actions; each widget's action and additional actions."""
    cat = doc.pdf_catalog()
    for key in ("OpenAction", "AA"):
        doc.xref_set_key(cat, key, "null")
    kind, names = doc.xref_get_key(cat, "Names")
    if kind == "xref" and (x := _ref(names)) is not None:
        doc.xref_set_key(x, "JavaScript", "null")
    elif kind == "dict":
        doc.xref_set_key(cat, "Names/JavaScript", "null")
    for page in doc:
        doc.xref_set_key(page.xref, "AA", "null")
        for w in page.widgets():
            for key in ("A", "AA"):
                doc.xref_set_key(w.xref, key, "null")


def save(doc: Any, *, no_new_id: bool = False) -> bytes:
    """The saved bytes. ``no_new_id`` keeps the file's /ID, so the same plan on
    the same blank saves the same bytes on every run (a re-run changes nothing)."""
    drop_xfa(doc)
    return bytes(doc.tobytes(garbage=3, deflate=True, no_new_id=no_new_id))


_XMP_TEXT = re.compile(r">([^<]+)<")
#: The document-information keys PyMuPDF reads and writes.
INFO_KEYS = ("title", "author", "subject", "keywords", "creator", "producer")


def marks_in_properties(doc: Any) -> list[str]:
    """Every mark of ours in an open PDF's information dictionary and its XMP,
    by the one definition of a mark of ours in a document's properties
    (``records_contract.file_marks.property_marks``)."""
    from records_contract.file_marks import property_marks

    meta = doc.metadata or {}
    found = [m for k in INFO_KEYS for m in property_marks(str(meta.get(k) or ""))]
    return found + [m for t in _XMP_TEXT.findall(doc.get_xml_metadata() or "") for m in property_marks(t)]


def scrub_properties(doc: Any) -> None:
    """Blank each property value that is a mark of ours, in the information
    dictionary and in the XMP; every other value (the firm's own) is kept."""
    from records_contract.file_marks import property_marks

    meta = doc.metadata or {}
    marked = {k: "" for k in INFO_KEYS if property_marks(str(meta.get(k) or ""))}
    if marked:
        doc.set_metadata({**{k: str(meta.get(k) or "") for k in INFO_KEYS}, **marked})
    xmp = doc.get_xml_metadata() or ""
    clean = _XMP_TEXT.sub(lambda m: "><" if property_marks(m.group(1)) else m.group(0), xmp)
    if clean != xmp:
        doc.set_xml_metadata(clean)


def fill(
    blank: bytes,
    spec: FormSpec,
    values: Mapping[str, str],
    boxes: Iterable[str],
    *,
    no_new_id: bool = False,
) -> bytes:
    """The filled form's PDF bytes (unflattened), or ``FillError``. The file's
    properties carry no mark of ours: a firm's document is the firm's
    (``scrub_properties``); whatever the firm's blank carries is kept."""
    problems = check_blank(blank, spec)
    if problems:
        raise FillError(problems)
    planned = plan(spec, sha256(blank), values, boxes)
    with open_pdf(blank) as doc:
        write(doc, spec.layout(planned.blank_sha256), planned)
        remove_push_buttons(doc)
        strip_actions(doc)
        scrub_properties(doc)
        return save(doc, no_new_id=no_new_id)
