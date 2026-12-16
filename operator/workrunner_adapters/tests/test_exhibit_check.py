"""exhibit_check, result_check's stop on every PDF filed. Code refuses only what it is sure of: an exhibit or production
the tool did not build, a source changed since it was built, and a page whose patient label names another person.
Every other doubt (a name or birth date with no patient label, a shared surname, an unnamed page in an exhibit, a
page no one can read) is a finding the lead settles in ``client_pages``. The PDF's page texts are stand-ins (this
suite has no PDF library); the decisions are whose.py's. Every name, date and id is invented.

FALSIFIER (the branch before this change): result_check filed a PDF holding another patient's pages, and a bills
exhibit missing a listed bill, with no finding."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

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
#: A paper the lead or the lane wrote (no exhibit, no production): only its labelled pages are read.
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


def _run(home: Path, tmp_path: Path, name: str, data: bytes, **entry: Any) -> dict[str, Any]:
    path = tmp_path / "worker" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    result = {"form": "new_document", "files": [{"path": str(path), "name": name, **entry}]}
    row = {
        "id": "owed-1",
        "matter_id": MATTER,
        "document_class": "discovery_response",
        "envelope": {"lane": "drafting"},
    }
    result_check.run(home, row, result)
    return json.loads((home / result_check.CHECK_JSON).read_text())


def _codes(got: dict[str, Any], key: str = "findings") -> list[tuple[str, Any]]:
    return sorted((f["code"], f.get("page") or f.get("bill") or f.get("part")) for f in got[key])


def _manifest(home: Path, pages: dict[bytes, list[str]], data: bytes, kind: str, docs: list[tuple[str, list[int], list[str]]],
              letter: str = "A", gone: list[dict[str, str]] | None = None) -> dict[str, Any]:  # fmt: skip
    """What ``row_tools exhibit`` writes: each source fetched, its sha256 and its pages, and the PDF's own pages."""
    out = home / xc.EXHIBITS / letter
    out.mkdir(parents=True, exist_ok=True)
    listed = []
    for fid, kept, whole in docs:
        src = home / row_tools.CASE_FILES / "files" / f"{fid} source.pdf"
        src.write_bytes(b"%PDF invented source " + fid.encode())
        pages[src.read_bytes()] = whole
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        listed.append({"id": fid, "name": "source.pdf", "pages": kept, "sha256": sha, "source": str(src)})
    record = {"kind": kind, "letter": letter, "sha256": hashlib.sha256(data).hexdigest(), "documents": listed,
              "left_out_documents": gone or []}  # fmt: skip
    (out / xc.MANIFEST).write_text(json.dumps(record))
    return record


# ---- rule 1: refused only on a page whose patient label is sure to be another person's ----------------------------
def test_a_hand_built_exhibit_with_another_persons_page_is_refused(home, tmp_path, pages) -> None:
    data = b"%PDF invented hand records"
    pages[data] = [COVER, MINE, THEIRS, REST, MINE]
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert got["ok"] is False
    assert (xc.NOT_BUILT, None) in _codes(got) and ("other_persons_page", 3) in _codes(got)
    assert ("page_whose_unclear", 4) in _codes(got)  # the unnamed page after it: the lead's
    assert not {p for _c, p in _codes(got) if p in (2, 5)}


def test_a_paper_with_another_persons_labelled_page_is_refused_and_the_lead_cannot_clear_it(
    home, tmp_path, pages
) -> None:
    data = b"%PDF invented summary"
    pages[data] = [MINE, THEIRS]
    got = _run(home, tmp_path, PAPER, data, client_pages=[2])
    assert _codes(got) == [("other_persons_page", 2)]


@pytest.mark.parametrize(
    "page",
    [
        "TRAFFIC COLLISION REPORT\nDriver 2: Jordan Placeholder\nDOB: 07/22/1964\nVehicle 2 northbound.",
        "DECLARATIONS PAGE\nNamed driver: Jordan Placeholder\nDate of Birth: 07/22/1964\nPolicy period 2025-2026.",
        "WITNESS STATEMENT\nWitness: Jordan Placeholder\nDOB: 07/22/1964\nI saw the red car turn left.",
    ],
)
def test_a_foreign_name_or_birth_date_with_no_patient_label_is_the_leads_to_settle(home, tmp_path, pages, page) -> None:
    """A police report, a declarations page, a witness: another person named without a patient label is no sure
    sign. FALSIFIER (979c86394): refused as another patient's page, and the lead could not clear it."""
    data = b"%PDF invented built other " + page.encode()
    pages[data] = [COVER, page]
    _manifest(home, pages, data, xc.OTHER_KIND, [("f-o1", [1], [page])])
    got = _run(home, tmp_path, "Exhibit C.pdf", data)
    assert [(f["code"], f["page"]) for f in got["findings"]] == [("page_whose_unclear", 2)]
    assert _run(home, tmp_path, "Exhibit C.pdf", data, client_pages=[2])["ok"] is True


