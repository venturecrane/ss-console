"""Each blank's layout, the blank check, and the blank-from-served tool.

The court's blank and a firm's own copy are different builds of one printed
form, so the catalogue keeps a layout per blank, keyed by its sha256, found
from the blank itself: a field's role from the label printed beside it, a
checkbox's number from the printed box it sits in. These tests read the
court PDF's widgets independently and hold its layout to them, build a
firm-style blank (``forms_firm_blank``: the firm's measured naming, no
buttons, a signature-name line) and hold its layout to the firm's measured
field order, and break blanks one way each. Every value written is invented."""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable

import pymupdf
import pytest

import forms_tool
from forms_firm_blank import FIRM_TEXT_ORDER, firm_style_blank
from jobs.drafting.forms import catalog, checkbox
from jobs.drafting.forms import disc001
from jobs.drafting.forms import form_fill as pf
from jobs.drafting.forms.form_spec import FormSpec

build_catalog = forms_tool.build_catalog()
blank_layout = build_catalog.blank_layout
COURT = build_catalog.SOURCE.read_bytes()
INVENTED = "Avery Q. Testperson"


def _tool() -> ModuleType:
    name = "forms_blank_from_served"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(build_catalog.SOURCE).parent / "blank_from_served.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _edit(data: bytes, change: Callable[[pymupdf.Document], None]) -> bytes:
    doc = pymupdf.open(stream=data, filetype="pdf")
    change(doc)
    return bytes(doc.tobytes())


def _with_firm(blank: bytes) -> FormSpec:
    """The catalogue with ``blank`` recorded as a firm blank, as ``--blank`` records it."""
    raw = catalog.raw_data()
    raw["blanks"][pf.sha256(blank)] = build_catalog.firm_layout(blank, raw)
    return disc001.spec(catalog.from_data(raw))


@pytest.fixture(scope="module")
def firm() -> bytes:
    return firm_style_blank()


# -- the court blank's layout ---------------------------------------------------


def test_every_role_is_a_label_the_layout_tool_reads() -> None:
    assert tuple(blank_layout.FIELD_LABELS) == catalog.ROLES
    assert blank_layout.OPTIONAL == catalog.OPTIONAL_ROLES


def test_the_court_layout_names_every_widget_of_the_court_pdf() -> None:
    cat = catalog.load()
    lay = cat.blanks[cat.sha256]
    doc = pymupdf.open(stream=COURT, filetype="pdf")
    text = {(p.number, w.field_name): w.rect for p in doc for w in p.widgets() if w.field_type_string == "Text"}
    assert {(f.page, f.name) for f in lay.fields.values()} == set(text)
    assert all(pf.same_rect(f.rect, text[(f.page, f.name)]) for f in lay.fields.values())
    assert sorted(lay.fields) == sorted(set(catalog.ROLES) - {"signature_name"})  # the court's has no such line
    # Print, Save, Reset, Warning and the court link are push buttons: never in a layout, not even as extras
    assert lay.kind == "court" and lay.extras == ()
    assert sum(1 for p in doc for w in p.widgets() if blank_layout.is_push_button(w)) == 5
    geo = checkbox.geometry(cat)
    assert tuple(lay.boxes) == cat.box_keys and all(pf.same_rect(w.rect, geo[k].widget) for k, w in lay.boxes.items())


@pytest.mark.parametrize(
    "role,ending",
    [("attorney_name", "AttyPartyInfo[0].Name[0]"), ("bar_number", "AttyBarNo[0]"), ("case_number", "CaseNumber[0]"),
     ("attorney_for", "AttyFor[0]"), ("zip", "Zip[0]"), ("date", "DateField1[0]"), ("definition_text", "FillText36[0]")],
)  # fmt: skip
def test_court_roles_whose_field_names_say_what_they_are(role: str, ending: str) -> None:
    cat = catalog.load()
    assert cat.blanks[cat.sha256].fields[role].name.endswith(ending)


def test_the_court_box_names_agree_with_the_numbers_they_sit_beside() -> None:
    cat = catalog.load()
    boxes = cat.blanks[cat.sha256].boxes
    assert boxes["2.1"].name.endswith(r"List2\.1[0].GenBkgrd[0]")
    assert boxes["50.6"].name.endswith("Contract6[0]")


def _field(x0: float, y0: float, x1: float, y1: float) -> SimpleNamespace:
    return SimpleNamespace(rect=pymupdf.Rect(x0, y0, x1, y1))


def test_nearest_field_takes_the_one_beside_the_label_over_one_below() -> None:
    label = pymupdf.Rect(10, 10, 50, 18)
    beside, below = _field(52, 10, 200, 18), _field(10, 20, 200, 28)
    assert blank_layout.nearest_field(label, [below, beside]) is beside
    assert blank_layout.nearest_field(label, [below]) is below


