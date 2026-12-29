"""A firm-style blank DISC-001, made from the court's blank for tests.

A firm's own 2024 copies (measured 2026-12-03 on 14 fillable served copies)
are a different build of the same printed form: 20 text fields named
``Text Field0``..``Text Field19`` and 90 checkboxes ``Check Box0``..``Check
Box89``, no buttons, and one more text field than the court's (a
signature-name line above "(SIGNATURE)"). This rebuilds the court's blank
that way: every widget is removed and put back with the firm's flat names at
the court's rectangles, in the firm's measured text-field order, with no
buttons, no XFA, and the signature-name field added. Nothing here comes from
a firm's file."""

from __future__ import annotations

import pymupdf

import forms_tool
from tasks.drafting.forms import catalog
from tasks.drafting.forms.form_spec import Layout

COURT = forms_tool.build_catalog().SOURCE.read_bytes()
#: The firm's text fields, by number, as measured on page 1 (and 19 on page 2).
FIRM_TEXT_ORDER = (
    "bar_number", "attorney_name", "firm_name", "street", "city", "state", "zip", "telephone", "fax", "email",
    "attorney_for", "county", "short_title", "case_number", "asking_party", "answering_party", "set_number",
    "date", "signature_name", "definition_text",
)  # fmt: skip
SIGNATURE_NAME_RECT = (420.0, 604.6, 575.0, 615.5)  # above the printed "(SIGNATURE)"


def _plan(doc: pymupdf.Document, lay: Layout) -> list[tuple[int, str, str, tuple[float, ...]]]:
    """(page, kind, firm name, rectangle) for every widget the firm's copy has."""
    out: list[tuple[int, str, str, tuple[float, ...]]] = []
    boxes: list[tuple[int, float, float, tuple[float, ...]]] = []
    for page in doc:
        for w in page.widgets():
            role, key = lay.role_of(page.number, w.field_name), lay.key_of(page.number, w.field_name)
            if role is not None:
                out.append((page.number, "text", f"Text Field{FIRM_TEXT_ORDER.index(role)}", tuple(w.rect)))
            elif key is not None:
                boxes.append((page.number, w.rect.y0, w.rect.x0, tuple(w.rect)))
    for n, (pi, _, _, rect) in enumerate(sorted(boxes)):
        out.append((pi, "box", f"Check Box{n}", rect))
    out.append((0, "text", f"Text Field{FIRM_TEXT_ORDER.index('signature_name')}", SIGNATURE_NAME_RECT))
    return out


def firm_style_blank() -> bytes:
    cat = catalog.load()
    doc = pymupdf.open(stream=COURT, filetype="pdf")
    wanted = _plan(doc, cat.blanks[cat.sha256])
    for page in doc:
        for xref in [w.xref for w in page.widgets()]:
            page.delete_widget(page.load_widget(xref))
    for pi, kind, name, rect in wanted:
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT if kind == "text" else pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_name = name
        w.rect = pymupdf.Rect(rect)
        if kind == "text":
            w.text_fontsize = 0
        doc[pi].add_widget(w)
    x = int(doc.xref_get_key(doc.pdf_catalog(), "AcroForm")[1].split()[0])
    doc.xref_set_key(x, "XFA", "null")
    return bytes(doc.tobytes(garbage=3, deflate=True))


# -- a firm's served sets, made from that blank (2026-12-13) -----------------------
#: An invented attorney block. Every value here is made up.
ATTORNEY = {
    "attorney_name": "Robin Q. Sample", "bar_number": "000001", "firm_name": "Sample & Lee LLP",
    "street": "1 Test Way", "city": "Faketown", "state": "CA", "zip": "90000",
    "telephone": "(555) 010-0000", "fax": "", "email": "robin@sample.example",
}  # fmt: skip


def firm_served(
    boxes: list[str] | tuple[str, ...],
    *,
    asking: str = "ALEX CLIENT",
    answering: str = "SAM DRIVER",
    set_number: str = "ONE",
    case_number: str = "XX-0001",
    attorney: dict[str, str] | None = None,
    blank: bytes | None = None,
) -> bytes:
    """A firm's served 2024 set on its own copy of the form: the firm-style blank
    filled with invented values and ``boxes``, as the firm saves it (no mark of ours)."""
    from tasks.drafting.forms import disc001, firm_blank
    from tasks.drafting.forms import form_fill as pf

    cat = catalog.load()
    d = firm_blank.derive(blank or firm_style_blank(), cat)
    values = {
        **(attorney or ATTORNEY), "county": "EXAMPLE", "case_number": case_number, "asking_party": asking,
        "answering_party": answering, "set_number": set_number, "attorney_for": asking,
        "short_title": "CLIENT v. DRIVER",
    }  # fmt: skip
    return pf.fill(d.blank, disc001.spec(cat).with_blank(d.layout), values, boxes)


def court_2008_served(
    boxes: list[str] | tuple[str, ...], *, asking: str = "", answering: str = "", set_number: str = ""
) -> bytes:
    """A served Rev. January 1, 2008 set: the court's own 2008 copy with ``boxes``
    checked and the three caption lines a set count reads typed (invented)."""
    from tasks.drafting.forms import form_fill as pf

    cat = catalog.load_any(revision=catalog.REV_2008)
    lay = cat.blanks[cat.sha256]
    src = forms_tool.build_catalog().SOURCE_2008.read_bytes()
    typed = {"asking_party": asking, "answering_party": answering, "set_number": set_number}
    with pf.open_pdf(src) as doc:
        for pi, w in pf.widgets(doc):
            key, role = lay.key_of(pi, w.field_name), lay.role_of(pi, w.field_name)
            if key is not None and pf.is_checkbox(w):
                pf.set_widget(w, key in boxes)
            elif role is not None and typed.get(role):
                pf.set_widget(w, typed[role])
        return bytes(doc.tobytes(garbage=3, deflate=True))
