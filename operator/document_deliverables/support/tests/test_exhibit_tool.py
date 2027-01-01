"""``row_tools exhibit`` through the drafting kind's own exhibit code, and the built PDF through result_check: real PDFs
(pymupdf, the tasks venv's), a stand-in seat. Run in the tasks venv by operator-substrate.yml; elsewhere it skips.
Every name, date and id is invented.

FALSIFIER (the branch before this change): there was no verb, the lead built exhibits by hand, and the check filed a
hand-built PDF holding another patient's pages. The verb is a helper: the check reads every filed page itself."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the tasks venv's")
pytest.importorskip("tasks.drafting.exhibits", reason="the task runner is the tasks venv's")

from document_deliverables.support import exhibit_check as xc, result_check, row_tools  # noqa: E402 - imported after the skips, which need the tasks venv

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


def _check(home: Path, pdf: Path, name: str, message: str = "", **entry: Any) -> dict[str, Any]:
    result = {"form": "new_document", "files": [{"path": str(pdf), "name": name, **entry}], "message": message}
    result_check.run(home, {"id": ROW, "matter_id": MATTER, "envelope": {"work_kind": "drafting"}}, result)
    return json.loads((home / result_check.CHECK_JSON).read_text())


def _refused(got: dict[str, Any]) -> list[int]:
    return sorted(f["page"] for f in got["findings"] if f["code"] in ("other_persons_page", "page_not_read"))


def _built(home: Path, letter: str) -> Path:
    (pdf,) = sorted((home / xc.EXHIBITS / letter).glob("*.pdf"))
    return pdf


def test_the_tool_leaves_another_persons_chart_out_and_its_exhibit_passes_the_check(home, capsys) -> None:
    end = row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r1", "f-r2"])
    assert end == "4 pages", capsys.readouterr().out  # the cover and the client's three pages
    assert "LEFT OUT f-r2 pages 1-2 other" in capsys.readouterr().out
    assert json.loads((home / row_tools.CASE_FILES / xc.CLIENTS).read_text()) == [CLIENT]
    assert _refused(_check(home, _built(home, "A"), "Exhibit A.pdf")) == []


def test_a_hand_built_exhibit_with_the_other_persons_pages_is_refused(home, tmp_path) -> None:
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r1"]) == "4 pages"  # lays out the clients
    pdf = tmp_path / "hand" / "Exhibit A.pdf"
    _write_pdf(pdf, ["EXHIBIT A", *MINE, *THEIRS])
    assert _refused(_check(home, pdf, "Exhibit A.pdf")) == [5, 6]


def test_a_page_the_lead_leaves_out_is_left_out_and_named(home, capsys) -> None:
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-r1:without=2"]) == "3 pages"
    assert "LEFT OUT f-r1 pages 2 by_lead" in capsys.readouterr().out


def test_a_bills_exhibit_names_the_bill_it_lacks(home, capsys) -> None:
    assert row_tools.run("exhibit", Seat(), home, ROW, ["bills", "B", "f-b1"]) == "2 pages"
    assert "BILL NOT IN EXHIBIT f-b2" in capsys.readouterr().out


def test_a_decedents_records_are_built_and_filed_as_the_patient_of_record(home, capsys) -> None:
    """A wrongful-death matter: the card names the heir; the records are the decedent's."""
    decedent = [note("Rowan Quillfeather", "02/09/1950", n) for n in (1, 2)]
    _write_pdf(home / row_tools.CASE_FILES / "files" / "f-d1 Decedent Records.pdf", decedent)
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-d1"]) != "3 pages"
    why = "the decedent, whose estate the client represents"
    args = ["records", "A", "f-d1", "--patient-of-record", f"Rowan Quillfeather|{why}"]
    assert row_tools.run("exhibit", Seat(), home, ROW, args) == "3 pages", capsys.readouterr().out
    por = {"name": "Rowan Quillfeather", "why": why}
    said = "Attached is Exhibit A.pdf, Rowan Quillfeather's records."
    assert _refused(_check(home, _built(home, "A"), "Exhibit A.pdf", said, patient_of_record=por)) == []
    assert _refused(_check(home, _built(home, "A"), "Exhibit A.pdf", said)) == [2, 3]
    assert row_tools.run("exhibit", Seat(), home, ROW, [*args[:3], "--patient-of-record", "Rowan"]) == "usage"