def test_nearest_field_refuses_a_tie_a_far_field_and_none() -> None:
    label = pymupdf.Rect(10, 10, 50, 18)
    with pytest.raises(ValueError, match="equally near"):
        blank_layout.nearest_field(label, [_field(52, 10, 100, 18), _field(52.2, 10, 120, 18)])
    with pytest.raises(LookupError, match="no field"):
        blank_layout.nearest_field(label, [_field(10, 300, 60, 310)])  # under it, but far down the page
    with pytest.raises(LookupError, match="no field"):
        blank_layout.nearest_field(label, [_field(300, 300, 400, 310)])


def test_a_layout_without_a_required_role_or_a_box_is_refused() -> None:
    raw = catalog.raw_data()
    court = raw["source"]["sha256"]
    del raw["blanks"][court]["fields"]["case_number"]
    with pytest.raises(catalog.CatalogueError, match="roles"):
        catalog.from_data(raw)
    raw = catalog.raw_data()
    del raw["blanks"][court]["boxes"]["17.1"]
    with pytest.raises(catalog.CatalogueError, match="one per box"):
        catalog.from_data(raw)


def test_the_catalogue_holds_a_printed_text_hash_for_every_page() -> None:
    cat = catalog.load()
    assert cat.pages == 8 and len(set(cat.page_text_sha256)) == 8
    assert pf.printed_text_sha256(COURT) == list(cat.page_text_sha256)


# -- a firm's own copy ------------------------------------------------------------


def test_a_firm_copy_maps_by_label_and_box_to_the_firms_measured_numbering(firm: bytes) -> None:
    lay = _with_firm(firm).layout(pf.sha256(firm))
    assert lay.kind == "firm" and lay.extras == ()
    assert {r: f.name for r, f in lay.fields.items()} == {r: f"Text Field{i}" for i, r in enumerate(FIRM_TEXT_ORDER)}
    assert lay.boxes["4(a)(1)"].name == "Check Box0" and lay.boxes["4(a)(1)"].page == 0
    assert sorted(int(w.name.split("Box")[1]) for w in lay.boxes.values()) == list(range(90))
    assert all(w.page >= 1 for k, w in lay.boxes.items() if k != "4(a)(1)")


def test_a_firm_copy_passes_the_blank_check_only_once_recorded(firm: bytes) -> None:
    (problem,) = pf.check_blank(firm, disc001.spec())
    assert problem.startswith(f"no layout for the blank {pf.sha256(firm)}")
    assert pf.check_blank(firm, _with_firm(firm)) == ()


def _add(kind: int, name: str) -> Callable[[pymupdf.Document], None]:
    def add(doc: pymupdf.Document) -> None:
        w = pymupdf.Widget()
        w.field_type = kind
        w.field_name = name
        w.rect = pymupdf.Rect(260, 760, 340, 780)
        if kind == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
            w.field_value = False
        doc[7].add_widget(w)

    return add


def test_a_firm_copy_with_a_push_button_maps_and_the_button_is_no_extra(firm: bytes) -> None:
    raw = build_catalog.firm_layout(_edit(firm, _add(pymupdf.PDF_WIDGET_TYPE_BUTTON, "Print")), catalog.raw_data())
    assert raw["extras"] == []


def test_a_firm_copy_with_a_radio_button_is_refused(firm: bytes) -> None:
    with pytest.raises(ValueError, match="not form fields"):
        build_catalog.firm_layout(_edit(firm, _add(pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON, "Choice")), catalog.raw_data())


def test_a_firm_copy_of_another_printing_is_refused(firm: bytes) -> None:
    def stamp(doc: pymupdf.Document) -> None:
        doc[2].insert_text((300, 760), "COPY")

    with pytest.raises(ValueError, match=r"pages \[3\]"):
        build_catalog.firm_layout(_edit(firm, stamp), catalog.raw_data())


def test_a_recorded_firm_blank_is_kept_by_a_rebuild(tmp_path: Path, firm: bytes) -> None:
    raw = catalog.raw_data()
    raw["blanks"][pf.sha256(firm)] = build_catalog.firm_layout(firm, raw)
    out = tmp_path / "catalogue.json"
    out.write_text(__import__("json").dumps(raw), encoding="utf-8")
    assert list(build_catalog.firm_blanks(out)) == [pf.sha256(firm)]


# -- the blank check --------------------------------------------------------------


def test_the_court_blank_passes_with_its_buttons() -> None:
    assert pf.check_blank(COURT, disc001.spec()) == ()


def _court_check(change: Callable[[pymupdf.Document], None]) -> tuple[str, ...]:
    """The blank check of a broken court copy, against the court layout (the copy's own sha is new)."""
    broken = _edit(COURT, change)
    raw = catalog.raw_data()
    raw["blanks"][pf.sha256(broken)] = raw["blanks"][raw["source"]["sha256"]]
    return pf.check_blank(broken, disc001.spec(catalog.from_data(raw)))


def test_a_page_short_is_refused() -> None:
    assert _court_check(lambda d: d.delete_page(7)) == ("the blank has 7 pages, not the form's 8",)


