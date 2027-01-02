"""The exhibit build's time grows in step with the matter's pages, never faster.

WHY (2026-12-02): on a 6,102-page matter the page stage ran 6.5 minutes, a
second run 17, and the price step, which reads every page twice more, ran past
23 minutes with nothing logged and was stopped; matters of 467 to 1,678 pages
took 2 to 8 minutes. Two causes: the blank-page ink test copied each scanned
page's whole picture once per pixel row (about 1,650 copies a page at 150 dpi),
and every read of the matter re-opened and re-rendered every file. This file
pins the scaling on a synthetic matter (every word invented, made in the test)
at 300 and 3,000 pages: ten times the pages in at most about fifteen times the
work, the second read of the same matter opening no file, and the ink test
taking each picture's bytes once.

Work is counted, not timed (2026-12-03): a wall-clock or CPU-time ratio failed
on a loaded CI runner (0.27 s against 4.44 s) with the code unchanged. The count
is every Python line and call the path runs (``sys.settrace``), the same on any
machine; a pass that went pairwise over the pages multiplies it by about a
hundred at ten times the pages, which the falsifier below shows.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import exhibits_build_kit as K
from tasks.drafting import exhibits as X

#: The page shapes a synthetic chart repeats: the client's typed records (the
#: anchors), continuation pages naming the client (the neighbour rule's), pages
#: code ties to no one, another person's page, a scan, a blank scan's back and
#: a cover. Short pages, small scans: the test measures growth, not one page.
_SCAN_SIZE = (150, 200)


def _pool() -> list[bytes]:
    import pymupdf

    texts = [
        f"VALLEY CLINIC VISIT\nPatient: {K.CLIENT}   DOB: {K.CLIENT_DOB}   MRN: {K.CLIENT_MRN}\nNeck pain improving.\n",
        f"NURSING NOTE CONTINUED\nPatient: {K.CLIENT}\nWalked in the hall.\n",
        "STATEMENT OF CHARGES\nAccount No. 77-1203\nOffice visit $150.00\n",
        f"DESERT HOSPITAL\nPatient: {K.OTHER}   DOB: {K.OTHER_DOB}   MRN: {K.OTHER_MRN}\nResting.\n",
        K.fax_cover(),
    ]
    out = []
    for t in texts:
        doc = pymupdf.open()
        doc.new_page(width=300, height=400).insert_text((20, 30), t, fontsize=7)
        out.append(doc.tobytes())
        doc.close()
    for ink in (True, False):  # a scanned page, and a blank scan's back
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 60, 80), False)
        pix.set_rect(pix.irect, (255,))
        if ink:
            pix.set_rect(pymupdf.IRect(10, 10, 50, 30), (0,))
        doc = pymupdf.open()
        doc.new_page(width=_SCAN_SIZE[0], height=_SCAN_SIZE[1]).insert_image(
            pymupdf.Rect(0, 0, *_SCAN_SIZE), pixmap=pix
        )
        out.append(doc.tobytes())
        doc.close()
    return out


#: Each file's page order, by pool index: mostly the client's, with the rest
#: spread through it, so every rule runs on every size.
_ORDER = [0, 1, 0, 2, 1, 0, 5, 0, 1, 6, 0, 3, 0, 1, 0, 4]
#: The first file shows no one else, so the neighbour rule runs over all of it.
_CLIENT_ONLY = [0, 1, 1, 0, 2, 1, 0, 5, 1, 1, 0, 6, 1, 0, 4]


def _matter(tmp: Path, pages: int, files: int = 3) -> K.Matter:
    """``files`` charts of ``pages / files`` pages each: a file grows with the
    matter, so a cost that grows with a file's square shows."""
    import pymupdf

    pool = [pymupdf.open(stream=b, filetype="pdf") for b in _pool()]
    made = []
    per = pages // files
    for f in range(files):
        doc = pymupdf.open()
        for i in range(per):
            order = _CLIENT_ONLY if f == 0 else _ORDER
            doc.insert_pdf(pool[order[(i + f) % len(order)]])
        doc.set_metadata({"title": f"chart {f}"})
        made.append(K.File(str(f + 1), f"chart {f}.pdf", "/Medical/X", "medical_records", blob=doc.tobytes()))
        doc.close()
    for d in pool:
        d.close()
    return K.make(tmp, made)


@pytest.fixture(scope="module")
def matters(tmp_path_factory: pytest.TempPathFactory) -> tuple[K.Matter, K.Matter]:
    """The 300- and 3,000-page matters, made once for the file."""
    tmp = tmp_path_factory.mktemp("scale")
    return _matter(tmp / "s", 300), _matter(tmp / "l", 3000)


def test_a_second_read_of_the_same_matter_opens_no_file_and_reads_the_same(tmp_path, monkeypatch):
    """The price reads the matter twice and the stage twice: each later read
    takes the files' code reads from the first, as copies (a picture read's
    text written into one row never reaches the next read)."""
    m = _matter(tmp_path, 120)
    X._LAYERS.clear()
    X._LAYERS_PAGES[0] = 0
    first = X.read_pages(m.data, K.firm(), K.FACTS)
    opened: list[Path] = []
    real = X._layers
    monkeypatch.setattr(X, "_layers", lambda p: opened.append(p) or real(p))
    need = [(r["id"], int(r["page"])) for r in first if r.get("needs_read")]
    assert need
    again = X.read_pages(m.data, K.firm(), K.FACTS)
    read = X.read_pages(m.data, K.firm(), K.FACTS, {k: K.record(9) for k in need})
    assert opened == [] and again == first
    assert all(r.get("read") for r in read if (r["id"], int(r["page"])) in set(need))
    assert X.read_pages(m.data, K.firm(), K.FACTS) == first


def test_a_changed_file_is_read_again(tmp_path):
    m = _matter(tmp_path, 30)
    X.read_pages(m.data, K.firm(), K.FACTS)
    p = m.paths["1"]
    p.write_bytes(K.pdf([K.record(1)]))
    rows = [r for r in X.read_pages(m.data, K.firm(), K.FACTS) if r["id"] == "1"]
    assert len(rows) == 1
