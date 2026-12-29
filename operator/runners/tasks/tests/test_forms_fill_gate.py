"""The form filler and its two-read gate, on DISC-001's spec (the first form).

A fill with invented values round-trips through both reads (fields and page
pixels); each way a filled form can be wrong is planted in a copy and must be
named by the gate; the gate's own control must refuse a pixel reader that sees
nothing, or one that only echoes the plan; and a firm's own copy of the blank
(``forms_firm_blank``) fills by its own field names. A small made-up spec over
the same blank shows the filler and gate take any form's spec, never only
DISC-001's rules. Every value is invented."""

from __future__ import annotations

import dataclasses
from typing import Callable

import pymupdf
import pytest

import forms_tool
from forms_firm_blank import firm_style_blank
from tasks.drafting.forms import catalog, disc001
from tasks.drafting.forms import form_fill as pf
from tasks.drafting.forms import form_gate as gate
from tasks.drafting.forms.form_spec import FormSpec, Layout, PixelSeen

BLANK = forms_tool.build_catalog().SOURCE.read_bytes()
VALUES = {
    "attorney_name": "Avery Q. Testperson",
    "bar_number": "000000",
    "firm_name": "Example Firm LLP",
    "street": "100 Invented Way, Suite 1",
    "city": "Exampleton",
    "state": "CA",
    "zip": "90000",
    "telephone": "(555) 010-0000",
    "fax": "(555) 010-0001",
    "email": "nobody@example.invalid",
    "attorney_for": "Plaintiff Robin Sample",
    "county": "EXAMPLE",
    "short_title": "SAMPLE v. PLACEHOLDER CO.",
    "case_number": "XX-0000000",
    "asking_party": "Plaintiff Robin Sample",
    "answering_party": "Defendant Placeholder Co.",
    "set_number": "ONE",
}
NUMBERS = ("1.1", "3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "4.1", "4.2", "12.1", "17.1", "20.1", "50.6")
ON = (*NUMBERS, "4(a)(1)")  # the interrogatories and the definition box


@pytest.fixture(scope="module")
def spec() -> FormSpec:
    return disc001.spec()


@pytest.fixture(scope="module")
def lay(spec: FormSpec) -> Layout:
    return spec.layout(catalog.load().sha256)  # the court's blank


@pytest.fixture(scope="module")
def planned(spec: FormSpec, lay: Layout) -> pf.Planned:
    return pf.plan(spec, lay.sha256, VALUES, ON)


@pytest.fixture(scope="module")
def filled(spec: FormSpec) -> bytes:
    return pf.fill(BLANK, spec, VALUES, ON)


def _edit(data: bytes, change: Callable[[pymupdf.Document], None]) -> bytes:
    doc = pymupdf.open(stream=data, filetype="pdf")
    change(doc)
    return bytes(doc.tobytes())


def _set_role(lay: Layout, role: str, value: str) -> Callable[[pymupdf.Document], None]:
    def change(doc: pymupdf.Document) -> None:
        f = lay.fields[role]
        for w in doc[f.page].widgets():
            if w.field_name == f.name:
                pf.set_widget(w, value)

    return change


# -- the fill ----------------------------------------------------------------


def test_fill_round_trips_through_the_field_read(lay: Layout, filled: bytes) -> None:
    read = gate.read_fields(filled, lay)
    assert read.on == frozenset(ON)
    assert {r: v for r, v in read.values.items() if v} == VALUES
    assert read.values["date"] == "" and read.values["definition_text"] == ""
    assert read.stray == () and read.pages == 8 and not read.xfa


def test_every_box_not_planned_is_explicitly_off_and_the_form_stays_fillable(
    spec: FormSpec, lay: Layout, filled: bytes
) -> None:
    doc = pymupdf.open(stream=filled, filetype="pdf")
    states = {}
    for pi, page in enumerate(doc):
        for w in page.widgets():
            if w.field_type_string == "CheckBox":
                states[lay.key_of(pi, w.field_name)] = doc.xref_get_key(w.xref, "V")[1]
    assert set(states) == set(spec.box_keys)  # 90 live checkboxes: nothing was flattened
    assert {k for k, v in states.items() if v == "/Off"} == set(spec.box_keys) - set(ON)
    assert all(states[k] not in ("/Off", "null") for k in ON)


def test_the_page_images_show_exactly_the_planned_boxes(spec: FormSpec, filled: bytes) -> None:
    seen = spec.read_pixels(filled)
    assert seen.unreadable == ()
    assert seen.on == frozenset(ON)


def test_definition_box_two_carries_its_typed_definition(spec: FormSpec, lay: Layout) -> None:
    text = "INCIDENT means the invented event of the sample matter."
    out = pf.fill(BLANK, spec, {**VALUES, "definition_text": text}, ("1.1", "4(a)(2)"))
    read = gate.read_fields(out, lay)
    assert read.values["definition_text"] == text and read.on == {"1.1", "4(a)(2)"}


@pytest.mark.parametrize(
    "values,boxes,problem",
    [({}, ("1.1", "99.1", "4(a)(1)"), "99.1 is not a box on DISC-001"),
     ({}, ("1.1", "1.1", "4(a)(1)"), "1.1 is listed more than once"),
     ({}, ("4(a)(1)",), "no interrogatory is checked"),
     ({"signature": "x"}, ("1.1", "4(a)(1)"), "'signature' is not a field role"),
     ({"date": "January 1, 2099"}, ("1.1", "4(a)(1)"), "the date line is never typed on DISC-001"),
     ({"signature_name": "A. Person"}, ("1.1", "4(a)(1)"), "the signature_name line is never typed"),
     ({"case_number": "XX\n1"}, ("1.1", "4(a)(1)"), "stray line breaks"),
     ({"case_number": " XX-1"}, ("1.1", "4(a)(1)"), "stray line breaks or edge spaces"),
     ({}, ("1.1",), "exactly one of the form's definition boxes"),
     ({}, ("1.1", "4(a)(1)", "4(a)(2)"), "exactly one of the form's definition boxes"),
     ({}, ("1.1", "4(a)(2)"), "typed INCIDENT definition goes with box 4(a)(2)"),
     ({"definition_text": "x"}, ("1.1", "4(a)(1)"), "typed INCIDENT definition goes with box 4(a)(2)")],
)  # fmt: skip
def test_a_plan_the_form_cannot_carry_is_refused(
    spec: FormSpec, lay: Layout, values: dict[str, str], boxes: tuple[str, ...], problem: str
) -> None:
    with pytest.raises(pf.FillError) as err:
        pf.plan(spec, lay.sha256, values, boxes)
    assert any(problem in p for p in err.value.problems)


def test_a_plan_keeps_the_boxes_in_form_order(spec: FormSpec, lay: Layout) -> None:
    assert pf.plan(spec, lay.sha256, {}, ("4(a)(1)", "17.1", "1.1")).boxes == ("1.1", "17.1", "4(a)(1)")


def test_fill_refuses_a_blank_that_fails_the_blank_check(spec: FormSpec, lay: Layout, filled: bytes) -> None:
    with pytest.raises(pf.FillError) as err:
        pf.fill(filled, spec, VALUES, ON)  # a filled form is not a recorded blank
    assert err.value.problems[0].startswith("no layout for the blank")
    recorded = dataclasses.replace(spec, blanks={**spec.blanks, pf.sha256(filled): lay})
    with pytest.raises(pf.FillError) as err:  # nor is it one when its bytes are recorded under the court layout
        pf.fill(filled, recorded, VALUES, ON)
    assert sum(p.endswith("is not empty") for p in err.value.problems) == len(VALUES) + len(ON)


# -- the gate ----------------------------------------------------------------


def test_the_gate_passes_a_true_fill(spec: FormSpec, filled: bytes, planned: pf.Planned) -> None:
    result = gate.check(filled, spec, planned)
    assert (result.code, result.differences) == (gate.OK, ())


def test_a_box_turned_off_and_one_turned_on_is_named_by_both_reads(
    spec: FormSpec, lay: Layout, filled: bytes, planned: pf.Planned
) -> None:
    result = gate.check(gate.flipped(filled, lay, "17.1", "6.1"), spec, planned)
    assert result.code == gate.MISMATCH
    assert set(result.differences) == {
        "the fields show box 17.1 empty, but the plan checks it",
        "the fields show box 6.1 checked, but the plan leaves it empty",
        "the page images show box 17.1 empty, but the plan checks it",
        "the page images show box 6.1 checked, but the plan leaves it empty",
    }


def test_a_box_whose_value_is_on_and_picture_off_is_named_by_both_reads(
    spec: FormSpec, lay: Layout, filled: bytes, planned: pf.Planned
) -> None:
    """The field's value says on while its appearance is Off (a viewer shows the
    box empty): the box is its appearance (``form_fill.is_on``), so the field
    read sees it empty too, as the pixel read does."""
    box = lay.boxes["12.1"]

    def field_on_picture_off(doc: pymupdf.Document) -> None:
        for w in doc[box.page].widgets():
            if w.field_name == box.name:
                doc.xref_set_key(w.xref, "AS", "/Off")

    result = gate.check(_edit(filled, field_on_picture_off), spec, planned)
    assert result.code == gate.MISMATCH
    assert set(result.differences) == {
        "the fields show box 12.1 empty, but the plan checks it",
        "the page images show box 12.1 empty, but the plan checks it",
    }


def test_wrong_text_unplanned_text_a_stray_field_xfa_and_an_extra_page_are_each_named(
    spec: FormSpec, lay: Layout, filled: bytes, planned: pf.Planned
) -> None:
    def spoil(doc: pymupdf.Document) -> None:
        _set_role(lay, "case_number", "XX-9999999")(doc)
        _set_role(lay, "date", "January 1, 2099")(doc)
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.field_name = "Stray"
        w.rect = pymupdf.Rect(400, 700, 500, 712)
        w.field_value = "planted"
        doc[2].add_widget(w)
        x = int(doc.xref_get_key(doc.pdf_catalog(), "AcroForm")[1].split()[0])
        doc.xref_set_key(x, "XFA", "[]")
        doc.new_page()

    result = gate.check(_edit(filled, spoil), spec, planned)
    assert result.code == gate.MISMATCH
    assert set(result.differences) == {
        "the filled form has 9 pages, not the form's 8",
        "the filled form still carries its XFA copy, which some viewers show instead of the fields",
        "the case_number field holds 10 characters that are not the planned 10",
        "the date field holds text the plan leaves empty",
        "the field Stray carries a value no plan put there",
    }
    assert not any(v in d for d in result.differences for v in ("XX-9999999", "2099", "planted"))


def test_a_role_missing_from_the_filled_form_is_named(
    spec: FormSpec, lay: Layout, filled: bytes, planned: pf.Planned
) -> None:
    f = lay.fields["fax"]

    def drop(doc: pymupdf.Document) -> None:
        for w in doc[f.page].widgets():
            if w.field_name == f.name:
                doc[f.page].delete_widget(w)
                return

    result = gate.check(_edit(filled, drop), spec, planned)
    assert result.differences == ("the fax field is missing from the filled form",)


def test_bytes_that_do_not_open_are_a_named_mismatch(spec: FormSpec, planned: pf.Planned) -> None:
    result = gate.check(b"%PDF-broken", spec, planned)
    assert result.code == gate.MISMATCH and result.differences[0].startswith("the filled form could not be read back")


def test_a_plan_for_an_unknown_blank_is_refused(spec: FormSpec, filled: bytes, planned: pf.Planned) -> None:
    other = dataclasses.replace(planned, blank_sha256="0" * 64)
    result = gate.check(filled, spec, other)
    assert result.code == gate.MISMATCH and result.differences[0].startswith("no layout for the blank 000")


# -- the control -------------------------------------------------------------


def test_the_control_boxes_are_one_planned_and_one_not(spec: FormSpec, lay: Layout, planned: pf.Planned) -> None:
    assert gate.control_boxes(planned, spec) == ("1.1", "2.1")  # 1.1 is section 1's only number
    assert gate.control_boxes(pf.Planned(lay.sha256, {}, ("4(a)(1)",)), spec) == ("4(a)(1)", "1.1")
    assert gate.control_boxes(pf.Planned(lay.sha256, {}, ()), spec) is None
    assert gate.control_boxes(pf.Planned(lay.sha256, {}, spec.box_keys), spec) is None


def test_a_pixel_reader_that_sees_nothing_makes_the_gate_refuse(
    spec: FormSpec, filled: bytes, planned: pf.Planned
) -> None:
    result = gate.check(filled, spec, planned, pixels=lambda pdf: PixelSeen(frozenset()))
    assert result.code == gate.MISMATCH
    assert any(d.startswith("control: the pixel read") for d in result.differences)


def test_a_pixel_reader_that_echoes_the_plan_is_refused_by_the_control_alone(
    spec: FormSpec, filled: bytes, planned: pf.Planned
) -> None:
    """It agrees with the plan on the real fill, so only the control can catch it."""
    result = gate.check(filled, spec, planned, pixels=lambda pdf: PixelSeen(planned.on))
    assert result.code == gate.MISMATCH
    assert len(result.differences) == 1 and result.differences[0].startswith("control: the pixel read")


def test_a_field_read_that_cannot_see_the_planted_change_is_refused(
    spec: FormSpec, lay: Layout, filled: bytes, planned: pf.Planned, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = gate.read_fields
    first = real(filled, lay)
    monkeypatch.setattr(gate, "read_fields", lambda pdf, c: first if pdf != filled else real(pdf, c))
    result = gate.check(filled, spec, planned)
    assert [d for d in result.differences if d.startswith("control:")] == [
        "control: the field read of a copy with box 1.1 turned off and box 2.1 turned on saw nothing "
        "turned off and nothing turned on, so the gate cannot trust it"
    ]


# -- any form's spec ------------------------------------------------------------


def test_the_filler_and_gate_follow_the_spec_they_are_given(spec: FormSpec, lay: Layout) -> None:
    """A made-up second form over the same blank: its own rules (none of
    DISC-001's), its own never-typed line, its own pixel reader. A plan with
    no interrogatory and no definition box fills and passes; its never-typed
    line is refused; a planted box is caught by its reader."""
    seen: list[bytes] = []

    def pixels(pdf: bytes) -> PixelSeen:
        seen.append(pdf)
        return spec.read_pixels(pdf)

    other = dataclasses.replace(
        spec, form="TEST-000", never_typed=frozenset({"fax"}), rules=lambda values, boxes: [], read_pixels=pixels
    )
    out = pf.fill(BLANK, other, {"case_number": "XX-1", "date": "January 1, 2099"}, ("2.1",))
    planned = pf.plan(other, lay.sha256, {"case_number": "XX-1", "date": "January 1, 2099"}, ("2.1",))
    assert gate.check(out, other, planned) == gate.GateResult(gate.OK)
    assert len(seen) == 2  # the plan's read and the control's
    with pytest.raises(pf.FillError, match="the fax line is never typed on TEST-000"):
        pf.plan(other, lay.sha256, {"fax": "1"}, ("2.1",))
    result = gate.check(gate.flipped(out, lay, "2.1", "9.1"), other, planned)
    assert "the page images show box 9.1 checked, but the plan leaves it empty" in result.differences


def test_a_plan_that_leaves_no_box_to_plant_the_control_in_is_refused(spec: FormSpec, lay: Layout) -> None:
    """Every box checked: no unplanned box to turn on, so neither read can be tested."""
    other = dataclasses.replace(spec, rules=lambda values, boxes: [])
    out = pf.fill(BLANK, other, {}, spec.box_keys)
    result = gate.check(out, other, pf.plan(other, lay.sha256, {}, spec.box_keys))
    assert result.differences == (
        "control: the plan leaves no box to turn off and one to turn on, so neither read can be tested",
    )


# -- a firm's own copy --------------------------------------------------------


@pytest.fixture(scope="module")
def firm() -> tuple[bytes, FormSpec]:
    """A firm-style blank (``forms_firm_blank``) and DISC-001's spec with its layout recorded."""
    blank = firm_style_blank()
    raw = catalog.raw_data()
    raw["blanks"][pf.sha256(blank)] = forms_tool.build_catalog().firm_layout(blank, raw)
    return blank, disc001.spec(catalog.from_data(raw))


def test_a_firm_copy_fills_by_its_own_field_names_and_passes_the_gate(firm: tuple[bytes, FormSpec]) -> None:
    blank, fspec = firm
    lay = fspec.layout(pf.sha256(blank))
    out = pf.fill(blank, fspec, VALUES, ON)
    doc = pymupdf.open(stream=out, filetype="pdf")
    by_name = {w.field_name: w.field_value for p in doc for w in p.widgets()}
    assert by_name["Text Field1"] == VALUES["attorney_name"] and by_name["Text Field13"] == VALUES["case_number"]
    assert not by_name["Text Field17"] and not by_name["Text Field18"]  # date and signature name stay empty
    assert by_name[lay.boxes["4(a)(1)"].name] not in ("Off", "", None)
    assert gate.check(out, fspec, pf.plan(fspec, lay.sha256, VALUES, ON)) == gate.GateResult(gate.OK)


def test_a_plan_for_one_blank_does_not_pass_on_another(filled: bytes, firm: tuple[bytes, FormSpec]) -> None:
    """The court fill read through the firm layout names none of its fields."""
    blank, fspec = firm
    result = gate.check(filled, fspec, pf.plan(fspec, pf.sha256(blank), VALUES, ON))
    assert result.code == gate.MISMATCH
    assert "the attorney_name field is missing from the filled form" in result.differences
