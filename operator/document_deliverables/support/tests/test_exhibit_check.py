"""exhibit_check, result_check's one stop on every filed PDF and Word file: a page whose patient label names someone
other than the client (or the lead's patient of record) is refused, page by page, the cover included, from the
file's own text. Nothing else about a filed file is refused here. The PDF's page texts are stand-ins (this suite has
no PDF library); a Word file is a real one. Every name, date and id is invented.

FALSIFIER (994d5391e): an exhibit whose bytes matched a manifest was decided over the manifest's source text, not
its own pages, and its cover was never read; a label split over two lines, "Pt:", or a bare "Name:" beside a birth
date was no label; a Word file was never read; a scanned page's saved reading was never read in a hand-made PDF."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from records_contract import wordxml
from document_deliverables.support import exhibit_check as xc, lead_says, result_check, row_tools

MATTER = "matter-invented-77"
CLIENT = {"name": "Avery Testerman", "birth_date": "1981-03-14", "other_names": []}


def visit(name: str, dob: str | None, n: int = 1) -> str:
    born = f"\nDOB: {dob}" if dob else ""
    return f"VALLEY CLINIC - OFFICE VISIT\nPatient: {name}{born}\nVisit note {n}: neck pain after a collision.\n"


MINE = visit("Avery Testerman", "03/14/1981")
THEIRS = visit("Jordan Placeholder", "07/22/1964")
COVER = "EXHIBIT A"
REST = "Continued: impression, lumbar strain; plan reviewed."
PAPER = "Treatment Summary.pdf"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "workrunner" / "owed-1"
    (h / row_tools.CASE_FILES / "files").mkdir(parents=True)
    (h / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([CLIENT]))
    return h


@pytest.fixture
def pages(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, list[str]]:
    """The page texts a PDF reader would give, by the file's bytes."""
    got: dict[bytes, list[str]] = {}
    monkeypatch.setattr(xc, "page_texts", lambda data: got.get(data))
    return got


def _run(home: Path, tmp_path: Path, name: str, data: bytes, message: str = "", **entry: Any) -> dict[str, Any]:
    path = tmp_path / "worker" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    result = {"form": "new_document", "files": [{"path": str(path), "name": name, **entry}], "message": message}
    row = {
        "id": "owed-1",
        "matter_id": MATTER,
        "document_class": "discovery_response",
        "envelope": {"work_kind": "drafting"},
    }
    result_check.run(home, row, result)
    return json.loads((home / result_check.CHECK_JSON).read_text())


def _mine(got: dict[str, Any]) -> list[tuple[str, Any]]:
    """This check's findings: the other checks of result_check are not this suite's."""
    codes = {
        "other_persons_page",
        "other_birth_date_page",
        "client_identity_unread",
        "pdf_does_not_open",
        "page_not_read",
        "follows_other_persons_page",
    } | {c for f in got["findings"] for c in [f["code"]] if c.startswith("patient_of_record")}
    return sorted((f["code"], f.get("page")) for f in got["findings"] if f["code"] in codes)


def _docx(text: str) -> bytes:
    paras = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines())
    xml = f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{paras}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(wordxml.DOCUMENT, xml)
    return buf.getvalue()


# ---- the reviewer's routes past the stop, each refused now ------------------------------------------------------
def _as_built(home: Path, pages: dict[bytes, list[str]], data: bytes) -> None:
    """The manifest ``row_tools exhibit`` wrote before this change, naming one source of the client's pages."""
    src = home / row_tools.CASE_FILES / "files" / "f-r1 source.pdf"
    src.write_bytes(b"%PDF invented source")
    pages[src.read_bytes()] = [MINE]
    doc = {"id": "f-r1", "name": "source.pdf", "pages": [1], "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
           "source": str(src)}  # fmt: skip
    (home / "exhibits" / "A").mkdir(parents=True)
    (home / "exhibits" / "A" / "exhibit.json").write_text(
        json.dumps(
            {
                "kind": "records",
                "sha256": hashlib.sha256(data).hexdigest(),
                "left_out_documents": [],
                "documents": [doc],
            }
        )
    )


def test_an_exhibit_is_read_from_its_own_pages_never_a_manifests_source(home, tmp_path, pages) -> None:
    """A manifest naming the client's source, and a PDF of those bytes whose own page is another person's.
    FALSIFIER (994d5391e): decided over the source's text, so it passed."""
    data = b"%PDF invented swapped page"
    pages[data] = [COVER, THEIRS]
    _as_built(home, pages, data)
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [("other_persons_page", 2)]


