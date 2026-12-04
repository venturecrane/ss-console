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
from jobs.drafting.forms import catalog
from jobs.drafting.forms.form_spec import Layout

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
