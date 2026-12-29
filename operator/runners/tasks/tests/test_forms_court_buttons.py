"""A push button holding no value is never a field of the form (2026-12-13).

The court's fillable DISC-001 carries push buttons (Rev. January 1, 2024: a
court link on page 1, Print, Save, Reset and a warning on page 8). A firm
that serves on the court's own PDF keeps them, and the zero-extras rule
counted them as "widgets that are not form fields", so every such copy was
refused and the library could never hold a current-revision copy. A push
button is now outside every layout, at every revision; a radio button, a
list, a signature field or a text field no label names still refuses. Every
value typed here is invented."""

from __future__ import annotations

import dataclasses
import re
from typing import Callable

import pymupdf
import pytest

import forms_tool
from tasks.drafting.forms import blank_layout, catalog, checkbox, disc001, firm_blank, form_gate
from tasks.drafting.forms import form_fill as pf

BUILD = forms_tool.build_catalog()
COURT = BUILD.SOURCE.read_bytes()
COURT_2008 = BUILD.SOURCE_2008.read_bytes()
INVENTED = "Invented Example"


def _buttons(data: bytes) -> list[tuple[int, str]]:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [(p.number, w.field_name) for p in doc for w in p.widgets() if blank_layout.is_push_button(w)]


def _filled(data: bytes) -> bytes:
    """The court PDF filled the way an attorney's office fills it: every text
    field typed, every checkbox on, the push buttons left alone."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            for w in page.widgets():
                if w.field_type_string == "Text":
                    w.field_value = INVENTED
                    w.update()
                elif w.field_type_string == "CheckBox":
                    w.field_value = w.on_state()
                    w.update()
        return bytes(doc.tobytes())


def _with_widget(data: bytes, kind: int, rect: tuple[float, float, float, float]) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        w = pymupdf.Widget()
        w.field_type = kind
        w.field_name = "Invented Extra"
        w.rect = pymupdf.Rect(rect)
        if kind == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
            w.field_value = False
        doc[7].add_widget(w)
        return bytes(doc.tobytes())


def _with_signature_field(data: bytes) -> bytes:
    """An unsigned signature field (/FT /Sig), made from a text widget."""
    with pymupdf.open(
        stream=_with_widget(data, pymupdf.PDF_WIDGET_TYPE_TEXT, (400, 700, 560, 720)), filetype="pdf"
    ) as doc:
        xref = next(w.xref for w in doc[7].widgets() if w.field_name == "Invented Extra")
        doc.xref_set_key(xref, "FT", "/Sig")
        return bytes(doc.tobytes())


def test_the_court_pdfs_push_buttons_are_what_the_rule_ignores() -> None:
    assert len(_buttons(COURT)) == 5 and {p for p, _ in _buttons(COURT)} == {0, 7}
    assert len(_buttons(COURT_2008)) == 3


def test_no_catalogued_layout_names_a_push_button_at_any_revision() -> None:
    for rev, data in ((catalog.CURRENT, COURT), (catalog.REV_2008, COURT_2008)):
        cat = catalog.load_any(catalog.DISC_001, rev)
        names = {n for _, n in _buttons(data)}
        for lay in cat.blanks.values():
            assert not names & set(lay.extras)
            assert not names & ({f.name for f in lay.fields.values()} | {b.name for b in lay.boxes.values()})


def test_the_court_blank_still_passes_its_own_blank_check() -> None:
    assert pf.check_blank(COURT, disc001.spec()) == ()


def test_the_court_2024_pdf_derives_as_a_firm_copy_and_passes_the_blank_check() -> None:
    cat = catalog.load()
    derived = firm_blank.derive(COURT, cat, check=True)
    assert derived.layout.kind == "firm" and derived.layout.extras == ()
    assert sorted(derived.layout.fields) == sorted(set(catalog.ROLES) - {"signature_name"})
    assert tuple(derived.layout.boxes) == cat.box_keys
    assert _buttons(derived.blank) == []  # the court's buttons are deleted from a derived firm blank


def test_the_court_2024_pdf_filled_with_invented_values_derives_and_reads_back() -> None:
    filled = _filled(COURT)
    cat = catalog.load()
    derived = firm_blank.derive(filled, cat, check=True)
    assert pf.check_blank(derived.blank, disc001.spec(cat).with_blank(derived.layout)) == ()
    read = firm_blank.read_copy(filled, cat)
    assert read.on == frozenset(cat.box_keys)
    assert read.values["attorney_name"] == INVENTED and read.stray == ()


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda d: _with_widget(d, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON, (560, 740, 570, 750)), id="radio"),
        pytest.param(lambda d: _with_widget(d, pymupdf.PDF_WIDGET_TYPE_LISTBOX, (500, 700, 560, 740)), id="list"),
        pytest.param(_with_signature_field, id="signature"),
    ],
)
def test_a_copy_with_any_other_extra_widget_is_still_refused(make: Callable[[bytes], bytes]) -> None:
    firm_blank._DERIVED.clear()
    with pytest.raises(firm_blank.FirmBlankError, match="widgets that are not form fields"):
        firm_blank.derive(make(_filled(COURT)), catalog.load(), check=True)


def test_a_text_field_no_label_names_is_still_refused() -> None:
    extra = _with_widget(COURT, pymupdf.PDF_WIDGET_TYPE_TEXT, (400, 700, 560, 720))
    with pytest.raises(firm_blank.FirmBlankError, match="no label names"):
        firm_blank.derive(extra, catalog.load(), check=True)


def test_a_widget_the_layout_does_not_name_still_fails_the_blank_check() -> None:
    cat = catalog.load()
    derived = firm_blank.derive(COURT, cat, check=True)
    radio = _with_widget(derived.blank, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON, (560, 740, 570, 750))
    lay = dataclasses.replace(derived.layout, sha256=pf.sha256(radio))
    problems = pf.check_blank(radio, disc001.spec(cat).with_blank(lay))
    assert any("is not a field of this blank's layout" in p for p in problems)


def test_the_2008_revision_reads_as_before() -> None:
    cat = catalog.load_any(catalog.DISC_001, catalog.REV_2008)
    for data in (COURT_2008, _filled(COURT_2008)):
        firm_blank._DERIVED.clear()
        lay = firm_blank.derive(data, cat, check=False).layout
        assert lay.kind == "firm" and tuple(lay.boxes) == cat.box_keys
        assert sorted(lay.fields) == sorted(catalog.READ_ROLES)
        assert not {n for _, n in _buttons(data)} & set(lay.extras)
        assert lay.extras  # the 2008 build's other unlabelled widgets stay extras, allowed on a read-only layout


# -- a filed form carries no push button and no action ----------------------------

OLD = "Old Matter Caption Text"
VALUES = {
    "attorney_name": "Avery Q. Testperson", "bar_number": "000000", "firm_name": "Example Firm LLP",
    "street": "100 Invented Way", "city": "Exampleton", "state": "CA", "zip": "90000",
    "telephone": "(555) 010-0000", "attorney_for": "Plaintiff Robin Sample", "county": "EXAMPLE",
    "short_title": "SAMPLE v. PLACEHOLDER CO.", "case_number": "XX-0000000",
    "asking_party": "Plaintiff Robin Sample", "answering_party": "Defendant Placeholder Co.", "set_number": "ONE",
}  # fmt: skip
PLANNED_BOXES = ("1.1", "3.1", "4(a)(1)")
JS = "<</S/JavaScript/JS(app.alert\\(1\\);)>>"


def _served(data: bytes) -> bytes:
    """A served copy: every text field typed with an invented old value."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            for w in page.widgets():
                if w.field_type_string == "Text":
                    w.field_value = "Old Matter Value"
                    w.update()
        return bytes(doc.tobytes())