def test_a_cover_page_is_read_like_any_other(home, tmp_path, pages) -> None:
    """FALSIFIER (994d5391e): a built exhibit's cover was never read."""
    data = b"%PDF invented cover"
    pages[data] = [THEIRS, MINE]
    _as_built(home, pages, data)
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [("other_persons_page", 1)]


@pytest.mark.parametrize(
    "page",
    [
        "INTAKE FORM\nPatient:\nJordan Placeholder\nReason: follow-up.",  # the label on one line, the name on the next
        "INTAKE FORM\nPt: Jordan Placeholder\nReason: follow-up.",
        "INTAKE FORM\nPatient Name: Jordan Placeholder\nReason: follow-up.",
        "INTAKE FORM\nName: Jordan Placeholder   DOB: 07/22/1964\nReason: follow-up.",
        "INTAKE FORM\nName: Jordan Placeholder\nDOB: 07/22/1964\nReason: follow-up.",  # the birth date on the next line
    ],
)
def test_every_way_a_record_labels_its_patient_is_read(home, tmp_path, pages, page) -> None:
    """FALSIFIER (994d5391e): none of these was a patient label, so each was filed."""
    data = b"%PDF invented label " + page.encode()
    pages[data] = [MINE, page]
    assert _mine(_run(home, tmp_path, PAPER, data)) == [("other_persons_page", 2)]


def test_a_word_file_is_read_as_one_page(home, tmp_path, pages) -> None:
    """FALSIFIER (994d5391e): a Word file was never read for whose record it holds."""
    got = _run(home, tmp_path, "Records Summary.docx", _docx("SUMMARY\n" + THEIRS))
    assert _mine(got) == [("other_persons_page", 1)]
    assert _mine(_run(home, tmp_path, "Records Summary.docx", _docx("SUMMARY\n" + MINE))) == []


def test_a_scanned_page_is_read_by_its_saved_reading(home, tmp_path, pages) -> None:
    """A page with no text layer, read and saved by ``row_tools read``. FALSIFIER (994d5391e): never read."""
    data = b"%PDF invented scan"
    pages[data] = [MINE, ""]
    files = home / row_tools.CASE_FILES / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / f"f-s1 {PAPER}").write_bytes(data)  # the case's file, filed as it is, under whatever name
    (home / "pages" / "f-s1").mkdir(parents=True)
    (home / "pages" / "f-s1" / "2.txt").write_text(f"=== {PAPER} | page 2 ===\n{THEIRS}")
    assert _mine(_run(home, tmp_path, "Filed As.pdf", data)) == [("other_persons_page", 2)]


def test_a_reading_never_stands_in_for_another_files_page_under_the_same_name(home, tmp_path, pages) -> None:
    """Every route a PDF changes under one name: made again, a page taken out, another put in its place, a copy of a
    case file with that name. FALSIFIER (7e48f5536): readings were kept by name and page number, and each passed."""
    first, again = b"%PDF invented photographs", b"%PDF invented, made again"
    pages[first], pages[again] = [MINE, "", ""], [MINE, ""]
    for n in (2, 3):
        assert _save(home, _at(tmp_path, "Exhibit D.pdf", first), n, "A photograph of the scene.") == "saved 1"
    assert _mine(_run(home, tmp_path, "Exhibit D.pdf", first)) == []
    assert _mine(_run(home, tmp_path, "Renamed.pdf", first)) == []  # the same bytes, whatever they are called
    assert _mine(_run(home, tmp_path, "Exhibit D.pdf", again)) == [("page_not_read", 2)]
    (home / "pages" / "f-s1").mkdir(parents=True)
    (home / "pages" / "f-s1" / "2.txt").write_text("=== Exhibit D.pdf | page 2 ===\nA photograph of the scene.")
    assert _mine(_run(home, tmp_path, "Exhibit D.pdf", again)) == [("page_not_read", 2)]


def test_two_case_files_of_one_name_never_share_a_reading(home, tmp_path, pages) -> None:
    """FALSIFIER (1662a260b): the prepared file was found by its bytes and its pages looked up by its name, where
    another file called the same had been read."""
    data = b"%PDF invented, prepared and never read"
    pages[data] = [MINE, ""]
    prepared = home / "prepared"
    prepared.mkdir()
    (prepared / "READY").touch()
    entry = {"name": "Scan.pdf", "file_id": "f-s1", "sha256": hashlib.sha256(data).hexdigest(), "pages": 2}
    (prepared / "scan.txt").write_text("")
    (prepared / "index.json").write_text(json.dumps({"files": [{**entry, "read": [], "text": "scan.txt"}]}))
    (home / "pages" / "f-s2").mkdir(parents=True)
    (home / "pages" / "f-s2" / "2.txt").write_text("=== Scan.pdf | page 2 ===\nA photograph of the scene.")
    assert _mine(_run(home, tmp_path, "Scan.pdf", data)) == [("page_not_read", 2)]


