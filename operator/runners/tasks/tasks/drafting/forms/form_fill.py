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

A filled form keeps only the form (``form_keep.keep_only_the_form``): the
widgets its layout names and the field tree that leads to them; no other
widget, annotation or link, no action or script at any depth, no attached or
embedded file, outline, thumbnail, undrawn resource, document property or
other entry a form does not need, every dictionary rebuilt from the keys it
needs, and appearances as drawn here (/NeedAppearances false). A derived firm blank has every push button, link
and action removed already (``firm_blank.clear``). A blank that fails is
refused with a sentence per problem.

No model call, no network: a pure function of the bytes and the plan.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Mapping

from document_deliverables.matter_file.papers import pdf as matter_pdf
from . import form_clean, form_keep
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


def _name(raw: str) -> str:
    return raw[1:] if raw.startswith("/") else raw


def is_on(w: Any) -> bool:
    """Whether a checkbox is checked as its page prints it: its appearance state
    (/AS) is its own on-state. The field's value (/V) is not the box: a field can
    hold the value of another state than this widget's (the court's 4(a)(1) and
    4(a)(2) are one XFA choice saved into two AcroForm fields, so a firm's copy
    with 4(a)(1) chosen can carry /V /1 on 4(a)(2), whose on-state is /2), or
    keep /V on while its appearance is Off (a box the served copy shows
    unchecked). The page is what the court received, and what the pixel read
    sees (2026-12-14: 11 of the firm's 20 copies refused as their two reads
    disagreeing). With no /AS, the value names the state only when it is this
    widget's own on-state. A text field (not a checkbox) is on when it holds a
    value."""
    if not is_checkbox(w):
        return str(w.field_value or OFF) not in (OFF, "", "False", "false", "0")
    on = str(w.on_state() or "")
    doc = w.parent.parent
    kind, state = doc.xref_get_key(w.xref, "AS")
    if kind == "name":
        return bool(on) and _name(state) == on and on != OFF
    return bool(on) and on != OFF and _name(str(w.field_value or "")) == on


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
    the printed form; the field check reads the widgets on its own. Optional
    content is read as if every layer were on (the catalogue's /OCProperties
    removed): text in a hidden layer is still in the file, so it counts as
    printed (2026-12-14: an OFF layer could carry a served matter's text past
    the printed-text check)."""
    with open_pdf(data) as doc:
        doc.xref_set_key(doc.pdf_catalog(), "OCProperties", "null")
        for page in doc:
            for xref in [w.xref for w in page.widgets()]:
                page.delete_widget(page.load_widget(xref))
        return bytes(doc.tobytes())


def printed_text_sha256(data: bytes) -> list[str]:
    """Each page's printed text (widgets removed), whitespace normalised, as sha256."""
    return [sha256(ws(t).encode("utf-8")) for t in matter_pdf.page_texts(printed_only(data))]


#: How deep a page's top and bottom bands are: where a filing system stamps
#: its header or footer (one inch).
BAND_PT = 72.0


def upright(data: bytes) -> bytes:
    """The PDF with every page's crop box set to its media box and its rotation
    to 0, so every rectangle read from it is in one space: the media box's,
    from its top-left corner, unrotated. The court's own blank is already so;
    a firm's copy may carry a crop box or a rotation (Acrobat sets both), and
    the same mark then reads at other coordinates (2026-12-14). Deterministic:
    the file's /ID is kept."""
    with open_pdf(data) as doc:
        for page in doc:
            page.set_rotation(0)
            page.set_cropbox(page.mediabox)
        return bytes(doc.tobytes(no_new_id=True))  # the same copy gives the same blank, every run


def widget_lines(data: bytes) -> list[list[list[Any]]]:
    """Each page's lines that the PDF draws through its widgets and not in its
    own content (upright, every layer on): ``[text, [x0, y0, x1, y1]]``, text
    whitespace normalised, to one decimal. On the court's blank these are its
    buttons' captions (the court link, Print, Save, Reset, the warning)."""
    import pymupdf

    upright_data = upright(data)
    with open_pdf(upright_data) as doc:
        doc.bake()
        baked = bytes(doc.tobytes(no_new_id=True))
    out: list[list[list[Any]]] = []
    with open_pdf(baked) as with_widgets, open_pdf(printed_only(upright_data)) as without:
        for page, own in zip(with_widgets, without):
            printed: dict[str, int] = {}
            for t, _b in matter_pdf.text_lines(own):
                printed[ws(t)] = printed.get(ws(t), 0) + 1
            lines = []
            for t, b in matter_pdf.text_lines(page):
                text = ws(t)
                if not text:
                    continue
                if printed.get(text, 0) > 0:
                    printed[text] -= 1
                    continue
                lines.append([text, [round(float(v), 1) for v in pymupdf.Rect(b)]])
            out.append(lines)
    return out


#: A region renders blank when fewer than this share of its pixels is not white
#: (a pixel is not white when a channel is below ``BLANK_LEVEL``): anti-aliasing only.
BLANK_SHARE = 0.005
BLANK_LEVEL = 245