def _button(
    data: bytes,
    page: int,
    rect: tuple[float, ...],
    caption: str,
    *,
    fill: tuple[float, ...] | None = None,
    aa: str = "",
) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_BUTTON
        w.field_name = "Invented Stamp"
        w.rect = pymupdf.Rect(rect)
        w.button_caption = caption
        w.text_fontsize = 9
        if fill is not None:
            w.fill_color, w.border_width = fill, 0
        doc[page].add_widget(w)
        if aa:
            x = next(v.xref for v in doc[page].widgets() if v.field_name == "Invented Stamp")
            doc.xref_set_key(x, "AA", f"<</PO {aa}>>")
        return bytes(doc.tobytes())


def _with_document_scripts(data: bytes) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        cat = doc.pdf_catalog()
        doc.xref_set_key(cat, "OpenAction", JS)
        doc.xref_set_key(cat, "AA", f"<</WC {JS}>>")
        doc.xref_set_key(cat, "Names", f"<</JavaScript <</Names[(x) {JS}]>>>>")
        doc.xref_set_key(doc[0].xref, "AA", f"<</O {JS}>>")
        x = next(w.xref for w in doc[0].widgets() if w.field_type_string == "Text")
        doc.xref_set_key(x, "AA", f"<</K {JS}>>")
        return bytes(doc.tobytes())


