"""Rehearsal 5 (2026-12-02): a locked file keeps a row for every page, and two
image-only files that merely look alike are both kept.

Every name, date and number here is invented and made in the test.
"""

from __future__ import annotations

from typing import Any

import exhibits_build_kit as K
from tasks.drafting import exhibits as X

LEFT = {"leave_out", "leave_out_named"}


def _locked(pages: int) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for n in range(pages):
        doc.new_page().insert_text((50, 50), f"VALLEY CLINIC page {n + 1}\nPatient: {K.CLIENT}\n")
    out = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-invented", user_pw="user-invented")
    doc.close()
    return out


def test_a_locked_file_gets_a_row_for_every_page_each_for_a_person_to_read(tmp_path):
    """FALSIFIER: the old code gave the 10-page locked file one row, so nine
    of its pages had none."""
    m = K.make(tmp_path, [*K.main_files(),
                          K.File("9", "Clinic export.pdf", "/Medical/Clinic", "medical_records", blob=_locked(10))])  # fmt: skip
    rows = [r for r in X.read_pages(m.data, K.firm(), K.FACTS) if r["id"] == "9"]
    assert [r["page"] for r in rows] == list(range(1, 11))
    assert all(r["unopenable"] and r["needs_read"] and not r["uncounted"] for r in rows)
    assert all(X.decision_of(r) == "needs_read" for r in rows)  # never left out


def test_a_file_whose_page_count_cannot_be_read_holds_and_says_so(tmp_path):
    m = K.make(tmp_path, [*K.main_files(),
                          K.File("9", "Damaged scan.pdf", "/Medical/Clinic", "medical_records", blob=b"%PDF-1.4 damaged")])  # fmt: skip
    rows = [r for r in X.read_pages(m.data, K.firm(), K.FACTS) if r["id"] == "9"]
    assert len(rows) == 1 and rows[0]["uncounted"] and rows[0]["needs_read"]


def _scan(title: str, pages: int = 3) -> bytes:
    """``pages`` scans with no text layer, the same pictures every call; the
    title changes the file's bytes and nothing a page shows."""
    import pymupdf

    doc = pymupdf.open(stream=K.pdf([K.SCANNED] * pages), filetype="pdf")
    doc.set_metadata({"title": title})
    out = doc.tobytes()
    doc.close()
    return out


def test_two_image_only_files_that_look_alike_but_differ_in_bytes_are_both_kept(tmp_path):
    """FALSIFIER: the old rule matched page fingerprints alone and left the
    second scan out as a copy."""
    from document_deliverables.matter_file.papers import pdf

    a, b = _scan("first export"), _scan("second export")
    assert a != b
    pa, pb = tmp_path / "a.pdf", tmp_path / "b.pdf"
    pa.write_bytes(a)
    pb.write_bytes(b)
    assert pdf.page_prints(pa) == pdf.page_prints(pb)
    m = K.make(tmp_path / "m", [
        K.File("3", "Clinic scan.pdf", "/Medical/Clinic", "medical_records", blob=a),
        K.File("13", "Clinic scan again.pdf", "/Medical/Clinic", "medical_records", blob=b),
    ])  # fmt: skip
    rows = K.by_page(X.read_pages(m.data, K.firm(), K.FACTS))
    assert all(rows[("13", p)]["kind"] != "duplicate" and X.decision_of(rows[("13", p)]) not in LEFT
               for p in (1, 2, 3)), rows  # fmt: skip


def test_the_same_bytes_are_still_a_copy_with_no_text(tmp_path):
    a = _scan("first export")
    m = K.make(tmp_path, [
        K.File("3", "Clinic scan.pdf", "/Medical/Clinic", "medical_records", blob=a),
        K.File("13", "Clinic scan (2).pdf", "/Medical/Clinic", "medical_records", blob=a),
    ])  # fmt: skip
    rows = K.by_page(X.read_pages(m.data, K.firm(), K.FACTS))
    assert all(rows[("13", p)]["kind"] == "duplicate" for p in (1, 2, 3))


def _ocr_scan(text: str) -> bytes:
    """A scanned page with a short text layer over its picture (the picture
    check decodes the picture to measure its area)."""
    import pymupdf

    doc = pymupdf.open(stream=K.pdf([K.SCANNED]), filetype="pdf")
    doc[0].insert_text((40, 700), text, fontsize=8, render_mode=3)
    out = doc.tobytes(no_new_id=True)
    doc.close()
    return out


def _mixed(tmp_path: Any) -> Any:
    import pymupdf

    doc = pymupdf.open()
    for blob in (K.pdf([K.record(1), K.SCANNED, K.BLANK_SCAN, K.PEN_SCAN, K.BLANK, K.fax_cover()]),
                 _ocr_scan(" ".join(f"visit {k} knee pain improving with therapy" for k in range(6))),
                 K.pdf([K.Stamped(K.record(2), 3), "Page 2 of 9", K.SCANNED])):  # fmt: skip
        doc.insert_pdf(pymupdf.open(stream=blob, filetype="pdf"))
    path = tmp_path / "mixed.pdf"
    doc.save(path)
    doc.close()
    return path


def test_the_picture_check_and_the_ink_test_share_one_open_document(tmp_path, monkeypatch):
    """FALSIFIER: the old read opened the file once more for the ink test, so
    the scan's picture was decoded a second time."""
    import pymupdf

    from document_deliverables.matter_file.papers import pdf

    path = _mixed(tmp_path)
    opened = []
    real = pymupdf.open
    monkeypatch.setattr(pymupdf, "open", lambda *a, **k: opened.append(1) or real(*a, **k))
    pdf.page_prints(path)
    pdf.record_layers(path)
    reads = len(opened)
    opened.clear()
    X._layers(path)
    assert len(opened) == reads + 1
