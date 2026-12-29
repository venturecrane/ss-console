"""A filing header in a served copy's margin is removed; a dangling reference
reads as null (2026-12-14). Every copy here is the court's own blank with an
invented mark; nothing comes from a firm's file.

A firm's system can stamp a header or footer (a filing or document-management
line, which can carry the served matter's name or number) on the copies it
serves. Text wholly in a page's top or bottom margin, outside the
court's printed text and clear of every field, is removed where it is drawn
before the printed check, which must then match the court's form exactly. A
mark anywhere else, or one that cannot be removed cleanly, leaves the copy
refused.

A reference to an object number the file does not have is null (PDF 32000-1
7.3.10): a dangling action is no action, a dangling field-tree entry is no
field; a page that draws a picture the file lacks is still refused."""

from __future__ import annotations

import re
import struct
from typing import Any

import pymupdf
import pytest

import forms_tool
from tasks.drafting.forms import catalog, disc001, firm_blank, form_gate, form_keep
from tasks.drafting.forms import form_fill as pf

COURT = forms_tool.build_catalog().SOURCE.read_bytes()
STAMP = "FILED ZQXOLDMATTER 2025-0001 REC 12/01/2025"
VALUES = {"attorney_name": "Avery Q. Testperson", "case_number": "XX-0000000", "set_number": "ONE"}
BOXES = ("1.1", "4(a)(1)")


def _edit(data: bytes, fn: Any) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        fn(doc)
        return bytes(doc.tobytes())


def _stamp_text(page_no: int, y: float, x: float = 300) -> Any:
    def stamp(doc: pymupdf.Document) -> None:
        doc[page_no].insert_text((x, y), STAMP, fontsize=7)

    return stamp


def _refused_without_removal(copy: bytes) -> bool:
    """The falsifier: the cleared copy, margins untouched, fails the printed check."""
    try:
        firm_blank.layout_of(firm_blank.clear(copy), catalog.load())
    except ValueError:
        return True
    return False


def _derive(copy: bytes) -> firm_blank.Derived:
    firm_blank._DERIVED.clear()
    return firm_blank.derive(copy, catalog.load(), check=True)


