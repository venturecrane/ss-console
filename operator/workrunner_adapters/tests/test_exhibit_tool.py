"""``row_tools exhibit`` through the drafting lane's own exhibit code, and the built PDF through result_check: real PDFs
(pymupdf, the jobs venv's), a stand-in seat. Run in the jobs venv by operator-substrate.yml; elsewhere it skips.
Every name, date and id is invented.

FALSIFIER (the branch before this change): there was no verb, the lead built exhibits by hand, and the check filed a
hand-built PDF holding another patient's pages."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
pytest.importorskip("jobs.drafting.exhibits", reason="the jobs runner is the jobs venv's")

from workrunner_adapters import exhibit_check as xc, result_check, row_tools  # noqa: E402 - after the skips

ROW = "01HEXHIBITEXHIBITEXHIBIT00"
MATTER = "matter-invented-91"
CLIENT = {"name": "Avery Testerman", "birth_date": "1981-03-14", "other_names": []}


def note(name: str, dob: str, n: int) -> str:
    return (
        f"VALLEY ORTHOPAEDICS CLINIC - OFFICE VISIT\nPatient: {name}   DOB: {dob}\nDate of service: 0{n}/1{n}/2025\n"
        "Chief complaint: neck pain and low back pain after a motor vehicle collision.\n"
        f"Plan: physical therapy twice a week, follow up in {n + 2} weeks. Visit note {n}.\n"
    )


def bill(name: str, dob: str, n: int) -> str:
    return f"VALLEY CLINIC ITEMIZED STATEMENT\nPatient: {name}   DOB: {dob}\nOffice visit {n}: $2{n}0.00\n"


MINE = [note("Avery Testerman", "03/14/1981", n) for n in (1, 2, 3)]
THEIRS = [note("Jordan Placeholder", "07/22/1964", n) for n in (4, 5)]


class Seat:
    def __init__(self, people: list[dict[str, Any]] | None = None) -> None:
        self.people = [CLIENT] if people is None else people

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "handover_row":
            return {"ok": True, "row": {"id": ROW, "matter_id": MATTER, "claimed_at": "2026-12-16T10:00:00Z"}}
        if op == "client_names":
            return {"ok": True, "clients": self.people}
        return {"ok": False, "error": "unknown_op"}


def _write_pdf(path: Path, pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((50, 72), text, fontsize=10)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path.read_bytes()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / f"task-monitor-20261216T000000-{ROW}.md").write_text("A firm request.\n")
    h = tmp_path / "workrunner" / ROW
    files = h / row_tools.CASE_FILES / "files"
    _write_pdf(files / "f-r1 Valley Clinic Records.pdf", MINE)
    _write_pdf(files / "f-r2 Desert Hospital Records.pdf", THEIRS)  # another person's chart, in the client's folder
    _write_pdf(files / "f-b1 Valley Clinic Bill.pdf", [bill("Avery Testerman", "03/14/1981", 1)])
    _write_pdf(files / "f-b2 Harbor Imaging Bill.pdf", [bill("Avery Testerman", "03/14/1981", 2)])
    listing = [{"id": "f-r1", "name": "Valley Clinic Records.pdf", "ext": ".pdf"},
               {"id": "f-r2", "name": "Desert Hospital Records.pdf", "ext": ".pdf"},
               {"id": "f-b1", "name": "Valley Clinic Bill.pdf", "ext": ".pdf"},
               {"id": "f-b2", "name": "Harbor Imaging Bill.pdf", "ext": ".pdf"}]  # fmt: skip
    (h / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(listing))
    return h


def _check(home: Path, pdf: Path, name: str, **entry: Any) -> dict[str, Any]:
    result = {"form": "new_document", "files": [{"path": str(pdf), "name": name, **entry}]}
    result_check.run(home, {"id": ROW, "matter_id": MATTER, "envelope": {"lane": "drafting"}}, result)
    return json.loads((home / result_check.CHECK_JSON).read_text())


def test_the_tool_leaves_another_persons_chart_out_and_its_exhibit_passes_the_check(home, capsys) -> None:
    end = row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r1", "f-r2"])
    assert end == "4 pages", capsys.readouterr().out  # the cover and the client's three pages
    out = capsys.readouterr().out
    assert "LEFT OUT f-r2 pages 1-2 other" in out
    record = json.loads((home / xc.EXHIBITS / "A" / xc.MANIFEST).read_text())
    assert [d["id"] for d in record["documents"]] == ["f-r1"] and record["left_out_documents"][0]["id"] == "f-r2"
    assert json.loads((home / row_tools.CASE_FILES / xc.CLIENTS).read_text()) == [CLIENT]
    assert _check(home, Path(record["path"]), "Exhibit A.pdf")["ok"] is True


def test_a_hand_built_exhibit_with_the_other_persons_pages_is_refused(home, tmp_path) -> None:
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r1"]) == "4 pages"  # lays out the clients
    pdf = tmp_path / "hand" / "Exhibit A.pdf"
    _write_pdf(pdf, ["EXHIBIT A", *MINE, *THEIRS])
    got = _check(home, pdf, "Exhibit A.pdf")
    assert got["ok"] is False
    assert sorted(f["page"] for f in got["findings"] if f["code"] == "other_persons_page") == [5, 6]


def test_a_page_the_lead_leaves_out_is_left_out_and_named(home, capsys) -> None:
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r1:without=2"]) == "3 pages"
    assert "LEFT OUT f-r1 pages 2 by_lead" in capsys.readouterr().out


def test_a_bills_exhibit_names_the_bill_it_lacks_and_the_check_refuses_it_until_named(home, capsys) -> None:
    assert row_tools.run("exhibit", Seat(), home, ROW, ["bills", "B", "f-b1"]) == "2 pages"
    assert "BILL NOT IN EXHIBIT f-b2" in capsys.readouterr().out
    record = json.loads((home / xc.EXHIBITS / "B" / xc.MANIFEST).read_text())
    got = _check(home, Path(record["path"]), "Exhibit B - Medical Bills.pdf")
    assert [(f["code"], f.get("bill")) for f in got["findings"]] == [("bill_not_in_exhibit", "f-b2")]
    left = [{"file_id": "f-b2", "reason": "produced in the firm's earlier response"}]
    assert _check(home, Path(record["path"]), "Exhibit B - Medical Bills.pdf", left_out=left)["ok"] is True


def test_a_scan_with_no_saved_reading_is_named_to_read_first(home, capsys) -> None:
    scan = home / row_tools.CASE_FILES / "files" / "f-s1 Scan.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(60, 60, 400, 300), color=(0, 0, 0), fill=(0.2, 0.2, 0.2))  # ink, no text
    doc.save(str(scan))
    doc.close()
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-s1"]) == "needs_read 1"
    assert "READ FIRST f-s1 pages 1" in capsys.readouterr().out
    (home / "pages" / "f-s1").mkdir(parents=True)
    (home / "pages" / "f-s1" / "1.txt").write_text(f"=== Scan.pdf | page 1 | read by the lead ===\n{MINE[0]}")
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-s1"]) == "2 pages"
    record = json.loads((home / xc.EXHIBITS / "A" / xc.MANIFEST).read_text())
    assert _check(home, Path(record["path"]), "Exhibit A.pdf")["ok"] is True  # the scan decided by its reading


def _scan_pdf(path: Path, pages: list[str | None]) -> Path:
    """A PDF whose ``None`` pages are scans: ink and no text layer."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text is None:
            page.draw_rect(pymupdf.Rect(60, 60, 400, 300), color=(0, 0, 0), fill=(0.3, 0.3, 0.3))
        else:
            page.insert_text((50, 72), text, fontsize=10)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def test_a_scanned_paper_gets_the_labelled_page_check_only(home, tmp_path) -> None:
    """A signed, scanned paper the lead made (no exhibit): its scans are no finding; another person's labelled text
    page is still refused."""
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([CLIENT]))
    pdf = _scan_pdf(tmp_path / "hand" / "Signed Verification.pdf", [None, None])
    assert _check(home, pdf, "Signed Verification.pdf")["ok"] is True
    mixed = _scan_pdf(tmp_path / "hand" / "Treatment Summary.pdf", [MINE[0], None, THEIRS[0], None])
    got = _check(home, mixed, "Treatment Summary.pdf")
    assert sorted((f["code"], f["page"]) for f in got["findings"]) == [("other_persons_page", 3)]