def _at(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / "made" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


# ---- what is never refused -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "page",
    [
        "TRAFFIC COLLISION REPORT\nDriver 2: Jordan Placeholder\nDOB: 07/22/1964\nVehicle 2 northbound.",
        "DECLARATIONS PAGE\nNamed driver: Jordan Placeholder\nDate of Birth: 07/22/1964\nPolicy period 2025-2026.",
        "EXHIBIT INDEX\nExhibit A  Valley Clinic records\nExhibit B  Harbor Imaging bills",
        "Photograph 3: the intersection, looking north.",
    ],
)
def test_police_reports_indexes_and_photographs_are_filed(home, tmp_path, pages, page) -> None:
    """A police report's driver or a declarations page beside the client's pages prints another birth date: flagged,
    but only ever as a page a saved reading naming the client clears, never as another person's page."""
    data = b"%PDF invented other " + page.encode()
    pages[data] = [COVER, page, MINE]
    got = _run(home, tmp_path, "Exhibit C.pdf", data)
    assert {c for c, _ in _mine(got)} <= {"other_birth_date_page"}
    assert not any(f["code"].startswith("exhibit") for f in got["findings"])
    assert _save(home, tmp_path / "worker" / "Exhibit C.pdf", 2, "Avery Testerman's collision: the other driver.")
    assert _mine(_run(home, tmp_path, "Exhibit C.pdf", data)) == []


@pytest.mark.parametrize(
    ("page", "refused"),
    [
        (visit("Riley Testerman", "11/02/1958"), True),  # a relative: the surname, a birth date not the client's
        (visit("Riley Testerman", None), False),  # the surname alone: never sure
        (visit("Casey Fernwood", "03/14/1981"), False),  # the client's birth date under another name: never sure
        (visit("Casey Fernwood", None), True),
    ],
)
def test_who_the_patient_label_names_decides_a_refusal(home, tmp_path, pages, page, refused) -> None:
    data = b"%PDF invented who " + page.encode()
    pages[data] = [MINE, page]
    assert bool(_mine(_run(home, tmp_path, PAPER, data))) is refused


def test_a_guarantor_or_guardian_is_not_the_patient(home, tmp_path, pages) -> None:
    guarantor = "BILLING SUMMARY\nPatient: Jordan Placeholder DOB: 07/22/1964 Guarantor: Avery Testerman\n"
    data = b"%PDF invented guarantor"
    pages[data] = [MINE, guarantor]
    assert _mine(_run(home, tmp_path, PAPER, data)) == [("other_persons_page", 2)]
    minor = {"name": "Sky Testerman", "birth_date": "2015-05-05", "other_names": []}
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([minor]))
    child = b"%PDF invented minor"
    pages[child] = [
        "PEDIATRIC CLINIC\nPatient: Sky Testerman DOB: 05/05/2015\nGuardian: Avery Testerman DOB: 03/14/1981"
    ]
    assert _mine(_run(home, tmp_path, PAPER, child)) == []


def test_with_the_clients_unread_a_labelled_page_is_never_passed(home, tmp_path, pages) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).unlink()
    data = b"%PDF invented no clients"
    pages[data] = [MINE]
    assert _mine(_run(home, tmp_path, PAPER, data)) == [("client_identity_unread", None)]


def test_a_pdf_that_does_not_open_is_refused(home, tmp_path, pages) -> None:
    assert _mine(_run(home, tmp_path, PAPER, b"%PDF invented broken")) == [("pdf_does_not_open", None)]


# ---- the patient of record -------------------------------------------------------------------------------------
def test_a_decedents_records_are_filed_once_the_lead_names_them_and_the_reply_says_whose(home, tmp_path, pages) -> None:
    decedent = visit("Rowan Quillfeather", "02/09/1950")
    data = b"%PDF invented decedent"
    pages[data] = [COVER, decedent, REST]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [
        ("follows_other_persons_page", 3),
        ("other_persons_page", 2),
    ]
    why = "the decedent, whose estate the client represents"
    por = {"name": "Rowan Quillfeather", "why": why}
    said = "Attached are Rowan Quillfeather's records, Exhibit A.pdf."
    got = _run(home, tmp_path, "Exhibit A.pdf", data, message=said, patient_of_record=por)
    noted = lead_says.said({"code": "patient_of_record", "file": "Exhibit A.pdf", "claim": why})
    assert _mine(got) == [] and noted in got["notes"]
    unsaid = _run(home, tmp_path, "Exhibit A.pdf", data, message="Attached is Exhibit A.pdf.", patient_of_record=por)
    assert _mine(unsaid) == [("patient_of_record_not_in_reply", None)]
    part = _run(home, tmp_path, "Exhibit A.pdf", data, message=said, patient_of_record={**por, "name": "Rowan Quill"})
    assert ("other_persons_page", 2) in _mine(part)  # whole words: part of a name is not the name
    bare = _run(home, tmp_path, "Exhibit A.pdf", data, message=said, patient_of_record={"name": "Rowan Quillfeather"})
    assert ("patient_of_record_needs_a_full_name_and_why", None) in _mine(bare)