def _text(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return " ".join(p.get_text() for p in doc)


def _fill(derived: firm_blank.Derived) -> bytes:
    cat = catalog.load()
    spec = disc001.spec(cat).with_blank(derived.layout)
    planned = pf.plan(spec, derived.layout.sha256, VALUES, BOXES)
    pdf = pf.fill(derived.blank, spec, VALUES, BOXES, no_new_id=True)
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    return pdf


def test_the_catalogue_holds_the_courts_own_lines_in_each_band() -> None:
    cat = catalog.load()
    assert len(cat.page_band_lines) == cat.pages
    assert [[list(r) for r in page] for page in cat.page_band_lines] == pf.printed_band_lines(COURT)
    assert all(cat.page_band_lines)  # every page prints in its top band: "DISC-001" at the least


def _cropped(inset: float) -> Any:
    def crop(doc: pymupdf.Document) -> None:
        for page in doc:
            mb = page.mediabox
            page.set_cropbox(pymupdf.Rect(mb.x0 + inset, mb.y0 + inset, mb.x1 - inset, mb.y1 - inset))

    return crop


def _both(*edits: Any) -> Any:
    def both(doc: pymupdf.Document) -> None:
        for e in edits:
            e(doc)

    return both


@pytest.mark.parametrize(
    "stamp",
    [
        pytest.param(_stamp_text(0, 20), id="text header, page 1"),
        pytest.param(_stamp_text(5, 785, x=40), id="text footer, page 6"),
        pytest.param(_stamp_text(0, 38, x=40), id="a header in the same row as the court's DISC-001"),
        pytest.param(_both(_cropped(18), _stamp_text(0, 14, x=40)), id="a header on a copy with a crop box"),
        pytest.param(_both(_cropped(18), _stamp_text(0, 20, x=40)), id="a header in the crop box's row of DISC-001"),
    ],
)
def test_a_mark_in_the_margin_is_removed_and_the_copy_derives(stamp: Any) -> None:
    copy = _edit(COURT, stamp)
    assert STAMP in _text(copy)  # the falsifier: the copy carries the mark
    derived = _derive(copy)
    assert STAMP not in _text(derived.blank)
    pdf = _fill(derived)
    assert STAMP not in _text(pdf) and "ZQXOLDMATTER" not in _text(pdf)


def test_a_text_header_fails_the_printed_check_unless_removed() -> None:
    assert _refused_without_removal(_edit(COURT, _stamp_text(0, 20)))


def test_a_mark_over_a_field_is_refused() -> None:
    with pymupdf.open(stream=COURT, filetype="pdf") as doc:
        field = next(w.rect for w in doc[0].widgets() if w.field_type_string == "Text")
    copy = _edit(COURT, _stamp_text(0, field.y1 - 2, x=field.x0 + 2))
    with pytest.raises(firm_blank.FirmBlankError, match=r"printed pages are not the court form's \(pages \[1\]\)"):
        _derive(copy)


def test_a_mark_that_touches_the_courts_own_text_is_refused() -> None:
    """A header that runs into the court's "DISC-001" at the top right is not
    removed (its redaction would reach the court's text): the copy stays refused."""
    x0, y0, _x1, y1 = catalog.load().page_band_lines[0][0]
    copy = _edit(COURT, _stamp_text(0, (y0 + y1) / 2 + 2, x=x0 - 60))
    with pytest.raises(firm_blank.FirmBlankError, match=r"printed pages are not the court form's \(pages \[1\]\)"):
        _derive(copy)


def test_a_crop_box_alone_derives_and_the_derived_blank_is_upright() -> None:
    derived = _derive(_edit(COURT, _cropped(18)))
    with pymupdf.open(stream=derived.blank, filetype="pdf") as doc:
        assert all(p.cropbox == p.mediabox and p.rotation == 0 for p in doc)


def test_a_rotated_copy_with_a_header_derives_upright() -> None:
    def rotate(doc: pymupdf.Document) -> None:
        for page in doc:
            page.set_rotation(90)

    copy = _edit(_edit(COURT, _stamp_text(0, 20, x=40)), rotate)
    derived = _derive(copy)
    assert STAMP not in _text(derived.blank)
    with pymupdf.open(stream=derived.blank, filetype="pdf") as doc:
        assert all(p.rotation == 0 for p in doc)


def test_a_copy_with_no_mark_is_left_byte_for_byte() -> None:
    blank = firm_blank.clear(COURT)
    assert firm_blank.remove_margin_marks(blank, catalog.load()) == blank


# -- a dangling reference is null ----------------------------------------------------


def _dangling_action(doc: pymupdf.Document) -> None:
    w = next(w for w in doc[0].widgets() if w.field_type_string == "Text")
    doc.xref_set_key(w.xref, "A", f"{doc.xref_length() + 500} 0 R")


def _dangling_fields(doc: pymupdf.Document) -> None:
    gone = doc.xref_length() + 700
    kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    acro = int(ref.split()[0])
    _, fields = doc.xref_get_key(acro, "Fields")
    doc.xref_set_key(acro, "Fields", fields[:-1] + f" {gone} 0 R]")
    w = next(w for w in doc[0].widgets() if w.field_type_string == "Text")
    kind, parent = doc.xref_get_key(w.xref, "Parent")
    p = int(parent.split()[0])
    _, kids = doc.xref_get_key(p, "Kids")
    doc.xref_set_key(p, "Kids", kids[:-1] + f" {gone + 1} 0 R]")


@pytest.mark.parametrize(
    "edit",
    [pytest.param(_dangling_action, id="a widget's action"), pytest.param(_dangling_fields, id="Fields and Kids")],
)
def test_a_dangling_reference_reads_as_null_and_the_copy_derives_and_fills(edit: Any) -> None:
    pdf = _fill(_derive(_edit(COURT, edit)))
    assert form_keep.unresolved_draws(pdf) == [] and form_keep.render_misses(pdf) == []


def test_a_drawn_picture_the_file_does_not_have_is_refused() -> None:
    def draw_gone(doc: pymupdf.Document) -> None:
        page = doc[3]
        gone = doc.xref_length() + 900
        kind, res = doc.xref_get_key(page.xref, "Resources")
        holder, path = (page.xref, "Resources/XObject") if kind == "dict" else (int(res.split()[0]), "XObject")
        doc.xref_set_key(holder, f"{path}/Gone", f"{gone} 0 R")
        content = doc.get_new_xref()
        doc.update_object(content, "<<>>")
        doc.update_stream(content, b"q /Gone Do Q")
        refs = " ".join(f"{c} 0 R" for c in page.get_contents())
        doc.xref_set_key(page.xref, "Contents", f"[{refs} {content} 0 R]")

    derived = _derive(_edit(COURT, draw_gone))
    with pytest.raises(pf.FillError, match="page 4"):
        _fill(derived)


# -- a picture the court's blank does not draw is refused ----------------------------


def _picture(page_no: int, rect: tuple[float, float, float, float]) -> Any:
    def draw(doc: pymupdf.Document) -> None:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
        pix.set_rect(pix.irect, (200, 30, 30))
        doc[page_no].insert_image(pymupdf.Rect(rect), stream=pix.tobytes("png"))

    return draw


@pytest.mark.parametrize(
    "page_no,rect",
    [
        pytest.param(0, (450.0, 5.0, 590.0, 25.0), id="a received stamp in page 1's margin"),
        pytest.param(4, (100.0, 300.0, 280.0, 380.0), id="a logo in page 5's body"),
    ],
)
def test_a_picture_the_court_blank_does_not_draw_is_refused(page_no: int, rect: tuple[float, ...]) -> None:
    copy = _edit(COURT, _picture(page_no, rect))
    with pymupdf.open(stream=copy, filetype="pdf") as doc:  # the falsifier: the copy draws it
        assert doc[page_no].get_image_info()
    assert firm_blank.extra_images(firm_blank.clear(copy), catalog.load()) == [page_no + 1]
    with pytest.raises(firm_blank.FirmBlankError, match=rf"D_extra_image:\[{page_no + 1}\]"):
        _derive(copy)


def test_the_court_blank_draws_only_the_pictures_it_is_catalogued_with() -> None:
    cat = catalog.load()
    assert [list(map(list, p)) for p in cat.page_images] == pf.page_images(COURT)
    assert firm_blank.extra_images(firm_blank.clear(COURT), cat) == []
    _derive(COURT)


def test_a_catalogue_with_no_picture_record_refuses_every_page() -> None:
    import dataclasses

    cat = dataclasses.replace(catalog.load(), page_images=())
    assert firm_blank.extra_images(firm_blank.clear(COURT), cat) == list(range(1, cat.pages + 1))


# -- an xref entry whose object cannot be loaded is null -----------------------------


def _incremental(base: bytes, entries: list[tuple[int, int, int, int]], prev: int, root: int, size: int) -> bytes:
    """``base`` with one incremental update: an xref stream listing ``entries``
    (object number, type, field 2, field 3; PDF 32000-1 7.5.8.3) and itself."""
    n, off = size, len(base) + 1
    rows = b"".join(struct.pack(">BIH", t, a, b) for _x, t, a, b in entries) + struct.pack(">BIH", 1, off, 0)
    index = " ".join(f"{x} 1" for x, *_ in entries) + f" {n} 1"
    head = (
        f"{n} 0 obj\n<</Type/XRef/Size {n + 1}/W[1 4 2]/Index[{index}]/Root {root} 0 R"
        f"/Prev {prev}/Length {len(rows)}>>\nstream\n"
    ).encode()
    return base + b"\n" + head + rows + b"\nendstream\nendobj\nstartxref\n" + str(off).encode() + b"\n%%EOF\n"


def _with_unloadable_entries(data: bytes) -> bytes:
    """An incremental save that deletes one object (a free entry) and lists
    another as stored where it is not (an entry MuPDF cannot load), as a
    served copy edited and saved again over time can carry."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        deleted, lost = doc.get_new_xref(), doc.get_new_xref()
        doc.update_object(deleted, "<</Old true>>")
        doc.update_object(lost, "<</Old true>>")
        base = doc.tobytes(garbage=0, encryption=pymupdf.PDF_ENCRYPT_NONE, use_objstms=1)
    prev = int(re.findall(rb"startxref\s+(\d+)", base)[-1])
    with pymupdf.open(stream=base, filetype="pdf") as doc:
        size, root = doc.xref_length(), doc.pdf_catalog()
        objstm = next(i for i in range(1, size) if doc.xref_get_key(i, "Type")[1] == "/ObjStm")
    return _incremental(base, [(deleted, 0, 0, 1), (lost, 2, objstm, 999)], prev, root, size)


def test_entries_whose_objects_cannot_be_loaded_read_as_null_and_the_copy_derives_and_fills() -> None:
    copy = _with_unloadable_entries(COURT)
    shown = pymupdf.TOOLS.mupdf_display_errors()
    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        with pymupdf.open(stream=copy, filetype="pdf") as doc:  # the falsifier: an entry MuPDF cannot load
            unloadable = 0
            for x in range(1, doc.xref_length()):
                try:
                    doc.xref_object(x)
                except RuntimeError:
                    unloadable += 1
            assert unloadable >= 1
        pdf = _fill(_derive(copy))
    finally:
        pymupdf.TOOLS.mupdf_display_errors(shown)
    assert form_keep.unresolved_draws(pdf) == [] and form_keep.render_misses(pdf) == []