def test_a_hand_made_exhibit_of_scans_is_refused(home, tmp_path) -> None:
    """Image-only, or partly scanned beside the client's pages: an exhibit the tool did not build is refused, and
    listing its pages as the client's does not clear that. FALSIFIER (the first version): both passed."""
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([CLIENT]))
    for name, pages in (("Exhibit A.pdf", [None, None]), ("Exhibit C.pdf", [MINE[0], None, MINE[1]])):
        pdf = _scan_pdf(tmp_path / "hand" / name, pages)
        got = _check(home, pdf, name, client_pages=[1, 2, 3])
        assert [f["code"] for f in got["findings"]] == [xc.NOT_BUILT], name


def test_leaving_out_only_a_reports_header_page_is_refused_until_the_whole_report_is_out(home, capsys) -> None:
    """``:without=`` drops another person's header page; the rest of that report names no one. The exhibit code keeps
    those pages for review; the check, deciding the whole source file, refuses them until they are left out too.
    FALSIFIER (the first version): the check decided only the kept pages, which took the client's page before them."""
    rest = ["Continued: impression, lumbar strain.", "Continued: plan reviewed with the patient."]
    _write_pdf(home / row_tools.CASE_FILES / "files" / "f-r4 Mixed Records.pdf", [MINE[0], THEIRS[0], *rest])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r4:without=2"]) == "4 pages"
    assert "REVIEW f-r4 pages 3-4" in capsys.readouterr().out
    record = json.loads((home / xc.EXHIBITS / "A" / xc.MANIFEST).read_text())
    got = _check(home, Path(record["path"]), "Exhibit A.pdf")
    assert got["ok"] is False and sorted(f["page"] for f in got["findings"]) == [3, 4]  # the exhibit's pages 3 and 4
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r4:without=2-4"]) == "2 pages"
    record = json.loads((home / xc.EXHIBITS / "A" / xc.MANIFEST).read_text())
    assert _check(home, Path(record["path"]), "Exhibit A.pdf")["ok"] is True