def test_a_scan_with_no_saved_reading_is_named_to_read_first(home, capsys) -> None:
    scan = home / row_tools.CASE_FILES / "files" / "f-s1 Scan.pdf"
    _scan_pdf(scan, [None])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-s1"]) == "needs_read 1"
    assert "READ FIRST f-s1 pages 1" in capsys.readouterr().out
    (home / "pages" / "f-s1").mkdir(parents=True)
    (home / "pages" / "f-s1" / "1.txt").write_text(f"=== Scan.pdf | page 1 | read by the lead ===\n{MINE[0]}")
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-s1"]) == "2 pages"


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


def test_an_exhibit_built_from_read_scans_carries_their_readings(home, capsys) -> None:
    """The tool saves each kept page's reading under the built PDF's page, so the check reads the scans: no
    page_not_read, and a labelled scan of someone not the client still refuses. FALSIFIER (9674126d2): every scanned
    page of a built exhibit was page_not_read."""
    files = home / row_tools.CASE_FILES / "files"
    for fid, text in (("f-s3", MINE[0]), ("f-s4", note("Rowan Quillfeather", "02/09/1950", 1))):
        _scan_pdf(files / f"{fid} Scan.pdf", [None])
        (home / "pages" / fid).mkdir(parents=True)
        (home / "pages" / fid / "1.txt").write_text(f"=== Scan.pdf | page 1 | read by the lead ===\n{text}")
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-s3"]) == "2 pages"
    assert _refused(_check(home, _built(home, "A"), "Exhibit A.pdf")) == []
    args = ["records", "F", "f-s4", "--patient-of-record", "Rowan Quillfeather|the decedent, whose estate sues"]
    assert row_tools.run("exhibit", Seat(), home, ROW, args) == "2 pages", capsys.readouterr().out
    got = _check(home, _built(home, "F"), "Exhibit F.pdf")
    assert [(f["code"], f["page"]) for f in got["findings"] if "page" in f] == [("other_persons_page", 2)]


def test_scans_are_filed_and_a_labelled_text_page_of_another_person_is_refused(home, tmp_path) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([CLIENT]))
    assert _refused(_check(home, _scan_pdf(tmp_path / "hand" / "Exhibit C.pdf", [None, None]), "Exhibit C.pdf")) == [
        1,
        2,
    ]
    mixed = _scan_pdf(tmp_path / "hand" / "Treatment Summary.pdf", [MINE[0], None, THEIRS[0], None])
    assert _refused(_check(home, mixed, "Treatment Summary.pdf")) == [2, 3, 4]  # 2 and 4 not read, 3 another's
    for n in (2, 4):
        (home / "r.txt").write_text("Signature page, signed by the client.")
        assert row_tools.run("save", Seat(), home, ROW, [str(mixed), str(n), str(home / "r.txt")]) == "saved 1"
    assert _refused(_check(home, mixed, "Treatment Summary.pdf")) == [3]


def _photo(path: Path, gray: int = 90) -> Path:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), 0)
    pix.clear_with(gray)
    path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(str(path))
    return path


def test_a_photo_exhibit_built_as_other_is_filed(home, capsys) -> None:
    files = home / row_tools.CASE_FILES / "files"
    _photo(files / "f-p1 Scene Photo 1.png")
    _scan_pdf(files / "f-p2 Scene Photo 2.pdf", [None])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p2"]) == "3 pages"
    assert "OPEN f-p1 page 1" in capsys.readouterr().out
    assert _refused(_check(home, _built(home, "D"), "Exhibit D - Photographs.pdf")) == [2, 3]  # read them first
    for n in (2, 3):
        (home / "r.txt").write_text(f"Photograph {n}: the intersection.")
        assert (
            row_tools.run("save", Seat(), home, ROW, [str(_built(home, "D")), str(n), str(home / "r.txt")]) == "saved 1"
        )
    assert _refused(_check(home, _built(home, "D"), "Exhibit D - Photographs.pdf")) == []


def test_a_photo_exhibit_with_another_persons_medical_page_is_refused(home, tmp_path, capsys) -> None:
    files = home / row_tools.CASE_FILES / "files"
    _photo(files / "f-p1 Scene Photo 1.png")
    _write_pdf(files / "f-p3 Photo Log.pdf", ["Photograph 1: the intersection, looking north.", THEIRS[0]])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p3"]) == "other_persons_page 1"
    assert "OTHER PERSON f-p3 pages 2" in capsys.readouterr().out
    pdf = _scan_pdf(tmp_path / "hand" / "Photo Log.pdf", [None, "Photograph 1: the intersection.", THEIRS[0]])
    assert _refused(_check(home, pdf, "Photo Log.pdf")) == [1, 3]  # 1 not read, 3 another's
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p3:without=2"]) == "3 pages"