@pytest.mark.parametrize(
    ("page", "refused"),
    [
        (visit("Riley Testerman", "11/02/1958"), True),  # a relative: the surname, and a birth date not the client's
        (visit("Riley Testerman", None), False),  # the surname alone: unclear
        (visit("Casey Fernwood", "03/14/1981"), False),  # the client's birth date under another name: unclear
        (visit("Casey Fernwood", None), True),  # another full name under the label
    ],
)
def test_who_the_patient_label_names_decides_a_refusal(home, tmp_path, pages, page, refused) -> None:
    data = b"%PDF invented label " + page.encode()
    pages[data] = [MINE, page]
    got = _run(home, tmp_path, PAPER, data, client_pages=[2])
    assert (("other_persons_page", 2) in _codes(got)) is refused
    assert got["ok"] is not refused


def test_the_client_known_by_another_name_is_the_clients(home, tmp_path, pages) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([{**CLIENT, "other_names": ["Avery Quell"]}]))
    data = b"%PDF invented maiden name"
    pages[data] = [MINE, visit("Avery Quell", "03/14/1981")]
    assert _run(home, tmp_path, PAPER, data)["ok"] is True


def test_with_the_clients_unread_a_labelled_page_is_never_passed(home, tmp_path, pages) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).unlink()
    data = b"%PDF invented no clients"
    pages[data] = [MINE, THEIRS]
    got = _run(home, tmp_path, PAPER, data)
    assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["client_identity_unread"]


def test_on_a_joint_matter_a_co_clients_page_is_the_leads(home, tmp_path, pages) -> None:
    co = {"name": "Morgan Ellery", "birth_date": "1990-06-01", "other_names": []}
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([co, CLIENT]))
    data = b"%PDF invented joint"
    pages[data] = [MINE, MINE, visit("Morgan Ellery", "06/01/1990")]
    (f,) = _run(home, tmp_path, PAPER, data)["findings"]
    assert (f["code"], f["page"], f["class"]) == ("page_whose_unclear", 3, "co_client")


# ---- what a page says of a relative, guarantor or guardian ----------------------------------------------------
def test_a_guarantor_on_the_patients_line_never_hides_the_patient(home, tmp_path, pages) -> None:
    page = "BILLING SUMMARY\nPatient: Jordan Placeholder DOB: 07/22/1964 Guarantor: Avery Testerman\n"
    data = b"%PDF invented guarantor"
    pages[data] = [MINE, page]
    assert ("other_persons_page", 2) in _codes(_run(home, tmp_path, PAPER, data))


@pytest.mark.parametrize(
    "carer",
    [
        "Patient: Sky Testerman DOB: 05/05/2015 Guardian: Avery Testerman DOB: 03/14/1981",
        "Patient: Sky Testerman DOB: 05/05/2015\nResponsible Party: Avery Testerman DOB: 03/14/1981",
        "Patient: Sky Testerman DOB: 05/05/2015\nConservator: Avery Testerman DOB: 03/14/1981",
        "Patient: Sky Testerman DOB: 05/05/2015\nLegal Rep: Avery Testerman DOB: 03/14/1981",
    ],
)
def test_a_minor_clients_page_is_the_clients_beside_a_guardian(home, tmp_path, pages, carer) -> None:
    minor = {"name": "Sky Testerman", "birth_date": "2015-05-05", "other_names": []}
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([minor]))
    data = b"%PDF invented minor " + carer.encode()
    pages[data] = [f"PEDIATRIC CLINIC - VISIT\n{carer}\nWell child visit."] * 2
    got = _run(home, tmp_path, PAPER, data)
    assert got["ok"] is True, got["findings"]


def test_a_clients_birth_date_in_no_known_format_is_no_birth_date(home, tmp_path, pages) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([{**CLIENT, "birth_date": "March-ish 1981"}]))
    data = b"%PDF invented bad date"
    pages[data] = [MINE, THEIRS]
    assert ("other_persons_page", 2) in _codes(_run(home, tmp_path, PAPER, data))