def _photo(path: Path) -> Path:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), 0)
    pix.clear_with(90)
    path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(str(path))
    return path


def test_a_photo_exhibit_built_as_other_is_filed_once_the_lead_lists_its_pages(home, capsys) -> None:
    """Scene photographs: a picture file and a scanned page, no text. FALSIFIER (before ``other``): no kind built
    them, and the stop refused every photograph exhibit."""
    files = home / row_tools.CASE_FILES / "files"
    _photo(files / "f-p1 Scene Photo 1.png")
    _scan_pdf(files / "f-p2 Scene Photo 2.pdf", [None])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p2"]) == "3 pages"
    assert "OPEN f-p1 page 1" in capsys.readouterr().out
    record = json.loads((home / xc.EXHIBITS / "D" / xc.MANIFEST).read_text())
    assert record["kind"] == xc.OTHER_KIND
    got = _check(home, Path(record["path"]), "Exhibit D - Photographs.pdf")
    assert sorted((f["code"], f["page"]) for f in got["findings"]) == [("page_unreadable", 2), ("page_unreadable", 3)]
    assert _check(home, Path(record["path"]), "Exhibit D - Photographs.pdf", client_pages=[2, 3])["ok"] is True


def test_a_photo_exhibit_with_another_persons_medical_page_is_refused(home, tmp_path, capsys) -> None:
    files = home / row_tools.CASE_FILES / "files"
    _photo(files / "f-p1 Scene Photo 1.png")
    _write_pdf(files / "f-p3 Photo Log.pdf", ["Photograph 1: the intersection, looking north.", THEIRS[0]])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p3"]) == "other_persons_page 1"
    assert "OTHER PERSON f-p3 pages 2" in capsys.readouterr().out
    assert not (home / xc.EXHIBITS / "D" / xc.MANIFEST).exists()
    # Assembled by hand instead, the same pages are refused at filing.
    pdf = _scan_pdf(tmp_path / "hand" / "Photo Log.pdf", [None, "Photograph 1: the intersection.", THEIRS[0]])
    got = _check(home, pdf, "Photo Log.pdf", client_pages=[1, 2])
    assert [(f["code"], f["page"]) for f in got["findings"]] == [("other_persons_page", 3)]
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p3:without=2"]) == "3 pages"


def test_an_other_exhibit_keeps_a_fax_cover_and_a_police_reports_driver_for_the_lead(home, capsys) -> None:
    """A fax cover the lane's rules leave out, and a police report naming the other driver and a birth date with no
    patient label: kept, for the lead to settle. FALSIFIER (979c86394): the cover was dropped and the driver's page
    refused the build."""
    files = home / row_tools.CASE_FILES / "files"
    cover = "FAX COVER SHEET\nTo: Records Department\nFrom: Valley Clinic\nPages: 2"
    police = "TRAFFIC COLLISION REPORT\nDriver 2: Jordan Placeholder\nDOB: 07/22/1964\nVehicle 2 northbound."
    _write_pdf(files / "f-x1 Collision Report.pdf", [cover, police])
    end = row_tools.run("exhibit", Seat(), home, ROW, ["other", "E", "f-x1"])
    assert end == "3 pages", capsys.readouterr().out
    record = json.loads((home / xc.EXHIBITS / "E" / xc.MANIFEST).read_text())
    got = _check(home, Path(record["path"]), "Exhibit E.pdf")
    assert all(f["code"] == "page_whose_unclear" for f in got["findings"])
    assert _check(home, Path(record["path"]), "Exhibit E.pdf", client_pages=[2, 3])["ok"] is True


def test_an_other_exhibit_whose_document_is_left_with_no_pages_is_a_plain_refusal(home) -> None:
    _write_pdf(home / row_tools.CASE_FILES / "files" / "f-x2 Photo Log.pdf", ["Photograph 1: the intersection."])
    _photo(home / row_tools.CASE_FILES / "files" / "f-p1 Scene Photo 1.png")
    end = row_tools.run("exhibit", Seat(), home, ROW, ["other", "E", "f-p1", "f-x2:without=1"])
    assert end.startswith("nothing_kept f-x2")


def test_a_pdf_that_does_not_open_is_refused(home, tmp_path) -> None:
    pdf = tmp_path / "hand" / "Attachment 3.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.7 invented, cut short")
    assert [f["code"] for f in _check(home, pdf, "Attachment 3.pdf")["findings"]] == ["pdf_pages_unread"]


def test_no_clients_on_the_seat_builds_nothing(home) -> None:
    assert row_tools.run("exhibit", Seat(people=[]), home, ROW, ["records", "A", "f-r1"]) == "clients_none"
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-zz"]) == "fetch_first"
    assert row_tools.run("exhibit", Seat(), home, ROW, ["minutes", "A", "f-r1"]) == "usage"
