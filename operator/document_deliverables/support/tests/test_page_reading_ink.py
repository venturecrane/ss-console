"""A chronology's records page is read from its image too when its text layer does not account for its ink
(document_deliverables/support/page_reading.py), and its layer is kept (chron_records ``also_image``).

WHY (2026-12-21): a delivered chronology left pages unread whose text layer was one real header line over a scanned
body. Every page here is a real PDF made with the PDF library, every word invented. FALSIFIER: set
``INK_IN_TEXT_FLOOR`` to 0 (or measure no ink) and the header-over-scan tests fail; take the layer away from an
ink-caught page and the dark-band test fails.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")

from document_deliverables.support import page_reading as PR  # noqa: E402 - imported after the pymupdf skip above

from document_deliverables.support import chron_records  # noqa: E402 - imported after the pymupdf skip above

LETTER = (612, 792)
HEADER = "Valley Ortho Group  Patient: Ilsa Marrow  Visit 03/04/2025"  # 60 characters
WORDS = "The patient reports a dull ache in the left shoulder after lifting boxes at the warehouse. "


def _scan(width: int, height: int, *, ink: int = 20, paper: int = 245) -> bytes:
    """A grey picture like a scanned page: paper with dark bars where the typed lines were."""
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, width, height), False)
    pix.set_rect(pix.irect, (paper,))
    for y in range(40, height - 40, 28):
        pix.set_rect(pymupdf.IRect(40, y, width - 60, y + 9), (ink,))
    return pix.tobytes("png")


def _pdf(path: Path, pages: list[dict]) -> Path:
    """Each page: ``text`` drawn at the top, an optional picture (``image``: its box in points; ``light``, its ink
    lighter than ink; ``solid``, all of it ink, a logo)."""
    doc = pymupdf.open()
    for spec in pages:
        page = doc.new_page(width=LETTER[0], height=LETTER[1])
        if spec.get("image"):
            box = pymupdf.Rect(spec["image"])
            ink = 235 if spec.get("light") else 20
            png = _scan(int(box.width), int(box.height), ink=ink, paper=ink if spec.get("solid") else 245)
            page.insert_image(box, stream=png)
        if spec.get("text"):
            page.insert_textbox(pymupdf.Rect(36, 20, 576, 772), spec["text"], fontsize=9)
    doc.save(str(path))
    doc.close()
    return path


def _ink(path: Path) -> dict[int, float | None]:
    return chron_records.pdf_inks(path)


def _text(path: Path) -> list[str]:
    with pymupdf.open(str(path)) as doc:
        return [p.get_text() for p in doc]


FULL = (0, 40, 612, 792)


@pytest.mark.parametrize(
    ("spec", "image"),
    [
        ({"text": HEADER, "image": FULL}, True),  # a header line over a scanned body: its picture
        ({"text": "x" * 40}, False),  # 40 letters and nothing else on the page: text, as before
        ({"text": (WORDS * 34)[:3000], "image": FULL, "light": True}, False),  # real text over a light background
        ({"text": "Page 7 of 9"}, True),  # 10 letters and digits: its picture, as before
        ({"text": (WORDS * 3)[:200], "image": (550, 60, 560, 70), "solid": True}, False),  # a small mark, 200 chars
        # A solid logo with more ink than 200 characters of type: read from its picture. A false alarm costs one
        # transcription; the floor was set on a real count to lean this way (document_deliverables/support/page_reading.py).
        ({"text": (WORDS * 3)[:200], "image": (530, 60, 560, 84), "solid": True}, True),
        ({"text": HEADER, "image": (0, 400, 612, 750)}, True),  # a picture under half the page, under a header
    ],
)
def test_each_page_is_read_by_the_one_rule(tmp_path: Path, spec: dict, image: bool) -> None:
    pdf = _pdf(tmp_path / "p.pdf", [spec])
    text, ink = _text(pdf)[0], _ink(pdf).get(1)
    assert PR.from_image(text, ink) is image
    # A page with a text layer keeps it; the ink adds an image reading (``also_image``), never a loss of the text.
    assert chron_records.has_text(text) is not PR.few_letters(text)
    assert chron_records.also_image(text, ink) is (image and not PR.few_letters(text))


def test_the_header_over_a_scan_is_caught_by_its_ink_alone(tmp_path: Path) -> None:
    """The page clears the letter floor: only the ink says its layer is not the page (the falsifier)."""
    pdf = _pdf(tmp_path / "p.pdf", [{"text": HEADER, "image": (0, 400, 612, 750)}])
    text, ink = _text(pdf)[0], _ink(pdf)[1]
    assert not PR.few_letters(text) and not chron_records.also_image(text, None)  # the old rule: its header only
    assert ink is not None and ink < PR.INK_IN_TEXT_FLOOR


def test_a_blank_page_and_an_unmeasured_page_are_decided_by_their_letters(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "p.pdf", [{}, {"text": (WORDS * 3)[:200]}])
    inks = _ink(pdf)
    assert inks[1] is None  # no dark pixel at all: never an image read on its ink
    assert chron_records.pdf_inks(b"not a pdf") == {}  # cannot be drawn: the letters alone decide
    assert chron_records.has_text(_text(pdf)[1]) and not chron_records.also_image(_text(pdf)[1], None)


def test_a_turned_page_is_measured_as_it_is_shown(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "p.pdf", [{"text": (WORDS * 8)[:600]}])
    with pymupdf.open(str(pdf)) as doc:
        doc[0].set_rotation(90)
        doc.save(str(tmp_path / "turned.pdf"))
    assert _ink(tmp_path / "turned.pdf")[1] >= PR.INK_IN_TEXT_FLOOR


class _MuTools:
    """The records' PDF tools with MuPDF's text in place of pdftotext, and the real ink measure."""

    def page_count(self, pdf: Path) -> int:
        with pymupdf.open(str(pdf)) as doc:
            return len(doc)

    def page_texts(self, pdf: Path, count: int, work: Path) -> list[str]:
        return _text(pdf)

    page_inks = chron_records.Poppler.page_inks


def _laid(tmp_path: Path, specs: list[dict]) -> tuple[list[dict], dict]:
    matter = tmp_path / "matter"
    matter.mkdir()
    _pdf(matter / "f1 Ortho.pdf", specs)
    counts = chron_records.lay_out(matter, tmp_path / "records", _MuTools())  # type: ignore[arg-type]
    return json.loads((tmp_path / "records" / "manifest.json").read_text())["files"][0]["pages"], counts


def test_the_records_manifest_keeps_the_header_over_a_scan_and_marks_it_for_its_image(tmp_path: Path) -> None:
    pages, counts = _laid(tmp_path, [{"text": (WORDS * 8)[:600]}, {"text": HEADER, "image": FULL}, {"text": "Note"}])
    assert [p["has_text_layer"] for p in pages] == [True, True, False]
    assert [p.get("also_image", False) for p in pages] == [False, True, False]
    assert HEADER in (tmp_path / "records" / pages[1]["text"]).read_text()  # the header kept; the body from the image
    assert counts["image_pages"] == 1  # few letters: read from its image alone, exactly as before


def test_a_typed_page_under_a_dark_band_keeps_its_exact_text_and_is_marked_for_its_image(tmp_path: Path) -> None:
    """A full typed page with a black band across its foot (a fax header, a letterhead bar) fails the ink line, but
    its text layer is good: it is kept byte for byte, and the image reading is added."""
    typed = (WORDS * 20)[:1700]
    pages, _ = _laid(tmp_path, [{"text": typed, "image": (0, 690, 612, 792), "solid": True}])
    assert pages[0]["has_text_layer"] is True and pages[0]["also_image"] is True
    pdf = tmp_path / "matter" / "f1 Ortho.pdf"
    assert (tmp_path / "records" / pages[0]["text"]).read_text(encoding="utf-8") == _text(pdf)[0]


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="the poppler programs are not installed here")
def test_an_ordinary_text_pdf_reads_exactly_as_before(tmp_path: Path) -> None:
    """Every page of a typed PDF stays a text page: no transcription added."""
    matter = tmp_path / "matter"
    matter.mkdir()
    _pdf(matter / "f1 Letter.pdf", [{"text": (WORDS * 6)[:500]}, {"text": (WORDS * 20)[:1700]}])
    counts = chron_records.lay_out(matter, tmp_path / "records", chron_records.Poppler())
    pages = json.loads((tmp_path / "records" / "manifest.json").read_text())["files"][0]["pages"]
    assert [p["has_text_layer"] for p in pages] == [True, True] and counts["image_pages"] == 0
    assert all("also_image" not in p for p in pages)
