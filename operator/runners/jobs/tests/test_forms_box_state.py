"""A checkbox is checked as its page prints it: its appearance state, not its
field's value (2026-12-14). Every copy here is the court's own blank with
invented states; nothing comes from a firm's file.

11 of the firm's 20 served copies were refused because the field read and the
pixel read of their boxes disagreed on exactly one box each (2.5, or 4(a)(2)).
The pixel read is right on every box of both revisions (each set on with the
court's own appearance reads checked, each off reads empty); the field read
took a field's /V for the box, and /V is not the box: the court's 4(a)(1) and
4(a)(2) are one XFA choice saved into two AcroForm fields, so a copy with
4(a)(1) chosen can carry /V /1 on 4(a)(2), whose on-state is /2; and a field
can keep /V on while its appearance is Off. What printed is what the court
received, so the appearance state is the box."""

from __future__ import annotations

from typing import Any

import pymupdf
import pytest

import forms_tool
from jobs.drafting.forms import caption, catalog, checkbox, disc001, firm_blank
from jobs.drafting.forms import form_fill as pf
from jobs.drafting.forms.form_gate import read_fields

BUILD = forms_tool.build_catalog()
REVISIONS = [(catalog.CURRENT, BUILD.SOURCE), (catalog.REV_2008, BUILD.SOURCE_2008)]


def _cat(rev: str) -> catalog.Catalogue:
    return catalog.load_any(catalog.DISC_001, rev)


def _set(data: bytes, cat: catalog.Catalogue, states: dict[str, tuple[str | None, str | None]]) -> bytes:
    """Each box key -> (its /AS, its /V), written as raw names (None leaves it),
    on the court's own widgets and appearances: no appearance is regenerated."""
    lay = cat.blanks[cat.sha256]
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for key, (state, value) in states.items():
            box = lay.boxes[key]
            page = doc[box.page]
            w = next(w for w in page.widgets() if w.field_name == box.name)
            on = w.on_state()
            for k, v in (("AS", state), ("V", value)):
                if v is not None:
                    doc.xref_set_key(w.xref, k, f"/{on if v == 'ON' else v}")
        return bytes(doc.tobytes())


def _reads(data: bytes, cat: catalog.Catalogue) -> tuple[frozenset[str], frozenset[str]]:
    lay = cat.blanks[cat.sha256]
    return read_fields(data, lay).on, disc001.read_pixels(cat, data).on


@pytest.mark.parametrize("rev,src", REVISIONS, ids=["2024", "2008"])
def test_every_box_reads_the_same_both_ways_on_with_the_courts_own_appearance(rev: str, src: Any) -> None:
    cat = _cat(rev)
    data = src.read_bytes()
    on = _set(data, cat, {k: ("ON", "ON") for k in cat.box_keys})
    assert _reads(on, cat) == (frozenset(cat.box_keys), frozenset(cat.box_keys))
    assert _reads(data, cat) == (frozenset(), frozenset())


def test_a_value_naming_another_choice_is_not_this_box() -> None:
    """4(a)(1) chosen: its field on, and 4(a)(2)'s field carrying the same /V /1 with its appearance Off."""
    cat = _cat(catalog.CURRENT)
    copy = _set(BUILD.SOURCE.read_bytes(), cat, {"4(a)(1)": ("ON", "ON"), "4(a)(2)": ("Off", "1")})
    with pymupdf.open(stream=copy, filetype="pdf") as doc:  # the falsifier: the value alone reads "on"
        box = cat.blanks[cat.sha256].boxes["4(a)(2)"]
        page = doc[box.page]
        w = next(w for w in page.widgets() if w.field_name == box.name)
        assert str(w.field_value) not in ("Off", "")
    fields, pixels = _reads(copy, cat)
    assert fields == pixels == frozenset({"4(a)(1)"})


@pytest.mark.parametrize(
    "rev,src,key", [(catalog.CURRENT, BUILD.SOURCE, "2.5"), (catalog.REV_2008, BUILD.SOURCE_2008, "2.5")]
)
def test_a_value_on_with_its_appearance_off_reads_unchecked_both_ways(rev: str, src: Any, key: str) -> None:
    cat = _cat(rev)
    copy = _set(src.read_bytes(), cat, {"2.1": ("ON", "ON"), key: ("Off", "ON")})
    fields, pixels = _reads(copy, cat)
    assert fields == pixels == frozenset({"2.1"})


def test_an_appearance_on_with_no_value_reads_checked_both_ways() -> None:
    cat = _cat(catalog.CURRENT)
    copy = _set(BUILD.SOURCE.read_bytes(), cat, {"2.5": ("ON", None)})
    fields, pixels = _reads(copy, cat)
    assert fields == pixels == frozenset({"2.5"})


def test_a_firm_copy_reads_its_boxes_as_printed_through_its_derived_layout() -> None:
    cat = _cat(catalog.CURRENT)
    copy = _set(
        BUILD.SOURCE.read_bytes(),
        cat,
        {"1.1": ("ON", "ON"), "4(a)(1)": ("ON", "ON"), "4(a)(2)": ("Off", "1"), "2.5": ("Off", "ON")},
    )
    firm_blank._DERIVED.clear()
    assert firm_blank.read_copy(copy, cat).on == disc001.read_pixels(cat, copy).on == frozenset({"1.1", "4(a)(1)"})


