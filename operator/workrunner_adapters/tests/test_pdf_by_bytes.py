"""A fetched file is a PDF by its bytes, never by its name: ``row_tools fetch`` saves each file as
``<file id> <listed name>``, and a firm's listed names often have no ".pdf" ending. Every value is invented.

FALSIFIER (the c11r rehearsal): ``row_tools save`` refused every one of the lead's 87 page readings with
``no_such_page``, because the page count was read from the name's suffix."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from workrunner_adapters import chron_records, handover_job, row_tools
from workrunner_adapters.records_rehearsal import page_count
from workrunner_adapters.tests.chron_fakes import TEXT, FakeTools, fake_pdf

HEAD = b"%PDF-1.4\n"


def _pdf(pages: list[str]) -> bytes:
    """A small real PDF: a page of Helvetica text per entry, its cross-reference table at true offsets."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    kids = []
    for text in pages:
        body = f"BT /F1 10 Tf 40 700 Td ({text}) Tj ET"
        objs.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objs)} 0 R "
            "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>"
        )
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = HEAD, []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "01JREQUEST0000000000000000"
    (h / row_tools.CASE_FILES / "files").mkdir(parents=True)
    return h


def _fetched(home: Path, name: str, data: bytes) -> Path:
    path = home / row_tools.CASE_FILES / "files" / name
    path.write_bytes(data)
    return path


def test_a_fetched_pdf_with_no_ending_is_counted_and_its_pages_saved(home, tmp_path) -> None:
    path = _fetched(home, "F1 Records from clinic", _pdf(["Invented visit one.", "Invented visit two."]))
    assert page_count(path) == 2
    assert handover_job._page_count(home, "F1") == 2
    reading = tmp_path / "reading.txt"
    reading.write_text("Invented visit two, read by the lead.")
    assert row_tools.save(home, "F1", "2", reading) == "saved 1"
    assert row_tools.save(home, "F1", "3", reading) == "no_such_page"


def test_by_hand_lays_out_the_text_of_a_pdf_with_no_ending(home) -> None:
    pytest.importorskip("pypdf", reason="the text layer is read with pypdf, the jobs venv's")
    path = _fetched(home, "F1 Records from clinic", _pdf(["Invented visit one.", "Invented visit two."]))
    assert row_tools._by_hand(home, "F1", path, [1, 2]) == []
    assert "Invented visit two." in (home / "pages" / "F1" / "2.txt").read_text()


@pytest.mark.parametrize(
    ("name", "data", "count"),
    [
        ("F2 Intake form", b"Invented plain text, no PDF in it.", None),  # no ending, not a PDF
        ("F3 Scan.PDF.txt", _pdf(["Invented page."]), 1),  # a PDF whatever the ending says
        ("F4 Report.pdf", b"<html>invented error page</html>", None),  # named a PDF, and not one
        ("F5 Billing statement", b"\xef\xbb\xbf \n" + _pdf(["Invented bill."]), 1),  # a BOM and whitespace first
    ],
)
def test_the_bytes_decide_whatever_the_name_says(home, tmp_path, name, data, count) -> None:
    path = _fetched(home, name, data)
    assert chron_records.is_pdf(path) is (count is not None)
    assert page_count(path) == count
    reading = tmp_path / "reading.txt"
    reading.write_text("Invented reading.")
    assert row_tools.save(home, name.partition(" ")[0], "1", reading) == ("saved 1" if count else "no_such_page")


@pytest.mark.parametrize(
    "before",
    [b"\x00" * 16, b"Invented scanner banner line\n", b"\xff\xfe"],
    ids=["nuls", "a-text-line", "utf-16-bom"],
)
def test_a_pdf_with_bytes_before_its_header_is_counted(home, before) -> None:
    """FALSIFIER (#4733's review): only a header at the start, after a BOM or whitespace, was taken; poppler, mupdf
    and pypdf read a PDF whose header is within its first 1024 bytes, and main counted it."""
    path = _fetched(home, "F7 Records from clinic", before + _pdf(["Invented one.", "Invented two."]))
    assert chron_records.is_pdf(path) and handover_job._page_count(home, "F7") == 2


def test_an_image_file_keeps_its_ending_rule(home) -> None:
    _fetched(home, "F6 Wound photo.jpg", b"\xff\xd8\xff invented")
    assert handover_job._page_count(home, "F6") == 1
    _fetched(home, "F8 Scan.jpg", _pdf(["Invented page."]))  # a PDF named a picture keeps the picture's route
    assert handover_job._page_count(home, "F8") == 1


class _Headed(FakeTools):
    """The stand-in tools, for a stand-in PDF that starts with a PDF's first bytes."""

    def _pages(self, pdf: Path) -> list[str]:
        return list(json.loads(pdf.read_bytes().removeprefix(HEAD))["pages"])


def test_the_records_layout_reads_a_pdf_with_no_ending(tmp_path) -> None:
    matter = tmp_path / "matter"
    matter.mkdir()
    (matter / "f1 Records from clinic").write_bytes(HEAD + fake_pdf(TEXT, TEXT))
    (matter / "f2 Notes").write_bytes(b"Invented plain text.")
    (matter / "f3 Scan.jpg").write_bytes(HEAD + fake_pdf(TEXT))  # a known ending keeps its route: a picture
    chron_records.lay_out(matter, tmp_path / "records", _Headed())
    got = json.loads((tmp_path / "records" / "manifest.json").read_text())
    by = {f["file"]: f for f in got["files"]}
    assert sorted(by) == ["Records from clinic", "Scan.jpg"] and by["Records from clinic"]["page_count"] == 2
    assert by["Scan.jpg"]["page_count"] == 1 and by["Scan.jpg"]["pages"][0]["image"]
    assert [(r["file"], r["why"]) for r in got["not_read"]] == [("Notes", chron_records.NOT_A_RECORD)]


def test_an_email_quoting_a_pdf_header_stays_an_email(tmp_path, monkeypatch) -> None:
    matter = tmp_path / "matter"
    matter.mkdir()
    (matter / "f4 Note from clinic.eml").write_bytes(b"Subject: invented\n\n%PDF-1.4 quoted in the body.\n")
    routed: list[str] = []
    monkeypatch.setattr(chron_records._Layout, "email", lambda self, path, name, fid: routed.append(name))
    monkeypatch.setattr(chron_records._Layout, "record", lambda self, *a, **k: pytest.fail("laid out as a PDF"))
    assert chron_records.ending(matter / "f4 Note from clinic.eml", chron_records.KNOWN) == ".eml"
    chron_records.lay_out(matter, tmp_path / "records", _Headed())
    assert routed == ["Note from clinic.eml"]