def non_blank_share(page: Any, rect: Any) -> float:
    """The share of ``rect``'s pixels (inset 1 point, 72 dpi, widgets not drawn)
    that are not white on an open page."""
    import pymupdf

    clip = pymupdf.Rect(rect) + (1, 1, -1, -1)
    if clip.is_empty:
        return 0.0
    pix = page.get_pixmap(clip=clip, dpi=72, annots=False, colorspace=pymupdf.csRGB, alpha=False)
    data, n = pix.samples, pix.n
    total = max(1, len(data) // n)
    dark = sum(1 for k in range(0, len(data), n) if min(data[k : k + 3]) < BLANK_LEVEL)
    return dark / total


def push_buttons(data: bytes) -> list[list[list[Any]]]:
    """Each page's push buttons (upright): ``[[x0, y0, x1, y1], clear]``, where
    ``clear`` says the page itself (widgets removed, every layer on) draws
    nothing inside the button: no text, no line art, no picture, and renders
    blank there. On the court's blank these are its link and Print, Save and
    Clear; a flattened copy of one is removed whole only where ``clear``
    (``firm_blank.remove_margin_marks``)."""
    import pymupdf

    from .blank_layout import is_push_button

    up = upright(data)
    out: list[list[list[Any]]] = []
    with open_pdf(up) as doc, open_pdf(printed_only(up)) as own:
        for page, bare in zip(doc, own):
            rows = []
            for w in page.widgets():
                if not is_push_button(w):
                    continue
                r = pymupdf.Rect(w.rect)
                clear = (
                    not any(t.strip() and pymupdf.Rect(b).intersects(r) for t, b in matter_pdf.text_lines(bare))
                    and not any(d["rect"].intersects(r) for d in bare.get_drawings())
                    and not any(pymupdf.Rect(i["bbox"]).intersects(r) for i in bare.get_image_info())
                    and non_blank_share(bare, r) == 0.0
                )
                rows.append([[round(float(v), 1) for v in r], clear])
            out.append(rows)
    return out


def printed_band_lines(data: bytes) -> list[list[list[float]]]:
    """Each page's printed lines (widgets removed, every layer on, upright) that
    reach into its top or bottom band (``BAND_PT``): their rectangles, to one
    decimal. ``firm_blank.remove_margin_marks`` never touches one."""
    out: list[list[list[float]]] = []
    with open_pdf(printed_only(upright(data))) as doc:
        for page in doc:
            h = page.rect.height
            out.append([
                [round(float(v), 1) for v in b]
                for t, b in matter_pdf.text_lines(page)
                if t.strip() and (b[1] < BAND_PT or b[3] > h - BAND_PT)
            ])  # fmt: skip
    return out


def page_images(data: bytes) -> list[list[list[float]]]:
    """Each page's pictures as its own content draws them (widgets removed, every
    layer on): each one's rectangle, to one decimal, in drawing order."""
    with open_pdf(printed_only(data)) as doc:
        return [[[round(float(v), 1) for v in i["bbox"]] for i in page.get_image_info()] for page in doc]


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
        held = list(doc)  # each widget's page stays open while it is read (a checkbox reads its state through it)
        return tuple(pages + _widget_problems([(i, w) for i, page in enumerate(held) for w in page.widgets()], lay))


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
    acro = form_clean.acroform(doc)
    if acro is not None:
        form_clean.drop_keys(doc, acro, ("XFA",))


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
    form's field tree, and with it its caption, image and actions. Returns
    how many were deleted."""
    n = 0
    for page in doc:
        for xref in [w.xref for w in page.widgets() if is_push_button(w)]:
            page.delete_widget(page.load_widget(xref))
            n += 1
    if n:
        form_clean.prune_fields(doc, {w.xref for page in doc for w in page.widgets()})
    return n


def layout_widgets(doc: Any, lay: Layout) -> set[int]:
    """The xrefs of the widgets ``lay`` names: the form's fields and boxes."""
    return {
        w.xref
        for pi, w in widgets(doc)
        if (lay.key_of(pi, w.field_name) is not None and is_checkbox(w))
        or (lay.role_of(pi, w.field_name) is not None and not is_checkbox(w))
    }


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
    """The filled form's PDF bytes (unflattened), or ``FillError``. It keeps
    only the form (``form_keep.keep_only_the_form``), and its properties carry
    no mark of ours: a firm's document is the firm's (``scrub_properties``).
    Refused when a page, or a form it draws, names an XObject the output does
    not carry: read by walking the file (``form_keep.unresolved_draws``) and,
    independently, by drawing every page with MuPDF (``form_keep.render_misses``)."""
    problems = check_blank(blank, spec)
    if problems:
        raise FillError(problems)
    planned = plan(spec, sha256(blank), values, boxes)
    with open_pdf(blank) as doc:
        lay = spec.layout(planned.blank_sha256)
        write(doc, lay, planned)
        form_keep.keep_only_the_form(doc, layout_widgets(doc, lay))
        scrub_properties(doc)
        out = save(doc, no_new_id=no_new_id)
    missing = form_keep.unresolved_draws(out) + form_keep.render_misses(out)
    if missing:  # the filed form would draw nothing where its content names a picture or form
        raise FillError(missing)
    return out
