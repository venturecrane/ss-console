"""A page is read from its text layer only when the layer accounts for the page (records_contract.page_reading).

WHY (2026-12-21): a delivered chronology left pages unread whose text layer was one real header line over a scanned
body; every reader called them "has text". Every page here is a real PDF made with the PDF library, every word
invented. FALSIFIER: set ``INK_IN_TEXT_FLOOR`` to 0 (or measure no ink) and the header-over-scan tests fail, on
every caller.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")

from records_contract import page_reading as PR  # noqa: E402

from workrunner_adapters import chron_records, doc_pages, exhibit_check, row_tools  # noqa: E402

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
        # transcription; the floor was set on a real count to lean this way (records_contract.page_reading).
        ({"text": (WORDS * 3)[:200], "image": (530, 60, 560, 84), "solid": True}, True),
        ({"text": HEADER, "image": (0, 400, 612, 750)}, True),  # a picture under half the page, under a header
    ],
)
def test_each_page_is_read_by_the_one_rule(tmp_path: Path, spec: dict, image: bool) -> None:
    pdf = _pdf(tmp_path / "p.pdf", [spec])
    text, ink = _text(pdf)[0], _ink(pdf).get(1)
    assert chron_records.has_text(text, ink) is not image
    assert PR.from_image(text, ink) is image


def test_the_header_over_a_scan_is_caught_by_its_ink_alone(tmp_path: Path) -> None:
    """The page clears the letter floor: only the ink says its layer is not the page (the falsifier)."""
    pdf = _pdf(tmp_path / "p.pdf", [{"text": HEADER, "image": (0, 400, 612, 750)}])
    text, ink = _text(pdf)[0], _ink(pdf)[1]
    assert not PR.few_letters(text) and chron_records.has_text(text, None)  # the old rule: read as its header
    assert ink is not None and ink < PR.INK_IN_TEXT_FLOOR


def test_a_blank_page_and_an_unmeasured_page_are_decided_by_their_letters(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "p.pdf", [{}, {"text": (WORDS * 3)[:200]}])
    inks = _ink(pdf)
    assert inks[1] is None  # no dark pixel at all: never an image read on its ink
    assert chron_records.pdf_inks(b"not a pdf") == {}  # cannot be drawn: the letters alone decide
    assert chron_records.has_text(_text(pdf)[1], None)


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


def test_the_records_manifest_marks_the_header_over_a_scan_for_its_image(tmp_path: Path) -> None:
    matter = tmp_path / "matter"
    matter.mkdir()
    _pdf(matter / "f1 Ortho.pdf", [{"text": (WORDS * 8)[:600]}, {"text": HEADER, "image": FULL}, {"text": "Note"}])
    counts = chron_records.lay_out(matter, tmp_path / "records", _MuTools())  # type: ignore[arg-type]
    pages = json.loads((tmp_path / "records" / "manifest.json").read_text())["files"][0]["pages"]
    assert [p["has_text_layer"] for p in pages] == [True, False, False]
    assert pages[1]["text"] is None and pages[1]["read_as_image"] == "ink"
    assert "read_as_image" not in pages[2]  # few letters: an image read as before, not a change of this rule
    assert counts["image_pages"] == 2


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="the poppler programs are not installed here")
def test_an_ordinary_text_pdf_reads_exactly_as_before(tmp_path: Path) -> None:
    """Every page of a typed PDF stays a text page: no transcription added."""
    matter = tmp_path / "matter"
    matter.mkdir()
    _pdf(matter / "f1 Letter.pdf", [{"text": (WORDS * 6)[:500]}, {"text": (WORDS * 20)[:1700]}])
    counts = chron_records.lay_out(matter, tmp_path / "records", chron_records.Poppler())
    pages = json.loads((tmp_path / "records" / "manifest.json").read_text())["files"][0]["pages"]
    assert [p["has_text_layer"] for p in pages] == [True, True] and counts["image_pages"] == 0
    assert all("read_as_image" not in p for p in pages)


def test_the_leads_own_read_leaves_a_header_over_a_scan_unread(tmp_path: Path) -> None:
    pytest.importorskip("pypdf")
    pdf = _pdf(tmp_path / "f9 Clinic.pdf", [{"text": (WORDS * 6)[:500]}, {"text": HEADER, "image": FULL}])
    home = tmp_path / "home"
    stale = home / "pages" / "f9" / "2.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text(f"=== Clinic.pdf | page 2 ===\n{HEADER}\n")  # laid out by the earlier rule
    left = row_tools._by_hand(home, "f9", pdf, [1, 2])
    assert left == [2] and not stale.exists()
    assert (home / "pages" / "f9" / "1.txt").is_file()


def test_the_leads_own_saved_reading_is_never_removed(tmp_path: Path) -> None:
    pytest.importorskip("pypdf")
    pdf = _pdf(tmp_path / "f9 Clinic.pdf", [{"text": HEADER, "image": FULL}])
    mine = tmp_path / "home" / "pages" / "f9" / "1.txt"
    mine.parent.mkdir(parents=True)
    mine.write_text("=== Clinic.pdf | page 1 | read by the lead ===\nShoulder exam, full range of motion.\n")
    assert row_tools._by_hand(tmp_path / "home", "f9", pdf, [1]) == [1] and mine.is_file()


class _Saved:
    def __init__(self, pages: list[str]) -> None:
        self.pages = pages

    def of_bytes(self, data: bytes) -> list[str]:
        return self.pages


def _filed(tmp_path: Path, pdf: Path, saved: list[str]) -> list[tuple[str, int]]:
    from types import SimpleNamespace

    f = SimpleNamespace(name=pdf.name, data=pdf.read_bytes(), src=pdf)
    found, _ = exhibit_check.check(tmp_path, [f], {"files": []}, _Saved(saved))
    return [(x["code"], x["page"]) for x in found if x["code"] == "page_not_read"]


def test_a_filed_header_over_a_scan_is_not_read_until_the_lead_reads_it(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "Exhibit 4.pdf", [{"text": "EXHIBIT 4"}, {"text": HEADER, "image": FULL}])
    assert _filed(tmp_path, pdf, []) == [("page_not_read", 2)]  # the cover's short words are its own: read
    assert _filed(tmp_path, pdf, ["", HEADER]) == [("page_not_read", 2)]  # the header laid out again is no reading
    assert _filed(tmp_path, pdf, ["", "Shoulder exam on 03/04/2025, full range of motion."]) == []


def test_the_doorway_text_names_the_inked_pages_and_remakes_a_text_kept_by_the_earlier_rule(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "Scan.pdf", [{"text": (WORDS * 6)[:500]}, {"text": HEADER, "image": FULL}])
    dest = tmp_path / "text"
    answer = doc_pages.file_answer(doc_pages.file_text(pdf, dest, _MuTools()))
    assert answer["inked"] == [2]
    record = doc_pages.layer_record(Path(answer["path"]))
    record.write_text(json.dumps({"no_layer": [], "filled": []}))  # a text kept before this rule
    again = doc_pages.file_answer(doc_pages.file_text(pdf, dest, _MuTools()))
    assert again["inked"] == [2]


def test_the_prepared_matter_marks_a_file_whose_summary_must_be_made_again(tmp_path: Path) -> None:
    """The prepared cache keys a file's summary on the rule where the rule now reads a page from its image, and only
    there: an ordinary file keeps the summary it has."""
    from workrunner_adapters import prepare_layout

    matter = tmp_path / "matter"
    matter.mkdir()
    _pdf(matter / "f1 Ortho.pdf", [{"text": (WORDS * 8)[:600]}, {"text": HEADER, "image": FULL}])
    _pdf(matter / "f2 Letter.pdf", [{"text": (WORDS * 8)[:600]}])
    records = tmp_path / "records"
    chron_records.lay_out(matter, records, _MuTools())  # type: ignore[arg-type]
    manifest = json.loads((records / "manifest.json").read_text())
    got = {e["name"]: e for e in prepare_layout._laid(records, manifest, {})}
    assert got["Ortho.pdf"]["_ink"] is True and got["Letter.pdf"]["_ink"] is False
    assert sorted(got["Ortho.pdf"]["_pages"]) == [1]  # page 2 is read from its picture, never as its header


def test_the_drafting_matter_reads_a_header_over_a_scan_as_its_picture(tmp_path: Path) -> None:
    """The prepared matter (packs/law_ca/documents/prepared.py) cuts a page the Doorway names ``inked`` as a scan,
    unless a page store filled it with a reading; a short closing line stays the page's own text."""
    from packs.law_ca.documents import prepared
    from packs.law_ca.tests.test_drafting_prepared import MatterCtx

    class _Inked(MatterCtx):
        def read(self, target: str, query: dict) -> object:
            got = super().read(target, query)
            if target == "file_text":
                return {**got, "inked": [2, 3], "filled": [3]}  # type: ignore[dict-item]
            return got

    matter = {"Clinic.pdf": [(WORDS * 2)[:150], HEADER, f"{HEADER}\nShoulder exam, full range.", "Yours, Ward Pell"]}
    built = prepared.build(_Inked(matter=matter, runs={}, tmp=tmp_path))
    (entry,) = built["index"]["files"]
    assert entry["text"] == [1, 3, 4] and list(entry["scans"]) == ["2"]