# ---- a page no one read ----------------------------------------------------------------------------------------
def _save(home: Path, pdf: Path, page: int, reading: str) -> str:
    note = home / "reading.txt"
    note.write_text(reading)
    return row_tools.save(home, str(pdf), str(page), note)  # the verb ``row_tools save <row> <pdf> <page> <reading>``


def test_an_image_only_exhibit_is_refused_until_its_pages_are_read_and_then_by_whose_they_are(
    home, tmp_path, pages
) -> None:
    """A hand-built exhibit of scans of another patient's chart. FALSIFIER (d1bb23057): with no text and no reading
    its pages were never read, so it was filed."""
    data = b"%PDF invented image-only exhibit"
    pages[data] = ["", "", ""]
    got = _run(home, tmp_path, "Exhibit B.pdf", data)
    assert _mine(got) == [("page_not_read", 1), ("page_not_read", 2), ("page_not_read", 3)]
    pdf = tmp_path / "worker" / "Exhibit B.pdf"
    for n, text in ((1, COVER), (2, THEIRS), (3, REST)):
        assert _save(home, pdf, n, text) == "saved 1"
    assert _mine(_run(home, tmp_path, "Exhibit B.pdf", data)) == [
        ("follows_other_persons_page", 3),
        ("other_persons_page", 2),
    ]


def test_a_photograph_page_passes_with_a_one_line_reading(home, tmp_path, pages) -> None:
    data = b"%PDF invented photo page"
    pages[data] = [COVER, ""]
    assert _mine(_run(home, tmp_path, "Exhibit D.pdf", data)) == [("page_not_read", 2)]
    assert (
        _save(home, tmp_path / "worker" / "Exhibit D.pdf", 2, "Photograph: the intersection, looking north.")
        == "saved 1"
    )
    assert _save(home, tmp_path / "worker" / "Exhibit D.pdf", 9, "No such page.") == "no_such_page"
    assert _mine(_run(home, tmp_path, "Exhibit D.pdf", data)) == []


# ---- a birth date that is not the client's, with no name on the page ------------------------------------------
LABELLED = "VALLEY CLINIC\nPatient Name: Avery Testerman\nDOB: 03/14/1981\nVisit note: neck pain."
FOLLOW_ON = "Continued: the patient reports improvement; plan reviewed."


def _dob_only(dob: str) -> str:
    return f"HARBOR IMAGING - REPORT\nDOB: {dob}\nFindings: no acute fracture."


def test_a_page_whose_birth_date_is_not_the_clients_is_refused_with_no_name_on_it(home, tmp_path, pages) -> None:
    """The client's birth date is learned from the file's own pages that name them. FALSIFIER (#4728's merge): a page
    with only another birth date, among the client's labelled pages, was filed."""
    data = b"%PDF invented dob-only"
    pages[data] = [LABELLED, LABELLED, _dob_only("07/22/1964"), LABELLED]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [("other_birth_date_page", 3)]


def test_a_page_carrying_the_clients_birth_date_is_not_refused(home, tmp_path, pages) -> None:
    data = b"%PDF invented dob-only, the client's"
    pages[data] = [LABELLED, _dob_only("03/14/1981"), FOLLOW_ON]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == []


def test_a_file_where_no_page_names_the_client_is_judged_by_the_clients_card(home, tmp_path, pages) -> None:
    """FALSIFIER (#4732's review): with the client's birth date learned only from the file, a file made only of
    another person's pages that print a birth date and no name was never judged."""
    data = b"%PDF invented no client named"
    pages[data] = [_dob_only("07/22/1964"), _dob_only("11/02/1958"), FOLLOW_ON]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [
        ("follows_other_persons_page", 3), ("other_birth_date_page", 1), ("other_birth_date_page", 2)]  # fmt: skip


