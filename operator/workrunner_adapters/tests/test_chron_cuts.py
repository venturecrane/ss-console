"""A cut is sized to its own pages, weighed before and after, and never fills the volume (2026-12-07).

On a real three-client matter the exhibits step's cuts reached 109 PDFs and 41 GB, 94 of them over 100 MB:
poppler's pdfseparate gave every page cut from a scanned set the whole set's images (they share one resource
dictionary) and pdfunite kept each copy. The real-tool tests build made-up PDFs of the three shapes with the
PDF library and are skipped where it is absent; the rest run on the stand-in tools.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from workrunner_adapters import chron_pages, chron_records
from workrunner_adapters.tests.chron_fakes import FakeTools, fake_pdf

# -- the three shapes, made up, cut by the real tool ----------------------------------------------------------


def _noise(pymupdf: object, w: int, h: int) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, os.urandom(w * h * 3), False)  # type: ignore[attr-defined]
    return pix.tobytes("png")


def _per_page(pymupdf: object, path: Path, pages: int) -> None:
    """Each page its own scanned image."""
    doc = pymupdf.open()  # type: ignore[attr-defined]
    for n in range(pages):
        page = doc.new_page()
        page.insert_image(page.rect, stream=_noise(pymupdf, 160, 160))
        page.insert_text((72, 72), f"Made-up scan {n + 1}")
    doc.save(str(path), garbage=3, deflate=True)


def _one_dictionary(pymupdf: object, path: Path, pages: int) -> None:
    """A scanner's shape: one resource dictionary naming every page's image, each page drawing its own."""
    _per_page(pymupdf, path, pages)
    doc = pymupdf.open(str(path))  # type: ignore[attr-defined]
    xrefs = [page.get_images(full=True)[0][0] for page in doc]
    union = doc.get_new_xref()
    doc.update_object(union, "<<" + "".join(f"/Im{k} {x} 0 R" for k, x in enumerate(xrefs)) + ">>")
    for k, page in enumerate(doc):
        stream = doc.get_new_xref()
        doc.update_object(stream, "<<>>")
        doc.update_stream(stream, f"q {page.rect.width} 0 0 {page.rect.height} 0 0 cm /Im{k} Do Q".encode())
        doc.xref_set_key(page.xref, "Contents", f"{stream} 0 R")
        doc.xref_set_key(page.xref, "Resources", f"<</XObject {union} 0 R>>")
    doc.save(str(path.with_suffix(".tmp")), garbage=3, deflate=True)
    path.with_suffix(".tmp").replace(path)


def _one_image(pymupdf: object, path: Path, pages: int) -> None:
    """One large image stored once and drawn on every page (a scanned background)."""
    doc = pymupdf.open()  # type: ignore[attr-defined]
    image, xref = _noise(pymupdf, 400, 400), 0
    for n in range(pages):
        page = doc.new_page()
        xref = page.insert_image(page.rect, stream=image) if not xref else page.insert_image(page.rect, xref=xref)
        page.insert_text((72, 72), f"Made-up page {n + 1}")
    doc.save(str(path), garbage=3, deflate=True)


def _pages_of(pymupdf: object, path: Path) -> int:
    with pymupdf.open(str(path)) as doc:  # type: ignore[attr-defined]
        return int(doc.page_count)


def test_three_pages_of_a_set_sharing_one_resource_dictionary_weigh_their_share(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    source = tmp_path / "scanned set.pdf"
    _one_dictionary(pymupdf, source, 60)
    cut = tmp_path / "cut.pdf"
    chron_records.Poppler().cut(source, [2, 5, 9], cut)
    assert _pages_of(pymupdf, cut) == 3
    assert cut.stat().st_size < source.stat().st_size / 10  # poppler's cut weighed three times the source


def test_three_scanned_pages_each_with_its_own_image_weigh_their_share(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    source = tmp_path / "scans.pdf"
    _per_page(pymupdf, source, 40)
    cut = tmp_path / "cut.pdf"
    chron_records.Poppler().cut(source, [1, 20, 40], cut)
    assert _pages_of(pymupdf, cut) == 3 and cut.stat().st_size < source.stat().st_size / 5


def test_an_image_every_page_draws_is_copied_once(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    source = tmp_path / "letterhead.pdf"
    _one_image(pymupdf, source, 30)
    cut = tmp_path / "cut.pdf"
    chron_records.Poppler().cut(source, [3, 4, 5], cut)
    assert cut.stat().st_size <= source.stat().st_size * 1.05  # one copy of the image, never one per page


# -- weighed before and after ----------------------------------------------------------------------------------


def _laid(tmp: Path, name: str, pages: int, pad: int) -> Path:
    """A laid-out records folder of one made-up file of ``pages`` pages, padded to about ``pad`` bytes."""
    matter, records = tmp / "matter", tmp / "records"
    matter.mkdir(parents=True, exist_ok=True)
    (matter / f"f1 {name}").write_bytes(fake_pdf(*(f"page {n}" for n in range(1, pages + 1))) + b" " * pad)
    chron_records.lay_out(matter, records, FakeTools())
    return records


def _free(monkeypatch: pytest.MonkeyPatch, room: int) -> None:
    free = chron_records.SPARE_BYTES + room

    class Usage:
        total, used = free * 2, free

    usage = Usage()
    usage.free = free  # type: ignore[attr-defined]
    monkeypatch.setattr(chron_records.shutil, "disk_usage", lambda _path: usage)


def test_a_cut_needs_room_for_its_pages_share_never_the_whole_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chron_pages, "CUT_FLOOR", 100_000)
    records = _laid(tmp_path, "Big Scan.pdf", 30, 3_000_000)
    _free(monkeypatch, 600_000)  # a tenth of the room the whole source would ask
    cut = chron_pages.cut_pages(records, tmp_path / "cuts", "f1", [4], FakeTools())
    assert json.loads(cut.read_bytes())["pages"] == ["page 4"]


def test_a_cut_past_the_room_left_is_refused_before_a_byte_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chron_pages, "CUT_FLOOR", 100_000)
    records = _laid(tmp_path, "Big Scan.pdf", 30, 3_000_000)
    _free(monkeypatch, 400_000)  # its share is 100,000; times four, plus the floor: 500,000
    with pytest.raises(chron_records.NoSpace):
        chron_pages.cut_pages(records, tmp_path / "cuts", "f1", [4], FakeTools())
    assert not (tmp_path / "cuts").exists() or list((tmp_path / "cuts").iterdir()) == []


class Bloating(FakeTools):
    """A cut that copies what its pages never use: every cut weighs ten times its source."""

    def cut(self, pdf: Path, pages: list[int], dest: Path) -> None:
        dest.write_bytes(b"x" * (pdf.stat().st_size * 10))


def test_a_cut_larger_than_its_pages_can_weigh_is_removed_and_refused(tmp_path: Path) -> None:
    records = _laid(tmp_path, "Scan.pdf", 4, 2_000_000)
    with pytest.raises(chron_records.CutRefused) as refused:
        chron_pages.cut_pages(records, tmp_path / "cuts", "f1", [1, 2], Bloating())
    assert refused.value.code == "cut_oversize" and isinstance(refused.value, ValueError)
    assert list((tmp_path / "cuts").iterdir()) == []  # neither the cut nor its partial is kept


def test_a_photo_still_becomes_a_page_of_its_own(tmp_path: Path) -> None:
    matter = tmp_path / "matter"
    matter.mkdir()
    (matter / "f4 Wound photo.JPG").write_bytes(b"\xff\xd8 photo")
    chron_records.lay_out(matter, tmp_path / "records", FakeTools())

    def photo(image: Path, dest: Path) -> None:
        dest.write_bytes(b"%PDF photo page")

    cut = chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "f4", [1], FakeTools(), photo)
    assert cut.read_bytes() == b"%PDF photo page"


def test_without_the_pdf_library_a_cut_fails_as_a_tool_never_as_poppler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    real = builtins.__import__

    def no_pymupdf(name: str, *a: object, **kw: object) -> object:
        if name == "pymupdf":
            raise ImportError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_pymupdf)
    with pytest.raises(chron_records.ToolFailed):
        chron_records.cut_pdf(tmp_path / "x.pdf", [1], tmp_path / "out.pdf")