def test_a_fetched_pdf_whose_listed_name_has_no_ending_is_built(home) -> None:
    """FALSIFIER (#4733's review): the exhibit took a file's kind from its ending, read none as Word and marked every
    row of it unbuildable. A fetched file is named as the firm listed it."""
    _write_pdf(home / row_tools.CASE_FILES / "files" / "F1 Records from clinic", MINE)
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "F1"]) == "4 pages"
    assert _check(home, _built(home, "A"), "Exhibit A.pdf")["findings"] == []


def test_an_other_exhibit_keeps_a_fax_cover_and_a_police_report_and_is_filed(home, capsys) -> None:
    cover = "FAX COVER SHEET\nTo: Records Department\nFrom: Valley Clinic\nPages: 2"
    police = "TRAFFIC COLLISION REPORT\nDriver 2: Jordan Placeholder\nDOB: 07/22/1964\nVehicle 2 northbound."
    _write_pdf(home / row_tools.CASE_FILES / "files" / "f-x1 Collision Report.pdf", [cover, police])
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "E", "f-x1"]) == "3 pages", capsys.readouterr().out
    got = _check(home, _built(home, "E"), "Exhibit E.pdf")["findings"]
    assert [(f["code"], f["page"]) for f in got] == [("other_birth_date_page", 3)]  # the other driver's birth date
    note = home / "reading.txt"
    note.write_text("Avery Testerman's collision report: the other driver's details.")
    assert row_tools.save(home, str(_built(home, "E")), "3", note) == "saved 1"
    assert _check(home, _built(home, "E"), "Exhibit E.pdf")["findings"] == []


def test_an_other_exhibit_whose_document_is_left_with_no_pages_is_a_plain_refusal(home) -> None:
    _write_pdf(home / row_tools.CASE_FILES / "files" / "f-x2 Photo Log.pdf", ["Photograph 1: the intersection."])
    _photo(home / row_tools.CASE_FILES / "files" / "f-p1 Scene Photo 1.png")
    end = row_tools.run("exhibit", Seat(), home, ROW, ["other", "E", "f-p1", "f-x2:without=1"])
    assert end.startswith("nothing_kept f-x2")


def test_a_pdf_that_does_not_open_is_refused(home, tmp_path) -> None:
    pdf = tmp_path / "hand" / "Attachment 3.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.7 invented, cut short")
    assert "pdf_does_not_open" in [f["code"] for f in _check(home, pdf, "Attachment 3.pdf")["findings"]]


def test_no_clients_on_the_seat_builds_nothing(home) -> None:
    assert row_tools.run("exhibit", Seat(people=[]), home, ROW, ["records", "A", "f-r1"]) == "clients_none"
    assert row_tools.run("exhibit", Seat(), home, ROW, ["records", "A", "f-zz"]) == "fetch_first"
    assert row_tools.run("exhibit", Seat(), home, ROW, ["minutes", "A", "f-r1"]) == "usage"


def test_a_rebuilt_exhibits_pages_are_never_read_by_what_stood_there_before(home, capsys) -> None:
    """FALSIFIER (7e48f5536): two photographs' readings stood in for another person's unread scan, built next under the
    same letter, and the check passed."""
    files = home / row_tools.CASE_FILES / "files"
    for n in (1, 2):
        _photo(files / f"f-p{n} Scene Photo {n}.png", 60 + n)
    _scan_pdf(files / "f-o1 Scan.pdf", [None, None])  # no one has read it
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p1", "f-p2"]) == "3 pages"
    (home / "r.txt").write_text("A photograph of the scene.")
    for n in (2, 3):
        args = [str(_built(home, "D")), str(n), str(home / "r.txt")]
        assert row_tools.run("save", Seat(), home, ROW, args) == "saved 1"
    assert _refused(_check(home, _built(home, "D"), "Exhibit D.pdf")) == []
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-o1"]) == "3 pages"
    assert _refused(_check(home, _built(home, "D"), "Exhibit D.pdf")) == [2, 3]
    assert row_tools.run("exhibit", Seat(), home, ROW, ["other", "D", "f-p2"]) == "2 pages"  # a page taken out
    assert _refused(_check(home, _built(home, "D"), "Exhibit D.pdf")) == [2]