def test_a_second_clients_birth_date_from_the_card_is_the_clients(home, tmp_path, pages) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(
        json.dumps([CLIENT, {"name": "Morgan Testerman", "birth_date": "1983-09-01", "other_names": []}])
    )
    data = b"%PDF invented second client"
    pages[data] = [LABELLED, "HARBOR IMAGING\nDOB: 09/01/1983\nFindings."]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == []


def test_a_two_digit_year_is_read_by_its_last_two_digits(home, tmp_path, pages) -> None:
    """A client born in 1928, printed "5/2/28" on a lab page: the client's (``person.born_match``)."""
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(
        json.dumps([{"name": "Avery Testerman", "birth_date": "1928-05-02", "other_names": []}])
    )
    data = b"%PDF invented two-digit year"
    pages[data] = ["CLINIC\nPatient Name: Avery Testerman\nDOB: 05/02/1928\nNote.", "LAB\nDOB: 5/2/28\nResults.", REST]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == []


def test_a_date_of_birth_with_a_dash_date_is_read_the_same_way(home, tmp_path, pages) -> None:
    """A variation the rule was not built from: "Date of Birth" and a dash date, against the client named
    "Last, First" in another clinic's format."""
    mine = "DESERT HOSPITAL\nPatient: TESTERMAN, AVERY\nDate of Birth: 3-14-1981\nAdmission note."
    theirs = "DESERT HOSPITAL\nDate of Birth: 7-22-1964\nDischarge summary."
    data = b"%PDF invented dash dates"
    pages[data] = [mine, theirs, mine]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [("other_birth_date_page", 2)]
    pages[data] = [mine, "DESERT HOSPITAL\nDate of Birth: 03-14-81\nDischarge summary.", mine]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == []  # the client's date, written another way


# ---- the pages that follow another person's ---------------------------------------------------------------------
def test_the_unnamed_pages_after_another_persons_page_are_flagged_up_to_the_clients_next(home, tmp_path, pages) -> None:
    """Client pages, a page with only another birth date, five pages naming no one, then client pages again.
    FALSIFIER (#4728's merge): none of the six was found."""
    data = b"%PDF invented follow-on"
    pages[data] = [LABELLED, LABELLED, _dob_only("07/22/1964"), *[FOLLOW_ON] * 5, LABELLED, FOLLOW_ON]
    got = _mine(_run(home, tmp_path, "Exhibit A.pdf", data))
    assert got == [("follows_other_persons_page", n) for n in range(4, 9)] + [("other_birth_date_page", 3)]


def test_an_unnamed_page_after_the_clients_page_is_not_flagged(home, tmp_path, pages) -> None:
    data = b"%PDF invented follow-on, the client's"
    pages[data] = [LABELLED, FOLLOW_ON, FOLLOW_ON, _dob_only("03/14/1981"), FOLLOW_ON]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == []


def test_a_saved_reading_naming_the_client_clears_its_own_page_only(home, tmp_path, pages) -> None:
    """FALSIFIER (#4732's review): a reading saved for one follow-on page ended the run, clearing the pages after it;
    a reading that names the client in passing must not vouch for the pages after it."""
    data = b"%PDF invented follow-on, read"
    pages[data] = [LABELLED, _dob_only("07/22/1964"), FOLLOW_ON, FOLLOW_ON, FOLLOW_ON]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [
        *[("follows_other_persons_page", n) for n in (3, 4, 5)], ("other_birth_date_page", 2)]  # fmt: skip
    pdf = tmp_path / "worker" / "Exhibit A.pdf"
    assert _save(home, pdf, 3, "Not Avery Testerman's page: the 1964 patient's report continues.") == "saved 1"
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [
        ("follows_other_persons_page", 4), ("follows_other_persons_page", 5), ("other_birth_date_page", 2)]  # fmt: skip
    assert _save(home, pdf, 2, "Avery Testerman's imaging report.") == "saved 1"
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == []  # page 2 is the client's: no run starts there


def test_follow_on_pages_after_another_patients_labelled_page_end_only_at_the_clients_labelled_page(
    home, tmp_path, pages
) -> None:
    """A variation the rule was not built from: the other person named by a "Pt:" label, and a page naming someone
    code cannot place (not flagged itself, and not ending the run: only the client's labelled page does)."""
    data = b"%PDF invented follow-on, named"
    surname = "Patient: Riley Testerman\nTherapy note."
    pages[data] = [LABELLED, "CLINIC\nPt: Jordan Placeholder\nIntake.", FOLLOW_ON, surname, FOLLOW_ON, LABELLED, REST]
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [
        ("follows_other_persons_page", 3), ("follows_other_persons_page", 5), ("other_persons_page", 2)]  # fmt: skip