def _box(key: str) -> tuple[int, tuple[float, ...]]:
    g = checkbox.geometry(catalog.load())[key]
    return g.page, g.widget


def _variants() -> list[tuple[str, bytes]]:
    served = _served(COURT)
    unplanned = next(k for k in catalog.load().box_keys if k not in PLANNED_BOXES)
    return [
        ("caption", _button(served, 0, (300, 740, 580, 770), OLD)),
        ("page-open script", _button(served, 0, (300, 740, 580, 770), "x", aa=JS)),
        ("mark over an unplanned box", _button(served, *_box(unplanned), "X")),
        ("white cover over a planned box", _button(served, *_box("1.1"), " ", fill=(1, 1, 1))),
        ("document, page and field scripts", _with_document_scripts(served)),
        ("the court's own buttons", served),
    ]


def _actions(pdf: bytes) -> list[str]:
    """Every action key left: the catalogue's, each page's, each annotation's."""
    found: list[str] = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        cat = doc.pdf_catalog()
        found += [k for k in ("OpenAction", "AA") if doc.xref_get_key(cat, k)[0] != "null"]
        if doc.xref_get_key(cat, "Names/JavaScript")[0] != "null":
            found.append("Names/JavaScript")
        for page in doc:
            if doc.xref_get_key(page.xref, "AA")[0] != "null":
                found.append(f"page {page.number + 1} AA")
            for w in page.widgets():
                found += [f"{w.field_name} {k}" for k in ("A", "AA") if doc.xref_get_key(w.xref, k)[0] != "null"]
        found += [
            f"a script in object {x}"
            for x in range(1, doc.xref_length())
            if re.search(r"/JavaScript(?!\s*null)|/JS\b", doc.xref_object(x))
        ]
    return found


def _fill(copy: bytes) -> bytes:
    cat = catalog.load()
    firm_blank._DERIVED.clear()
    derived = firm_blank.derive(copy, cat, check=True)
    spec = disc001.spec(cat).with_blank(derived.layout)
    planned = pf.plan(spec, derived.layout.sha256, VALUES, PLANNED_BOXES)
    pdf = pf.fill(derived.blank, spec, VALUES, PLANNED_BOXES, no_new_id=True)
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    return pdf


@pytest.mark.parametrize("label,copy", _variants(), ids=lambda v: v if isinstance(v, str) else "")
def test_a_filled_form_carries_no_push_button_no_caption_and_no_action(label: str, copy: bytes) -> None:
    pdf = _fill(copy)
    assert _buttons(pdf) == [], label
    assert _actions(pdf) == [], label
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert all(OLD not in p.get_text() for p in doc)
        assert all(w.field_name != "Invented Stamp" for p in doc for w in p.widgets())
        kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
        fields = doc.xref_object(int(ref.split()[0])) if kind == "xref" else ""
        assert "Invented Stamp" not in fields and "FooterButtons" not in str(
            [doc.xref_object(x) for x in range(1, doc.xref_length())]
        )
    assert OLD.encode() not in pdf and b"app.alert" not in pdf


def test_the_variant_copies_do_carry_what_the_filled_form_must_not() -> None:
    """The falsifier: each counter-example copy carries a button or an action."""
    for label, copy in _variants():
        assert _buttons(copy) or _actions(copy), label


def test_the_court_blank_itself_fills_with_no_button_and_no_action() -> None:
    cat = catalog.load()
    spec = disc001.spec(cat)
    planned = pf.plan(spec, cat.sha256, VALUES, PLANNED_BOXES)
    pdf = pf.fill(COURT, spec, VALUES, PLANNED_BOXES, no_new_id=True)
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    assert _buttons(pdf) == [] and _actions(pdf) == []


def test_a_push_button_on_a_blank_not_the_courts_fails_the_blank_check() -> None:
    cat = catalog.load()
    derived = firm_blank.derive(COURT, cat, check=True)
    with_button = _button(derived.blank, 0, (300, 740, 580, 770), "x")
    lay = dataclasses.replace(derived.layout, sha256=pf.sha256(with_button))
    problems = pf.check_blank(with_button, disc001.spec(cat).with_blank(lay))
    assert any("is not a field of this blank's layout" in p for p in problems)