def test_printed_text_that_differs_is_refused_page_by_page() -> None:
    def stamp(doc: pymupdf.Document) -> None:
        doc[3].insert_text((300, 760), "COPY")

    assert _court_check(stamp) == ("page 4's printed text is not the catalogued form's",)


def test_a_field_with_a_value_is_refused() -> None:
    name = catalog.load().blanks[build_catalog.SOURCE_SHA256].fields["case_number"].name

    def type_in(doc: pymupdf.Document) -> None:
        for w in doc[0].widgets():
            if w.field_name == name:
                w.field_value = "XX-0001"
                w.update()

    assert _court_check(type_in) == (f"the field {name} is not empty",)


def test_a_checked_box_is_refused() -> None:
    box = catalog.load().blanks[build_catalog.SOURCE_SHA256].boxes["6.1"]

    def tick(doc: pymupdf.Document) -> None:
        for w in doc[box.page].widgets():
            if w.field_name == box.name:
                pf.set_widget(w, True)

    assert _court_check(tick) == (f"the field {box.name} is not empty",)


def test_a_missing_checkbox_and_an_extra_widget_are_refused() -> None:
    box = catalog.load().blanks[build_catalog.SOURCE_SHA256].boxes["9.1"]

    def drop_one(doc: pymupdf.Document) -> None:
        page = doc[box.page]
        page.delete_widget(next(w for w in page.widgets() if w.field_name == box.name))

    assert _court_check(drop_one) == ("box 9.1's checkbox is found 0 times on page 5, not once",)

    def add_one(doc: pymupdf.Document) -> None:
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_name = "Extra"
        w.rect = pymupdf.Rect(560, 700, 569, 709)
        doc[4].add_widget(w)

    assert _court_check(add_one) == ("the widget Extra on page 5 is not a field of this blank's layout",)


def test_a_role_whose_field_is_not_on_the_blank_is_refused() -> None:
    cat = catalog.load()
    lay = cat.blanks[cat.sha256]
    moved = dataclasses.replace(
        lay, fields={**lay.fields, "fax": dataclasses.replace(lay.fields["fax"], name="Renamed[0]")}
    )
    other = dataclasses.replace(disc001.spec(cat), blanks={cat.sha256: moved})
    problems = pf.check_blank(COURT, other)
    assert "the fax field (FAX NO.:) is found 0 times, not once" in problems
    assert f"the widget {lay.fields['fax'].name} on page 1 is not a field of this blank's layout" in problems


def test_bytes_that_are_not_a_pdf_are_refused_by_name() -> None:
    raw = catalog.raw_data()
    raw["blanks"][pf.sha256(b"not a pdf")] = raw["blanks"][raw["source"]["sha256"]]
    (problem,) = pf.check_blank(b"not a pdf", disc001.spec(catalog.from_data(raw)))
    assert problem.startswith("the blank does not open as a PDF")


# -- the blank from a served copy --------------------------------------------------


def _served(firm: bytes) -> bytes:
    """A 'served' firm copy: filled with invented values, an annotation and
    document metadata, as a firm's served PDF carries them."""
    filled = pf.fill(
        firm, _with_firm(firm), {"attorney_name": INVENTED, "case_number": "XX-0002"}, ["1.1", "2.1", "4(a)(1)"]
    )

    def dress(doc: pymupdf.Document) -> None:
        doc[0].add_text_annot((300, 300), INVENTED)
        doc.set_metadata({"author": INVENTED, "title": "Served set"})

    return _edit(filled, dress)


def _streams(data: bytes) -> bytes:
    doc = pymupdf.open(stream=data, filetype="pdf")
    out = b""
    for x in range(1, doc.xref_length()):
        out += doc.xref_object(x).encode("latin-1", "replace")
        if doc.xref_is_stream(x):
            out += doc.xref_stream(x) or b""
    return out


def test_a_served_copy_becomes_a_blank_with_no_trace_of_the_matter(firm: bytes) -> None:
    served = _served(firm)
    assert INVENTED.encode() in _streams(served)  # the falsifier: the served copy does carry it
    blank = _tool().blank_from_served(served)
    assert _tool().check_as_firm_blank(blank) == ()
    assert INVENTED.encode() not in _streams(blank)
    doc = pymupdf.open(stream=blank, filetype="pdf")
    assert not doc.metadata.get("author") and not doc.metadata.get("title")
    assert all(not list(p.annots()) for p in doc)


def test_the_tool_writes_nothing_when_the_copy_fails_the_check(tmp_path: Path, firm: bytes) -> None:
    src, out = tmp_path / "served.pdf", tmp_path / "blank.pdf"
    src.write_bytes(_edit(firm, lambda d: d.delete_page(0)))
    assert _tool().main([str(src), str(out)]) == 1
    assert not out.exists()
    src.write_bytes(_edit(firm, _add(pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON, "Choice")))  # a widget not of the form
    assert _tool().main([str(src), str(out)]) == 1
    assert not out.exists()
    src.write_bytes(_served(firm))
    assert _tool().main([str(src), str(out)]) == 0
    assert _tool().check_as_firm_blank(out.read_bytes()) == ()