# ---- rule 2: the patient of record ---------------------------------------------------------------------------
def test_the_patient_of_record_the_lead_names_is_the_clients_and_its_why_is_recorded(home, tmp_path, pages) -> None:
    """A decedent's records in a wrongful-death matter: the card names the heir. FALSIFIER (979c86394): every page
    of the decedent was another person's, refused, and nothing the lead could set cleared it."""
    decedent = visit("Rowan Quillfeather", "02/09/1950")
    data = b"%PDF invented decedent"
    pages[data] = [COVER, decedent, REST]
    _manifest(home, pages, data, xc.RECORDS, [("f-d1", [1, 2], [decedent, REST])])
    assert ("other_persons_page", 2) in _codes(_run(home, tmp_path, "Exhibit A.pdf", data))
    why = "the decedent, whose estate the client represents"
    got = _run(home, tmp_path, "Exhibit A.pdf", data, patient_of_record={"name": "Rowan Quillfeather", "why": why})
    assert got["ok"] is True, got["findings"]
    assert {"code": "patient_of_record", "file": "Exhibit A.pdf", "claim": why} in got["notes"]
    other = _run(home, tmp_path, "Exhibit A.pdf", data, patient_of_record={"name": "Rowan Quill", "why": why})
    assert ("other_persons_page", 2) in _codes(other)  # whole words: a part of the name is not the name
    unexplained = _run(home, tmp_path, "Exhibit A.pdf", data, patient_of_record={"name": "Rowan Quillfeather"})
    assert "patient_of_record_needs_a_full_name_and_why" in {f["code"] for f in unexplained["findings"]}


# ---- rule 3: the unnamed-page and unreadable-page rules are an exhibit's --------------------------------------
@pytest.mark.parametrize("name", ["Medical Chronology.pdf", "Letter to Counsel.pdf", "Signed Verification.pdf"])
def test_a_paper_the_lead_wrote_gets_the_labelled_page_check_only(home, tmp_path, pages, name) -> None:
    """A chronology quoting the client's record, a letter, a scanned signature page. FALSIFIER (979c86394): the
    unnamed page and the scan were findings on every such paper."""
    data = b"%PDF invented paper " + name.encode()
    pages[data] = [MINE, REST, ""]
    assert _run(home, tmp_path, name, data)["ok"] is True


def test_an_exhibits_unread_and_unnamed_pages_are_the_leads(home, tmp_path, pages) -> None:
    data = b"%PDF invented exhibit pages"
    pages[data] = [COVER, MINE, "", REST]
    _manifest(home, pages, data, xc.OTHER_KIND, [("f-o2", [1, 2, 3], [MINE, "", REST])])
    got = _run(home, tmp_path, "Exhibit D.pdf", data)
    assert _codes(got) == [("page_unreadable", 3)]
    assert _run(home, tmp_path, "Exhibit D.pdf", data, client_pages=[3])["ok"] is True
    hand = b"%PDF invented hand exhibit pages"
    pages[hand] = [MINE, REST]
    assert ("page_whose_unclear", 2) in _codes(_run(home, tmp_path, "Exhibit E.pdf", hand))


def test_a_pdf_code_cannot_open_is_a_finding(home, tmp_path, pages) -> None:
    got = _run(home, tmp_path, PAPER, b"%PDF invented broken")
    assert _codes(got) == [("pdf_pages_unread", None)] and got["ok"] is False


# ---- rule 4 and 7: which PDFs are exhibits --------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "folder", "exhibit"),
    [
        ("Exhibit A.pdf", "", True),
        ("Exh. 3 - Response Letter.pdf", "", True),  # named an exhibit at its start: ahead of the paper words
        ("EX 12 Request for Records.pdf", "", True),
        ("Ex.4 Notice.pdf", "", True),
        ("Scene Photos.pdf", "Discovery/Exhibits", True),  # filed in an exhibits folder
        ("Plaintiff Production 0001-0040.pdf", "", True),
        ("Exam Notes.pdf", "", False),
        ("Expert Report.pdf", "", False),
        ("Responses to Requests for Production.pdf", "", False),
        ("Exhibit List.pdf", "", False),
        ("List of Exhibits.pdf", "Exhibits", False),
    ],
)
def test_which_pdfs_are_exhibits(name, folder, exhibit) -> None:
    """FALSIFIER (979c86394): "Exh. 3 - Response Letter" and a file in an exhibits folder were papers, so a hand-made
    one was filed; an exhibit list was an exhibit."""
    assert xc.is_exhibit(name, {"folder_name": folder}) is exhibit


