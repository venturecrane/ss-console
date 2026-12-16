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

from packs.law_ca import wordxml
from workrunner_adapters import exhibit_check as xc, result_check, row_tools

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
        "envelope": {"lane": "drafting"},
    }
    result_check.run(home, row, result)
    return json.loads((home / result_check.CHECK_JSON).read_text())


def _mine(got: dict[str, Any]) -> list[tuple[str, Any]]:
    """This check's findings: the other checks of result_check are not this suite's."""
    codes = {"other_persons_page", "client_identity_unread", "pdf_does_not_open", "page_not_read"} | {
        c for f in got["findings"] for c in [f["code"]] if c.startswith("patient_of_record")
    }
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
    (home / "pages" / "f-s1").mkdir(parents=True)
    (home / "pages" / "f-s1" / "2.txt").write_text(f"=== {PAPER} | page 2 ===\n{THEIRS}")
    assert _mine(_run(home, tmp_path, PAPER, data)) == [("other_persons_page", 2)]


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
    data = b"%PDF invented other " + page.encode()
    pages[data] = [COVER, page, MINE]
    got = _run(home, tmp_path, "Exhibit C.pdf", data)
    assert _mine(got) == [] and not any(f["code"].startswith("exhibit") for f in got["findings"])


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
    assert _mine(_run(home, tmp_path, "Exhibit A.pdf", data)) == [("other_persons_page", 2)]
    why = "the decedent, whose estate the client represents"
    por = {"name": "Rowan Quillfeather", "why": why}
    said = "Attached are Rowan Quillfeather's records, Exhibit A.pdf."
    got = _run(home, tmp_path, "Exhibit A.pdf", data, message=said, patient_of_record=por)
    assert _mine(got) == [] and {"code": "patient_of_record", "file": "Exhibit A.pdf", "claim": why} in got["notes"]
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
    assert _mine(_run(home, tmp_path, "Exhibit B.pdf", data)) == [("other_persons_page", 2)]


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
