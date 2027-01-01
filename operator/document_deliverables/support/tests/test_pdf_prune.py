"""A cut page keeps its text where the source draws it, its hidden layers hidden, and one page's weight
(2026-12-09). Made-up PDFs only, built with the PDF library and skipped where it is absent."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import chron_records, pdf_prune

#: Text set by a leading and shown with the next-line operators, as text-generating software writes it.
QUOTED = b"BT /helv 11 Tf 14 TL 72 700 Td (Line one) Tj (Line two) ' 1 2 (Line three) \" T* (Line four) Tj ET\n"


def _lib() -> Any:
    return pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")


def _quoted(pymupdf: Any, path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "seed", fontname="helv")
    doc.update_stream(page.get_contents()[0], QUOTED)
    doc.new_page().insert_text((72, 72), "second page", fontname="helv")
    doc.save(str(path))


def _signature(pymupdf: Any, page: Any) -> str:
    """One page as drawn (grayscale) and as text, hashed."""
    h = hashlib.sha256(page.get_pixmap(dpi=36, colorspace=pymupdf.csGRAY).samples)
    h.update(str(page.get_text()).encode("utf-8"))
    return h.hexdigest()


def _same(pymupdf: Any, cut: Path, source: Path, pairs: list[tuple[int, int]]) -> list[bool]:
    with pymupdf.open(str(cut)) as made, pymupdf.open(str(source)) as src:
        return [_signature(pymupdf, made[k]) == _signature(pymupdf, src[n]) for k, n in pairs]


def test_text_shown_with_the_next_line_operators_stays_on_the_cut_page(tmp_path: Path) -> None:
    """MuPDF's sanitize folds ``14 TL 72 700 Td`` into ``72 700 TD``, a leading of -700: the following lines
    land off the page. The cut never rewrites a page's drawing, so all four lines stay where they were."""
    pymupdf = _lib()
    source = tmp_path / "quoted.pdf"
    _quoted(pymupdf, source)
    with pymupdf.open(str(source)) as doc:
        assert "Line one" in doc[0].get_text() and "Line two" in doc[0].get_text()
        doc[0].clean_contents()
        assert "Line two" not in doc[0].get_text()  # the mechanism, so this test can fail
    new, old = tmp_path / "new.pdf", tmp_path / "old.pdf"
    chron_records.cut_pdf([(source, [1, 2])], new)
    chron_records.cut_pdf([(source, [1, 2])], old, prune=False)
    assert _same(pymupdf, new, source, [(0, 0), (1, 1)]) == [True, True]
    assert _same(pymupdf, old, source, [(0, 0)]) == [False]  # the path before lost it too


def _layered(pymupdf: Any, path: Path) -> None:
    doc = pymupdf.open()
    hidden, shown = doc.add_ocg("Stamp", on=False), doc.add_ocg("Bates", on=True)
    for n in range(3):
        page = doc.new_page()
        page.insert_text((72, 100), f"Base text {n}", fontsize=11)
        page.insert_text((72, 300), "HIDDEN LAYER", fontsize=30, oc=hidden)
        page.insert_text((72, 700), f"BATES {n:04d}", fontsize=12, oc=shown)
    doc.save(str(path))


def test_a_hidden_layer_stays_hidden_and_a_shown_one_shown(tmp_path: Path) -> None:
    pymupdf = _lib()
    one, two = tmp_path / "one.pdf", tmp_path / "two.pdf"
    _layered(pymupdf, one)
    _layered(pymupdf, two)
    cut = tmp_path / "cut.pdf"
    chron_records.cut_pdf([(one, [2]), (two, [1, 3])], cut)
    with pymupdf.open(str(cut)) as made:
        text = "".join(page.get_text() for page in made)
        assert "HIDDEN" not in text and "BATES 0001" in text and "BATES 0002" in text
        layers = made.get_ocgs().values()  # the save keeps one copy of the two sources' identical layers
        assert {(x["name"], x["on"]) for x in layers} == {("Stamp", False), ("Bates", True)}
    assert _same(pymupdf, cut, one, [(0, 1)]) == [True]
    assert _same(pymupdf, cut, two, [(1, 0), (2, 2)]) == [True, True]


def _noise(pymupdf: Any, side: int) -> bytes:
    return pymupdf.Pixmap(pymupdf.csRGB, side, side, os.urandom(side * side * 3), False).tobytes("png")


def test_a_form_drawn_by_the_page_is_cut_to_what_it_draws_too(tmp_path: Path) -> None:
    """A page that draws a form whose own resources name the whole pool: the form's are cut as well."""
    pymupdf = _lib()
    doc = pymupdf.open()
    images = []
    for _ in range(12):
        page = doc.new_page()
        images.append(page.insert_image(page.rect, stream=_noise(pymupdf, 300)))
    pool = doc.get_new_xref()
    doc.update_object(pool, "<<" + "".join(f"/Im{k} {x} 0 R" for k, x in enumerate(images)) + ">>")
    for k, page in enumerate(doc):
        form = doc.get_new_xref()
        doc.update_object(form, f"<</Type/XObject/Subtype/Form/BBox[0 0 612 792]/Resources<</XObject {pool} 0 R>>>>")
        doc.update_stream(form, f"q 612 0 0 792 0 0 cm /Im{k} Do Q".encode())
        stream = doc.get_new_xref()
        doc.update_object(stream, "<<>>")
        doc.update_stream(stream, b"/Fm0 Do")
        doc.xref_set_key(page.xref, "Contents", f"{stream} 0 R")
        doc.xref_set_key(page.xref, "Resources", f"<</XObject <</Fm0 {form} 0 R>>>>")
    source = tmp_path / "formed.pdf"
    doc.save(str(source), garbage=3)
    cut = tmp_path / "cut.pdf"
    chron_records.cut_pdf([(source, [4])], cut)
    assert cut.stat().st_size < source.stat().st_size / 6
    assert _same(pymupdf, cut, source, [(0, 3)]) == [True]


def test_inherited_resources_are_found_and_escaped_names_are_read() -> None:
    assert {"F1", "Im 1", "Im#201"} <= pdf_prune.names_in(b"/F1 12 Tf /Im#201 Do")
    pymupdf = _lib()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "inherited", fontname="helv")
    resources = doc.xref_get_key(page.xref, "Resources")[1]
    pages_root = int(doc.xref_get_key(page.xref, "Parent")[1].split()[0])
    doc.xref_set_key(pages_root, "Resources", resources)
    doc.xref_set_key(page.xref, "Resources", "null")
    pdf_prune.prune_page(doc, page)
    assert "helv" in doc.xref_get_key(page.xref, "Resources")[1]