def test_an_unbuilt_exhibit_in_an_exhibits_folder_is_refused(home, tmp_path, pages) -> None:
    data = b"%PDF invented photos in folder"
    pages[data] = ["Photograph 1: the intersection."]
    got = _run(home, tmp_path, "Scene Photos.pdf", data, folder_name="Exhibits")
    f = got["findings"][0]
    assert (f["code"], f["file"], f["class"]) == (xc.NOT_BUILT, "Scene Photos.pdf", xc.OTHER_KIND)


@pytest.mark.parametrize(
    ("name", "texts", "kind"),
    [
        ("Exhibit C - Medical Records.pdf", ["Imaging findings: no fracture."], xc.RECORDS),
        ("Exhibit B - Medical Bills.pdf", ["Statement balance $210.00"], xc.BILLS),
        ("Exhibit D - Photographs.pdf", ["Photograph 1: the intersection."], xc.OTHER_KIND),
        ("Exhibit E.pdf", ["", ""], xc.OTHER_KIND),
    ],
)
def test_an_exhibit_the_tool_did_not_build_names_the_kind_to_build(home, tmp_path, pages, name, texts, kind) -> None:
    data = b"%PDF invented hand " + name.encode()
    pages[data] = texts
    got = _run(home, tmp_path, name, data, client_pages=[1, 2])
    f = got["findings"][0]
    assert (f["code"], f["file"], f["class"]) == (xc.NOT_BUILT, name, kind) and got["ok"] is False


# ---- rule 5: a manifest counts only while it still is what the tool built -------------------------------------
def test_a_built_exhibit_with_a_page_added_is_not_built(home, tmp_path, pages) -> None:
    """FALSIFIER (979c86394): the manifest was matched by the PDF's sha256 alone, never against its pages."""
    data = b"%PDF invented built then added"
    pages[data] = [COVER, MINE, THEIRS]
    _manifest(home, pages, data, xc.RECORDS, [("f-r1", [1], [MINE])])
    assert (xc.NOT_BUILT, None) in _codes(_run(home, tmp_path, "Exhibit A.pdf", data))


def test_a_built_exhibits_changed_or_missing_source_is_refused(home, tmp_path, pages) -> None:
    data = b"%PDF invented built, source changed"
    pages[data] = [COVER, MINE, MINE]
    record = _manifest(home, pages, data, xc.RECORDS, [("f-r1", [1], [MINE]), ("f-r2", [1], [MINE])])
    assert _run(home, tmp_path, "Exhibit A.pdf", data)["ok"] is True
    Path(record["documents"][0]["source"]).write_bytes(b"%PDF invented, edited since")
    Path(record["documents"][1]["source"]).unlink()
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert [(c, p) for c, p in _codes(got) if c == xc.SOURCE_CHANGED] == [
        (xc.SOURCE_CHANGED, "f-r1"),
        (xc.SOURCE_CHANGED, "f-r2"),
    ]


def test_a_built_exhibit_is_decided_over_its_whole_source_so_a_cut_header_still_names_the_report(
    home, tmp_path, pages
) -> None:
    """The exhibit keeps the client's visit and another person's report's pages after its header."""
    data = b"%PDF invented built, header cut"
    pages[data] = [COVER, MINE, REST, REST]
    _manifest(home, pages, data, xc.RECORDS, [("f-r3", [1, 3, 4], [MINE, THEIRS, REST, REST])])
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert got["ok"] is False and {p for _c, p in _codes(got)} == {3, 4}


def test_a_built_exhibits_scan_page_is_decided_by_its_saved_reading(home, tmp_path, pages) -> None:
    data = b"%PDF invented scans"
    pages[data] = [COVER, "", ""]
    _manifest(home, pages, data, xc.RECORDS, [("f-r1", [1, 2], ["", ""])])
    for n, text in ((1, MINE), (2, THEIRS)):
        (home / "pages" / "f-r1").mkdir(parents=True, exist_ok=True)
        (home / "pages" / "f-r1" / f"{n}.txt").write_text(f"=== source.pdf | page {n} ===\n{text}")
    assert _codes(_run(home, tmp_path, "Exhibit A.pdf", data)) == [("other_persons_page", 3)]


# ---- a bills exhibit ---------------------------------------------------------------------------------------
LISTING = [
    {"id": "f-b1", "name": "Valley Clinic Bill.pdf", "ext": ".pdf"},
    {"id": "f-b2", "name": "Harbor Imaging Itemized Bill.pdf", "ext": ".pdf"},
    {"id": "f-b3", "name": "Ridge Pharmacy Ledger.pdf", "ext": ".pdf"},
    {"id": "f-r1", "name": "Valley Clinic Records.pdf", "ext": ".pdf"},
]
BILL_PAGE = "VALLEY CLINIC - ITEMIZED STATEMENT\nPatient: Avery Testerman\nDOB: 03/14/1981\nOffice visit $210.00\n"


