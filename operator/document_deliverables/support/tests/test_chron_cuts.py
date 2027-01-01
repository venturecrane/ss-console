"""A cut is sized to its own pages, weighed before and after, and never fills the volume (2026-12-07).

On a real three-client matter the exhibits step's cuts reached 109 PDFs and 41 GB, 94 of them over 100 MB:
poppler's pdfseparate gave every page cut from a scanned set the whole set's images (they share one resource
dictionary) and pdfunite kept each copy. The real-tool tests build made-up PDFs of the three shapes with the
PDF library and are skipped where it is absent; the rest run on the stand-in tools.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import chron_pages, chron_records
from document_deliverables.support.tests.chron_fakes import FakeTools, fake_pdf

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


def _inked(pymupdf: object, n: int, channels: int, w: int, h: int) -> bytes:
    """A scanned strip: white, with a twentieth of its rows carrying ink (compresses as a scan does)."""
    rows = bytearray(b"\xff" * (w * h * channels))
    ink = os.urandom(w * channels * (h // 20))
    start = (n * 7 % 19) * w * channels * (h // 20)
    rows[start : start + len(ink)] = ink
    cs = pymupdf.csRGB if channels == 3 else pymupdf.csGRAY  # type: ignore[attr-defined]
    return pymupdf.Pixmap(cs, w, h, bytes(rows), False).tobytes("png")  # type: ignore[attr-defined]


def _pooled(pymupdf: object, path: Path, pages: int, w: int, h: int) -> None:
    """The real file's shape (2026-12-07: 282 pages, 842 images, a 1-page cut of 66 MB): each page draws a
    colour image and its gray pair, and every page's /Resources points at ONE shared XObject dictionary
    holding every page's images, so separating one page drags the whole pool."""
    doc = pymupdf.open()  # type: ignore[attr-defined]
    for n in range(pages):
        page = doc.new_page()
        page.insert_image(pymupdf.Rect(36, 36, 576, 226), stream=_inked(pymupdf, n, 3, w, h))  # type: ignore[attr-defined]
        page.insert_image(pymupdf.Rect(36, 300, 576, 490), stream=_inked(pymupdf, n, 1, w, h))  # type: ignore[attr-defined]
    doc.save(str(path.with_suffix(".tmp")), garbage=3, deflate=True)
    doc = pymupdf.open(str(path.with_suffix(".tmp")))  # type: ignore[attr-defined]
    pairs = [[img[0] for img in page.get_images(full=True)] for page in doc]
    pool = doc.get_new_xref()
    doc.update_object(pool, "<<" + "".join(f"/Ia{k} {a} 0 R /Ib{k} {b} 0 R" for k, (a, b) in enumerate(pairs)) + ">>")
    for k, page in enumerate(doc):
        stream = doc.get_new_xref()
        doc.update_object(stream, "<<>>")
        doc.update_stream(stream, f"q 540 0 0 190 36 566 cm /Ia{k} Do Q q 540 0 0 190 36 302 cm /Ib{k} Do Q".encode())
        doc.xref_set_key(page.xref, "Contents", f"{stream} 0 R")
        doc.xref_set_key(page.xref, "Resources", f"<</XObject {pool} 0 R>>")
    doc.save(str(path), garbage=3, deflate=True)
    path.with_suffix(".tmp").unlink()


def _drawn(pymupdf: object, path: Path, page: int) -> tuple[list[tuple[int, int]], bytes]:
    """The images a page draws, with their pixel sizes, and the page rendered."""
    with pymupdf.open(str(path)) as doc:  # type: ignore[attr-defined]
        p = doc[page - 1]
        return sorted((i["width"], i["height"]) for i in p.get_image_info()), p.get_pixmap(dpi=40).samples


