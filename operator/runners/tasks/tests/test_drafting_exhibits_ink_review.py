"""Review r32 (2026-12-02): what code calls blank, and what a recorded statement takes out.

H1: a page with no text and no picture but with lines drawn on it (a pain
diagram, a signature) was called blank with no ink test. M1: a faint
photocopy (strokes at gray 205 on white) read 0 ink against a fixed line of
200. H2: a document two-thirds typed Q/A took its scanned page out unread as
a recorded statement. Every value is invented (``exhibits_build_kit``).
"""

from __future__ import annotations

from pathlib import Path

import exhibits_build_kit as K
from tasks.drafting import exhibits as X


def _vector_pdf(tmp_path: Path) -> Path:
    """A typed note, then three pages with lines drawn and no picture: a pain
    diagram, a signature as two curves, a footer line beside a drawn box."""
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Patient: Avery Q. Testerman\n" + "Visit note text. " * 30, fontsize=9)
    sh = (pg := doc.new_page()).new_shape()
    sh.draw_circle((300, 150), 40)
    for a, b in [((300, 190), (300, 400)), ((300, 250), (220, 320)), ((300, 250), (380, 320))]:
        sh.draw_line(a, b)
    sh.finish(color=(0, 0, 0), width=2)
    sh.commit()
    sh = (pg := doc.new_page()).new_shape()
    sh.draw_bezier((100, 600), (150, 550), (200, 650), (260, 600))
    sh.draw_bezier((260, 600), (300, 560), (330, 640), (380, 590))
    sh.finish(color=(0, 0, 0.5), width=1.5)
    sh.commit()
    pg = doc.new_page()
    pg.insert_text((72, 770), "Page 4 of 4")
    sh = pg.new_shape()
    sh.draw_rect(pymupdf.Rect(100, 100, 400, 400))
    sh.draw_line((100, 100), (400, 400))
    sh.finish(color=(0, 0, 0), width=2)
    sh.commit()
    p = tmp_path / "drawn.pdf"
    doc.save(str(p))
    doc.close()
    return p


def test_a_page_with_only_drawn_lines_is_not_blank_and_is_read(tmp_path):
    """FALSIFIER: without the ink test on a text-empty page, pages 2-4 are
    called blank and left out unread."""
    layers = X._layers(_vector_pdf(tmp_path))
    assert layers is not None
    assert [(p["page"], p["blank"], p["usable"]) for p in layers[1:]] == [(2, False, False), (3, False, False),
                                                                          (4, False, False)]  # fmt: skip


def test_a_typed_page_with_only_a_footer_and_nothing_drawn_is_still_blank(tmp_path):
    """The masked ink test does not count the page's own words: a footer-only
    typed page stays blank at no cost."""
    footer = f"Printed 05/02/2026 10:14  {K.CLIENT}  Page 3 of 9\n"
    p = tmp_path / "f.pdf"
    p.write_bytes(K.pdf([K.record(1), footer, K.BLANK]))
    layers = X._layers(p)
    assert layers is not None and [x["blank"] for x in layers] == [False, True, True]


def _faint_pdf(tmp_path: Path) -> Path:
    """A scanned handwritten-style note photocopied faint: strokes at gray 205."""
    import pymupdf

    src = pymupdf.open()
    s = src.new_page()
    s.insert_text((72, 200), "Pt c/o neck pain 7/10, worse turning L. Plan: PT 2x/wk.\n" * 6, fontsize=14,
                  color=(205 / 255,) * 3)  # fmt: skip
    pix = s.get_pixmap(dpi=150)
    src.close()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=pix.tobytes("png"))
    p = tmp_path / "faint.pdf"
    doc.save(str(p))
    doc.close()
    return p


def test_a_faint_photocopy_has_ink_against_its_own_paper(tmp_path):
    """FALSIFIER: against a fixed dark line of 200 the page reads 0 ink, is
    called blank, and is left out unread."""
    p = _faint_pdf(tmp_path)
    assert X._ink(p, [1])[0] > X.BLANK_INK
    layers = X._layers(p)
    assert layers is not None and (layers[0]["blank"], layers[0].get("by_ink")) == (False, False)


def test_a_blank_scan_and_a_grey_blank_scan_stay_blank(tmp_path):
    """The paper is the page's own: an even grey back is as blank as a white one."""
    import pymupdf

    doc = pymupdf.open()
    for shade in (255, 214):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 170, 220), False)
        pix.set_rect(pix.irect, (shade, shade, shade))
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pix)
    p = tmp_path / "backs.pdf"
    doc.save(str(p))
    doc.close()
    assert all(x < X.BLANK_INK for x in X._ink(p, [1, 2]))


def test_a_scan_inside_a_mostly_q_and_a_document_keeps_its_read(tmp_path):
    """H2. FALSIFIER: the whole document was called a recorded statement, so
    the scanned page was left out with no read."""
    chart = K.File("1", "Statement packet.pdf", "/Medical", "medical_records",
                   [K.statement_page(1), K.statement_page(2), K.SCANNED])  # fmt: skip
    rows = K.by_page(K.decided(K.make(tmp_path, [chart])))
    assert {rows[("1", n)]["kind"] for n in (1, 2)} == {"recorded_statement"}
    assert rows[("1", 3)]["kind"] != "recorded_statement" and rows[("1", 3)]["decision"] == "needs_read"


_QA = "Q: Where did the pain start?\nA: Left knee.\nQ: When?\nA: Friday.\n"
_NOTE = "Progress note. Pt reports knee pain 6/10, worse on stairs. Plan: ice and rest. Dr. Sample"


def _third_page(pages: list[dict]) -> dict:
    rows = [{"id": "f1", "letter": "A", "page": p["page"], "whose": "client", "kind": "record",
             "needs_read": not p["usable"]} for p in pages]  # fmt: skip
    X._transcript(rows, pages)
    return rows[2]


def test_a_scan_read_from_its_picture_keeps_its_kind_after_the_read():
    """H2, review r32 re-read (its qa.py shape): two typed Q/A pages and a
    scanned progress note. FALSIFIER: once the paid read gave page 3 text, the
    stage pass called it a recorded statement and left it out, though the price
    pass had kept it for its read."""
    typed = [{"page": n, "text": _QA, "usable": True, "blank": False} for n in (1, 2)]
    before = _third_page([*typed, {"page": 3, "text": "", "usable": False, "blank": False}])
    after = _third_page([*typed, {"page": 3, "text": _NOTE, "usable": True, "blank": False, "read": True}])
    assert before["kind"] == after["kind"] == "record" and before["needs_read"]
    assert X.decision_of(after) == "keep"
    # A page read from its picture that is itself Q/A belongs to the statement.
    qa_read = _third_page([*typed, {"page": 3, "text": _QA, "usable": True, "blank": False, "read": True}])
    assert qa_read["kind"] == "recorded_statement"
