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
from typing import Callable

import pymupdf
import pytest

import forms_tool
from jobs.drafting.forms import blank_layout, catalog, disc001, firm_blank
from jobs.drafting.forms import form_fill as pf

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
    assert len(_buttons(derived.blank)) == 5  # kept, and ignored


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