def test_the_real_files_shape_one_page_under_a_megabyte_and_24_under_ten_with_their_images_intact(
    tmp_path: Path,
) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "pooled records.pdf"
    _pooled(pymupdf, source, 120, 1612, 566)
    assert source.stat().st_size > 10 * 1024**2  # every page cut by poppler weighed the whole pool
    one, many = tmp_path / "one.pdf", tmp_path / "many.pdf"
    chron_records.Poppler().cut([(source, [7])], one)
    assert one.stat().st_size < 1024**2
    chron_records.Poppler().cut([(source, list(range(30, 54)))], many)
    assert many.stat().st_size < 10 * 1024**2 and _pages_of(pymupdf, many) == 24
    for cut, page, at in ((one, 1, 7), (many, 1, 30), (many, 24, 53)):
        drawn, picture = _drawn(pymupdf, cut, page)
        assert drawn == [(1612, 566), (1612, 566)]  # the page's own two images, at their own pixel size
        assert (drawn, picture) == _drawn(pymupdf, source, at)  # rendered, the cut page is the source page


def test_three_pages_of_a_set_sharing_one_resource_dictionary_weigh_their_share(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "scanned set.pdf"
    _one_dictionary(pymupdf, source, 60)
    cut = tmp_path / "cut.pdf"
    chron_records.Poppler().cut([(source, [2, 5, 9])], cut)
    assert _pages_of(pymupdf, cut) == 3
    assert cut.stat().st_size < source.stat().st_size / 10  # poppler's cut weighed three times the source


def test_three_scanned_pages_each_with_its_own_image_weigh_their_share(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "scans.pdf"
    _per_page(pymupdf, source, 40)
    cut = tmp_path / "cut.pdf"
    chron_records.Poppler().cut([(source, [1, 20, 40])], cut)
    assert _pages_of(pymupdf, cut) == 3 and cut.stat().st_size < source.stat().st_size / 5


def test_an_image_every_page_draws_is_copied_once(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "letterhead.pdf"
    _one_image(pymupdf, source, 30)
    cut = tmp_path / "cut.pdf"
    chron_records.Poppler().cut([(source, [3, 4, 5])], cut)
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

    def cut(self, pieces: Any, dest: Path) -> None:
        dest.write_bytes(b"x" * sum(pdf.stat().st_size * 10 for pdf, _pages in pieces))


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


def test_without_the_pdf_library_a_cut_is_refused_as_unreadable_never_run_by_poppler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    real = builtins.__import__

    def no_pymupdf(name: str, *a: object, **kw: object) -> object:
        if name == "pymupdf":
            raise ImportError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_pymupdf)
    with pytest.raises(chron_records.CutRefused) as refused:
        chron_records.cut_pdf([(tmp_path / "x.pdf", [1])], tmp_path / "out.pdf")
    assert refused.value.code == "cut_unreadable" and isinstance(refused.value, ValueError)


def test_each_client_cuts_into_its_own_folder_so_removing_one_never_takes_anothers(tmp_path: Path) -> None:
    # One task's clients share its home; a client's exhibits step removes a cut once its exhibit is kept.
    from document_deliverables.support.chron_doorway import ChronDoorway

    records = _laid(tmp_path, "Shared Records.pdf", 4, 0)
    doors = [
        ChronDoorway(
            seat=lambda op, args: {"ok": False}, matter="M-1", matter_id="m-1", folders={"records": records},
            home=tmp_path / "home", unit=unit, state_dir=tmp_path / "state", tools=FakeTools(),
        )
        for unit in ("whitcombe", "whitcombe jr/2")
    ]  # fmt: skip
    first, second = (Path(d.read("cut_pages", {"matter": "M-1", "file": "f1", "pages": [2]})["path"]) for d in doors)
    assert first != second and first.parent.parent == second.parent.parent == tmp_path / "home" / "cuts"
    first.unlink()  # the first client's exhibit kept, its cut removed
    assert json.loads(second.read_bytes())["pages"] == ["page 2"]


def test_the_same_pages_cut_twice_are_the_same_bytes(tmp_path: Path) -> None:
    # A resume cuts again, and kept files are named by their sha256: a cut with a fresh trailer id each time
    # was kept twice on every resume (review 2026-12-07).
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "scans.pdf"
    _per_page(pymupdf, source, 6)
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    chron_records.Poppler().cut([(source, [3, 1])], first)
    chron_records.Poppler().cut([(source, [3, 1])], second)
    assert first.read_bytes() == second.read_bytes()


def _laid_real(tmp: Path, source: Path, count: int) -> Path:
    """A records folder naming one real PDF (its manifest row and its index), as lay_out leaves it."""
    records = tmp / "records"
    records.mkdir()
    pages = [{"page": n, "has_text_layer": False, "text": None, "image": None} for n in range(1, count + 1)]
    row = {"file": source.name, "file_id": "h1", "page_count": count, "pages": pages}
    (records / chron_records.MANIFEST).write_text(json.dumps({"files": [row]}))
    (records / chron_records.INDEX).write_text(json.dumps({"h1": str(source)}))
    return records


def test_a_heavy_page_is_cut_and_kept_at_its_own_weight(tmp_path: Path) -> None:
    # Review 2026-12-07: a 40-page file with one lossless colour scan (an injury photograph) cut to 12 MB
    # for that page, past its share of the file times four plus the floor (9.6 MB), and was refused.
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    doc = pymupdf.open()
    heavy = pymupdf.Pixmap(pymupdf.csRGB, 2000, 2000, os.urandom(2000 * 2000 * 3), False)
    for n in range(40):
        page = doc.new_page()
        page.insert_text((72, 72), f"Progress note page {n + 1}")
        if n == 6:
            page.insert_image(page.rect, pixmap=heavy)
    source = tmp_path / "heavy.pdf"
    doc.save(str(source), garbage=4, deflate=True)
    records = _laid_real(tmp_path, source, 40)
    cut = chron_pages.cut_pages(records, tmp_path / "cuts", "h1", [7], chron_records.Poppler())
    assert cut.stat().st_size > chron_pages.cut_bound(source.stat().st_size, 1, 40)  # past its share
    assert _drawn(pymupdf, cut, 1) == _drawn(pymupdf, source, 7)  # the photograph, whole


class PopplerCut(chron_records.Poppler):
    """Main's cut before the fix: each page separated on its own, then united."""

    def cut(self, pieces: Any, dest: Path) -> None:
        work = dest.parent / f".w-{dest.stem}"
        work.mkdir()
        parts = []
        for k, (pdf, pages) in enumerate(pieces):
            for n in pages:
                part = work / f"p{k}-{n}.pdf"
                self._run(["pdfseparate", "-f", str(n), "-l", str(n), str(pdf), str(part)])
                parts.append(str(part))
        self._run(["pdfunite", *parts, str(dest)] if len(parts) > 1 else ["cp", parts[0], str(dest)])
        shutil.rmtree(work)


@pytest.mark.skipif(
    not all(shutil.which(t) for t in ("pdfseparate", "pdfunite")), reason="poppler is not installed here"
)
def test_poppler_s_cut_of_the_pooled_shape_is_still_refused(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "pooled records.pdf"
    _pooled(pymupdf, source, 60, 1612, 566)
    records = _laid_real(tmp_path, source, 60)
    with pytest.raises(chron_records.CutRefused) as refused:
        chron_pages.cut_pages(records, tmp_path / "cuts", "h1", [7], PopplerCut())
    assert refused.value.code == "cut_oversize" and list((tmp_path / "cuts").iterdir()) == []


# -- a cut that fails is the page's, named in the notes, never the task's (review, 2026-12-07) -----------------
#
# A failed cut was a plain ToolFailed, a RuntimeError the runner does not hand a step: the whole task went to
# help as a runner defect and the page was never named. Each case below runs the Doorway's read through the
# runner's own serve and the exhibits step's own cutting, so what the step sees is what the pipe gives it.


class _Step:
    """The exhibits step's ctx: its reads served by the runner's serve, refused ones raised as the child does."""

    def __init__(self, door: object, tmp: Path) -> None:
        self.door, self.tmp = door, tmp
        (tmp / "scratch").mkdir()

    def read(self, target: str, query: dict[str, object]) -> object:
        from types import SimpleNamespace

        from document_deliverables.runs.core import executor
        from document_deliverables.runs.core.child import StepCallRefused

        rt, run = SimpleNamespace(ports=SimpleNamespace(doorway=self.door)), SimpleNamespace(fingerprints=[])
        reply = executor.serve(rt, run, {"name": "read", "args": {"target": target, "query": query}})  # type: ignore[arg-type]
        if "error" in reply:
            raise StepCallRefused(reply["error"])
        return reply["ok"]

    def scratch(self) -> str:
        return str(self.tmp / "scratch")

    def keep_file(self, name: str, file: str) -> dict[str, object]:
        return {"name": name, "sha256": "0" * 64, "size": (self.tmp / "scratch" / file).stat().st_size}


def _exhibits_of(tmp: Path, records: Path, file: str, pages: list[int]) -> dict[str, object]:
    from packs.law_ca.chronology import exhibits
    from document_deliverables.support.chron_doorway import ChronDoorway

    door = ChronDoorway(
        seat=lambda op, args: {"ok": False}, matter="M-1", matter_id="m-1", folders={"records": records},
        home=tmp / "home", unit="whitcombe", state_dir=tmp / "state", tools=chron_records.Poppler(),
    )  # fmt: skip
    rows = [{"cites": [{"file": file, "page": p} for p in pages]}]
    return exhibits.make(_Step(door, tmp), "M-1", rows, [], {}, 1)


def _unreadable(file: str, pages: list[int]) -> list[dict[str, object]]:
    return [{"file": file, "page": p, "reason": "unreadable"} for p in pages]


def test_a_junk_source_reaches_the_step_as_a_refused_cut_and_its_pages_are_named(tmp_path: Path) -> None:
    pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    records = _laid(tmp_path, "Ortho.pdf", 6, 0)  # the stand-in's file: to the real library, not a PDF
    got = _exhibits_of(tmp_path, records, "f1", [2, 5])
    assert got == {"exhibits": [], "too_large": _unreadable("f1", [2, 5])}


def test_a_truncated_source_reaches_the_step_as_a_refused_cut_and_its_pages_are_named(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    records = _laid(tmp_path, "Ortho.pdf", 6, 0)
    whole = tmp_path / "whole.pdf"
    _per_page(pymupdf, whole, 6)
    data = whole.read_bytes()
    # cut short past what the library repairs (it rebuilds a file missing its last three fifths)
    chron_pages._row(records, "f1")[1].write_bytes(data[: len(data) // 20])  # type: ignore[index]
    got = _exhibits_of(tmp_path, records, "f1", [2, 5])
    assert got == {"exhibits": [], "too_large": _unreadable("f1", [2, 5])}


def test_without_the_pdf_library_each_cited_page_is_named_and_the_task_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    records = _laid(tmp_path, "Ortho.pdf", 6, 0)
    real = builtins.__import__

    def no_pymupdf(name: str, *a: object, **kw: object) -> object:
        if name == "pymupdf":
            raise ImportError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_pymupdf)
    got = _exhibits_of(tmp_path, records, "f1", [2, 5])
    assert got == {"exhibits": [], "too_large": _unreadable("f1", [2, 5])}


def test_a_photo_that_cannot_be_read_is_named_never_the_tasks_failure(tmp_path: Path) -> None:
    matter = tmp_path / "matter"
    matter.mkdir()
    (matter / "f4 Wound photo.JPG").write_bytes(b"\xff\xd8 not a picture")
    chron_records.lay_out(matter, tmp_path / "records", FakeTools())
    got = _exhibits_of(tmp_path, tmp_path / "records", "f4", [1])
    assert got == {"exhibits": [], "too_large": _unreadable("f4", [1])}


class Unrenderable(FakeTools):
    """A page the renderer fails on, after writing part of its picture."""

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        dest.write_bytes(b"half a picture")
        raise chron_records.ToolFailed("pdftoppm exit 1")


def test_a_page_that_cannot_be_rendered_reaches_the_step_as_a_refused_read_never_the_tasks_failure(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    from document_deliverables.runs.core import executor
    from document_deliverables.support.chron_doorway import ChronDoorway

    records = _laid(tmp_path, "Ortho.pdf", 3, 0)
    door = ChronDoorway(
        seat=lambda op, args: {"ok": False}, matter="M-1", matter_id="m-1", folders={"records": records},
        home=tmp_path / "home", unit="whitcombe", state_dir=tmp_path / "state", tools=Unrenderable(),
    )  # fmt: skip
    rt, run = SimpleNamespace(ports=SimpleNamespace(doorway=door)), SimpleNamespace(fingerprints=[])
    ask = {"name": "read", "args": {"target": "page_image", "query": {"matter": "M-1", "file": "f1", "page": 2}}}
    reply = executor.serve(rt, run, ask)  # type: ignore[arg-type]
    assert str(reply.get("error", "")).startswith("ReadRefused: page_unrenderable")  # the chronology's words
    assert list((tmp_path / "home" / "cuts").iterdir()) == []  # no half-made picture left behind


# -- pages of several files in one exhibit (revisions): cut_pages is its one-file case ------------------------


def test_three_pieces_of_two_files_come_out_in_order_each_page_as_its_source(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    a, b = tmp_path / "Ortho.pdf", tmp_path / "Imaging.pdf"
    _per_page(pymupdf, a, 5)
    _one_dictionary(pymupdf, b, 4)
    dest = tmp_path / "out" / "Exhibit 3.pdf"
    dest.parent.mkdir()
    pieces = [(a, [2, 3]), (b, [4, 1]), (a, [5])]
    chron_pages.cut_pieces(pieces, dest, chron_records.Poppler())
    order = [(a, 2), (a, 3), (b, 4), (b, 1), (a, 5)]
    assert _pages_of(pymupdf, dest) == len(order)
    for n, (source, at) in enumerate(order, start=1):
        assert _drawn(pymupdf, dest, n) == _drawn(pymupdf, source, at)
    assert sorted(x.name for x in dest.parent.iterdir()) == ["Exhibit 3.pdf", "Exhibit 3.pdf.map.json"]  # no partial


def test_the_pooled_shape_across_pieces_weighs_only_its_pages(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    a, b = tmp_path / "pooled a.pdf", tmp_path / "pooled b.pdf"
    _pooled(pymupdf, a, 40, 1612, 566)
    _pooled(pymupdf, b, 40, 1612, 566)
    dest = tmp_path / "joined.pdf"
    chron_pages.cut_pieces([(a, [7]), (b, [3, 4]), (a, [20])], dest, chron_records.Poppler())
    assert _pages_of(pymupdf, dest) == 4
    # four of 80 pages: about their share (a twentieth), never a pool (each piece dragged its whole file)
    assert dest.stat().st_size < (a.stat().st_size + b.stat().st_size) / 10
    for n, (source, at) in enumerate([(a, 7), (b, 3), (b, 4), (a, 20)], start=1):
        assert _drawn(pymupdf, dest, n) == _drawn(pymupdf, source, at)


def test_an_unreadable_piece_is_a_refused_cut_naming_its_pages(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    good, junk = tmp_path / "Ortho.pdf", tmp_path / "Scan.pdf"
    _per_page(pymupdf, good, 3)
    junk.write_bytes(b"%PDF-1.7 cut short")
    dest = tmp_path / "Exhibit 4.pdf"
    with pytest.raises(chron_records.CutRefused) as refused:
        chron_pages.cut_pieces([(good, [1]), (junk, [2, 3])], dest, chron_records.Poppler())
    assert refused.value.code == "cut_unreadable" and isinstance(refused.value, ValueError)
    assert "Scan.pdf pages 2, 3" in str(refused.value) and "Ortho.pdf" not in str(refused.value)
    assert list(tmp_path.glob("*Exhibit 4*")) == [] and list(tmp_path.glob(".*")) == []
    # The cut itself names the piece it could not read, whoever counted the pages first.
    with pytest.raises(chron_records.CutRefused) as refused:
        chron_records.cut_pdf([(good, [1]), (junk, [2, 3])], dest)
    assert "Scan.pdf pages 2, 3" in str(refused.value) and "Ortho.pdf" not in str(refused.value)
    assert not dest.exists()


def test_pieces_past_the_room_their_shares_ask_are_refused_before_a_byte_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chron_pages, "CUT_FLOOR", 100_000)
    a = _laid(tmp_path / "a", "A.pdf", 30, 3_000_000)
    b = _laid(tmp_path / "b", "B.pdf", 30, 3_000_000)
    pieces = [(chron_pages._row(r, "f1")[1], [4]) for r in (a, b)]  # type: ignore[index]
    _free(monkeypatch, 900_000)  # each piece's share is 100,000; times four, plus the floor: 500,000; both 1,000,000
    with pytest.raises(chron_records.NoSpace):
        chron_pages.cut_pieces(pieces, tmp_path / "joined.pdf", FakeTools())
    assert not (tmp_path / "joined.pdf").exists()
    _free(monkeypatch, 1_100_000)
    chron_pages.cut_pieces(pieces, tmp_path / "joined.pdf", FakeTools())
    assert json.loads((tmp_path / "joined.pdf").read_bytes())["pages"] == ["page 4", "page 4"]


def _through_a_pattern(pymupdf: object, path: Path) -> None:
    """Two pages; the first draws a heavy scan only through a tiling Pattern, which the weighing does not see."""
    doc = pymupdf.open()  # type: ignore[attr-defined]
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(0, 0, 1, 1), stream=_noise(pymupdf, 2000, 2000))  # type: ignore[attr-defined]
    image = page.get_images()[0][0]
    pattern = doc.get_new_xref()
    doc.update_object(pattern, "<<>>")
    doc.update_stream(pattern, b"q 612 0 0 792 0 0 cm /I Do Q")
    for key, value in (
        ("Type", "/Pattern"), ("PatternType", "1"), ("PaintType", "1"), ("TilingType", "1"),
        ("BBox", "[0 0 612 792]"), ("XStep", "612"), ("YStep", "792"),
        ("Resources", f"<< /XObject << /I {image} 0 R >> >>"),
    ):  # fmt: skip
        doc.xref_set_key(pattern, key, value)
    doc.xref_set_key(page.xref, "Resources", f"<< /Pattern << /P0 {pattern} 0 R >> >>")
    doc.update_stream(page.get_contents()[0], b"/Pattern cs /P0 scn 0 0 612 792 re f")
    doc.new_page()
    doc.save(str(path), garbage=4, deflate=True)


def test_a_page_drawn_through_a_pattern_is_bounded_by_its_share_and_kept(tmp_path: Path) -> None:
    # The second review (2026-12-08): a 12 MB scan drawn through a /Pattern weighed 42 bytes, and its cut
    # was refused. The bound after a cut is the larger of what the pages are weighed to carry and their
    # share of the source, so what the weighing cannot see is still allowed its share.
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "via pattern.pdf"
    _through_a_pattern(pymupdf, source)
    assert chron_records.referenced_bytes(source, [1]) < 1024  # the weighing misses the pattern's image
    records = _laid_real(tmp_path, source, 2)
    cut = chron_pages.cut_pages(records, tmp_path / "cuts", "h1", [1], chron_records.Poppler())
    assert cut.stat().st_size > chron_pages.CUT_FLOOR * 1.25  # the scan, whole: past the floor alone
    assert _drawn(pymupdf, cut, 1)[1] == _drawn(pymupdf, source, 1)[1]  # rendered, the page is its source page


def test_every_cut_has_its_source_map_beside_it(tmp_path: Path) -> None:
    """2026-12-09: 15 filed cuts could not be checked against their sources, no map was kept. Each cut now
    names, for each of its pages in order, its source file's sha256 and page, and its own sha256."""
    import hashlib

    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    one, two = tmp_path / "one.pdf", tmp_path / "two.pdf"
    _per_page(pymupdf, one, 6)
    _per_page(pymupdf, two, 4)
    dest = tmp_path / "cuts" / "cut-x.pdf"
    dest.parent.mkdir()
    chron_pages.cut_pieces([(one, [5, 2]), (two, [3])], dest, chron_records.Poppler())
    side = json.loads((tmp_path / "cuts" / "cut-x.pdf.map.json").read_text())
    sha = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (one, two, dest)}
    assert side["cut_sha256"] == sha[dest]
    assert side["pages"] == [
        {"cut_page": 1, "source_sha256": sha[one], "source_page": 5},
        {"cut_page": 2, "source_sha256": sha[one], "source_page": 2},
        {"cut_page": 3, "source_sha256": sha[two], "source_page": 3},
    ]


_PEAK_OF_A_CUT = """
import resource, sys
from pathlib import Path
import pymupdf
from document_deliverables.support import chron_records
def peak():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r if sys.platform == "darwin" else r * 1024
before = peak()
chron_records.cut_pdf([(Path(sys.argv[1]), list(range(1, int(sys.argv[2]) + 1)))], Path(sys.argv[3]))
print(peak() - before)
"""


def test_a_cut_from_a_pooled_scan_holds_one_pages_weight_in_memory_never_the_pool_per_page(tmp_path: Path) -> None:
    """The workspace's driver was killed at 11 GB cutting a discovery task's exhibits (2026-12-09): each page
    copied from a pooled scan carried the whole pool in memory. Twenty pages of a made-up pooled scan are cut
    in a process of their own; what the cut adds to its peak stays under the source's own size (before the
    fix it was the source's size once per page cut)."""
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
    source = tmp_path / "pooled records.pdf"
    _pooled(pymupdf, source, 60, 1612, 566)
    size = source.stat().st_size
    assert size > 5 * 1024**2
    root = Path(__file__).resolve().parents[3]
    done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script and made-up files
        [sys.executable, "-c", _PEAK_OF_A_CUT, str(source), "20", str(tmp_path / "cut.pdf")],
        capture_output=True, text=True, check=True, env={**os.environ, "PYTHONPATH": str(root)},
    )  # fmt: skip
    grew = int(done.stdout.strip().splitlines()[-1])
    assert _pages_of(pymupdf, tmp_path / "cut.pdf") == 20
    assert grew < size, f"the cut grew the process by {grew // 2**20} MB from a {size // 2**20} MB source"


def test_an_exhibit_of_one_providers_files_is_cut_from_several_files_in_order(tmp_path: Path) -> None:
    # 2026-12-10: the firm's exhibit is one provider's whole records, often several files; the chronology's
    # Doorway cut one file's pages only, so the kind could not make it.
    from document_deliverables.support.chron_doorway import ChronDoorway

    matter, records = tmp_path / "matter", tmp_path / "records"
    matter.mkdir()
    (matter / "f1 Ortho visit.pdf").write_bytes(fake_pdf("ortho 1", "ortho 2"))
    (matter / "f2 Ortho bill.pdf").write_bytes(fake_pdf("bill 1"))
    chron_records.lay_out(matter, records, FakeTools())
    door = ChronDoorway(
        seat=lambda op, args: {"ok": False}, matter="M-1", matter_id="m-1", folders={"records": records},
        home=tmp_path / "home", unit="whitcombe", state_dir=tmp_path / "state", tools=FakeTools(),
    )  # fmt: skip
    pieces = [{"file": "f2", "pages": [1]}, {"file": "f1", "pages": [1, 2]}]
    got = Path(door.read("cut_pages", {"matter": "M-1", "pieces": pieces})["path"])
    assert FakeTools()._pages(got) == ["bill 1", "ortho 1", "ortho 2"]
    assert Path(door.read("cut_pages", {"matter": "M-1", "pieces": pieces})["path"]) == got  # cut once
    with pytest.raises(KeyError):
        door.read("cut_pages", {"matter": "M-1", "pieces": [{"file": "nope", "pages": [1]}]})