def _bills(home: Path, pages: dict[bytes, list[str]], data: bytes, held: list[str], gone: list[dict[str, str]] | None = None,
           listing: list[dict[str, Any]] | None = None) -> dict[str, Any]:  # fmt: skip
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(listing or LISTING))
    pages[data] = [COVER, *[BILL_PAGE] * len(held)]
    return _manifest(home, pages, data, xc.BILLS, [(i, [1], [BILL_PAGE]) for i in held], "B", gone)


def test_a_bills_exhibit_missing_a_listed_bill_is_refused_and_passes_once_it_is_named_left_out(
    home, tmp_path, pages
) -> None:
    data = b"%PDF invented bills exhibit"
    _bills(home, pages, data, ["f-b1", "f-b2"])
    assert _codes(_run(home, tmp_path, "Exhibit B.pdf", data)) == [("bill_not_in_exhibit", "f-b3")]
    named = [{"file_id": "f-b3", "reason": "the firm produced it in its earlier response"}]
    assert _run(home, tmp_path, "Exhibit B.pdf", data, left_out=named)["ok"] is True
    unreasoned = [{"file_id": "f-b3", "reason": " "}]
    assert _codes(_run(home, tmp_path, "Exhibit B.pdf", data, left_out=unreasoned)) == [("bill_not_in_exhibit", "f-b3")]


def test_a_bill_only_by_its_folder_or_the_seats_own_pattern_is_required(home, tmp_path, pages) -> None:
    data = b"%PDF invented bills, folders"
    more = [{"id": "f-b4", "name": "Scan 0042.pdf", "ext": ".pdf", "folder": "Medical/Bills"},
            {"id": "f-b5", "name": "Valley Charges.pdf", "ext": ".pdf", "folder": ""}]  # fmt: skip
    _bills(home, pages, data, ["f-b1", "f-b2", "f-b3"], listing=LISTING + more)
    (home / row_tools.CASE_FILES / xc.SCOPE).write_text(
        json.dumps({"patterns": {"billing": [r"\bBILL", r"\bLEDGER", r"\bCHARGES\b"]}})
    )
    got = _run(home, tmp_path, "Exhibit B.pdf", data)
    assert _codes(got) == [("bill_not_in_exhibit", "f-b4"), ("bill_not_in_exhibit", "f-b5")]


def test_a_bill_the_lead_dropped_needs_its_reason_and_a_duplicate_counts_as_held(home, tmp_path, pages) -> None:
    data = b"%PDF invented bills, lead"
    record = _bills(home, pages, data, ["f-b1", "f-b2"], [{"id": "f-b3", "why": "by_lead"}])
    assert _codes(_run(home, tmp_path, "Exhibit B.pdf", data)) == [("bill_not_in_exhibit", "f-b3")]
    same = Path(record["documents"][0]["source"]).read_bytes()  # f-b3 is the same bytes as a held bill
    (home / row_tools.CASE_FILES / "files" / "f-b3 Ridge Pharmacy Ledger.pdf").write_bytes(same)
    assert _run(home, tmp_path, "Exhibit B.pdf", data)["ok"] is True


def test_a_bill_the_exhibit_code_left_out_is_named_by_its_class(home, tmp_path, pages) -> None:
    data = b"%PDF invented bills, one left out by code"
    _bills(home, pages, data, ["f-b1", "f-b2"], [{"id": "f-b3", "why": "other"}])
    got = _run(home, tmp_path, "Exhibit B.pdf", data)
    assert got["ok"] is True and ("bill_left_out_by_code", "f-b3") in _codes(got, "notes")


@pytest.mark.parametrize(("name", "refused"), [("Exhibit List.pdf", False), ("List of Exhibits.pdf", False),
                                               ("Exh. 3 - Response Letter.pdf", True)])  # fmt: skip
def test_an_exhibit_list_is_a_paper_and_an_exhibit_named_at_its_start_is_an_exhibit(
    home, tmp_path, pages, name, refused
) -> None:
    """FALSIFIER (979c86394): the exhibit list was refused as an unbuilt exhibit, and "Exh. 3 - Response Letter" was
    filed by hand as a paper."""
    data = b"%PDF invented " + name.encode()
    pages[data] = ["Exhibit A: Valley Clinic records. Exhibit B: Valley Clinic bills."]
    assert _run(home, tmp_path, name, data)["ok"] is not refused