def test_our_own_fill_sets_the_appearance_and_reads_back_checked() -> None:
    cat = _cat(catalog.CURRENT)
    spec = disc001.spec(cat)
    values = {"case_number": "XX-0000000", "definition_text": "the invented collision of January 2, 2026"}
    boxes = ("2.5", "4(a)(2)")
    pdf = pf.fill(BUILD.SOURCE.read_bytes(), spec, values, boxes, no_new_id=True)
    assert _reads(pdf, cat) == (frozenset(boxes), frozenset(boxes))


# -- the pixel read measures the ink a mark adds over the blank -------------------------


def _faint_true(data: bytes, cat: catalog.Catalogue, keys: tuple[str, ...], size: float = 3.0) -> bytes:
    """Each box in ``keys`` given an Acrobat-style appearance: on-state /True, a
    small thin ZapfDingbats check, value and appearance /True."""
    lay = cat.blanks[cat.sha256]
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for key in keys:
            box = lay.boxes[key]
            page = doc[box.page]
            w = next(w for w in page.widgets() if w.field_name == box.name)
            r = w.rect
            form = doc.get_new_xref()
            doc.update_object(
                form,
                f"<</Type/XObject/Subtype/Form/BBox[0 0 {r.width} {r.height}]"
                "/Resources<</Font<</ZaDb <</Type/Font/Subtype/Type1/BaseFont/ZapfDingbats>>>>>>>>",
            )
            x, y = (r.width - size * 0.7) / 2, (r.height - size * 0.7) / 2
            doc.update_stream(form, f"q 0 g BT /ZaDb {size} Tf {x:.2f} {y:.2f} Td (4) Tj ET Q".encode())
            doc.xref_set_key(w.xref, "AP", f"<</N<</True {form} 0 R>>>>")
            doc.xref_set_key(w.xref, "AS", "/True")
            doc.xref_set_key(w.xref, "V", "/True")
        return bytes(doc.tobytes())


def _heavy_frame(data: bytes, cat: catalog.Catalogue, key: str) -> bytes:
    """A firm's heavier frame drawn in the page around one empty box: ink inside the read region."""
    box = checkbox.geometry(cat)[key]
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        doc[box.page].draw_rect(pymupdf.Rect(box.rect) + (1, 1, -1, -1), color=(0, 0, 0), width=2.5)
        return bytes(doc.tobytes())


@pytest.mark.parametrize("rev,src", REVISIONS, ids=["2024", "2008"])
def test_every_box_on_reads_checked_over_its_own_blank(rev: str, src: Any) -> None:
    cat = _cat(rev)
    data = src.read_bytes()
    on = _set(data, cat, {k: ("ON", "ON") for k in cat.box_keys})
    assert disc001.read_pixels(cat, on, baseline=data).on == frozenset(cat.box_keys)
    assert disc001.read_pixels(cat, data, baseline=data).on == frozenset()


def test_a_faint_acrobat_check_reads_checked_both_ways() -> None:
    cat = _cat(catalog.CURRENT)
    data = BUILD.SOURCE.read_bytes()
    copy = _faint_true(data, cat, ("2.5", "12.1"))
    ratios = checkbox.pixel_read(checkbox.form_pages(copy), checkbox.geometry(cat), cat).ratios
    assert checkbox.ADDED_MIN < min(ratios["2.5"], ratios["12.1"]) < checkbox.FILLED_MIN  # the falsifier: faint
    firm_blank._DERIVED.clear()
    blank = firm_blank.derive(copy, cat).blank
    assert read_fields(copy, cat.blanks[cat.sha256]).on == frozenset({"2.5", "12.1"})
    assert disc001.read_pixels(cat, copy, baseline=blank).on == frozenset({"2.5", "12.1"})


def test_an_empty_box_with_a_heavy_frame_reads_empty_over_its_blank() -> None:
    cat = _cat(catalog.CURRENT)
    copy = _heavy_frame(BUILD.SOURCE.read_bytes(), cat, "2.5")
    assert "2.5" in disc001.read_pixels(cat, copy).on  # the falsifier: with no baseline the frame reads as a mark
    firm_blank._DERIVED.clear()
    blank = firm_blank.derive(copy, cat).blank
    assert disc001.read_pixels(cat, copy, baseline=blank).on == frozenset()
    assert read_fields(copy, cat.blanks[cat.sha256]).on == frozenset()


# -- the attorney a NAME field prints ----------------------------------------------------


@pytest.mark.parametrize(
    "value,same",
    [
        ("Avery Q. Testperson", True),
        ("Avery Q. Testperson, Esq.\nExample Firm LLP\n100 Invented Way\nExampleton, CA 90000", True),
        ("Avery Q. Testperson (SBN 000000)\nExample Firm LLP", True),
        ("\n  Avery Q Testperson\nExample Firm LLP", True),
        ("Robin Sample, Esq.\nExample Firm LLP", False),
        ("Example Firm LLP\nAvery Q. Testperson", False),
        ("", False),
    ],
)
def test_a_name_field_holding_the_whole_block_prints_its_first_line(value: str, same: bool) -> None:
    assert caption.same_attorney(value, "Avery Q. Testperson") is same
