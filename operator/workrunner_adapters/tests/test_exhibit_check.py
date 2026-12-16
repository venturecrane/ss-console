"""exhibit_check, result_check's stop on every PDF filed: another person's page is refused, a page whose person is
unclear is a finding for the lead, and a bills exhibit holds every bill of the listing or names it left out. The
PDF's page texts are stand-ins (this suite has no PDF library); the decisions are whose.py's. Every name, date and
id is invented.

FALSIFIER (the branch before this change): result_check filed a PDF holding another patient's pages, and a bills
exhibit missing a listed bill, with no finding."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import exhibit_check as xc, result_check, row_tools

MATTER = "matter-invented-77"
CLIENT = {"name": "Avery Testerman", "birth_date": "1981-03-14", "other_names": []}
TODAY = date(2026, 12, 16)


def visit(name: str, dob: str | None, n: int = 1) -> str:
    born = f"\nDOB: {dob}" if dob else ""
    return f"VALLEY CLINIC - OFFICE VISIT\nPatient: {name}{born}\nVisit note {n}: neck pain after a collision.\n"


MINE = visit("Avery Testerman", "03/14/1981")
THEIRS = visit("Jordan Placeholder", "07/22/1964")
COVER = "EXHIBIT A"
#: Any other PDF the lead files (not an exhibit or a production): its pages are still decided one by one.
ATTACHED = "Attachment 1.pdf"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "workrunner" / "owed-1"
    (h / row_tools.CASE_FILES).mkdir(parents=True)
    (h / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([CLIENT]))
    return h


def _texts(monkeypatch: pytest.MonkeyPatch, by_bytes: dict[bytes, list[str]]) -> None:
    monkeypatch.setattr(xc, "page_texts", lambda data: by_bytes.get(data))


def _pdf(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / "worker" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _run(home: Path, tmp_path: Path, name: str, data: bytes, **entry: Any) -> dict[str, Any]:
    path = _pdf(tmp_path, name, data)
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
    return sorted((f["code"], f.get("page") or f.get("bill")) for f in got[key])


def test_a_hand_built_exhibit_with_another_persons_pages_is_refused_page_by_page(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented records exhibit"
    # Page 3 names another patient; page 4 prints no name and continues page 3's report.
    _texts(
        monkeypatch,
        {data: [COVER, MINE, THEIRS, "Continued: plan of care reviewed.", visit("Avery Testerman", "03/14/1981", 2)]},
    )
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert got["ok"] is False
    assert (xc.NOT_BUILT, None) in _codes(got)  # an exhibit is the tool's
    assert ("other_persons_page", 3) in _codes(got)
    assert ("page_whose_unclear", 4) in _codes(got)  # the unnamed page after another person's: the lead settles it
    assert not {p for c, p in _codes(got) if p in (2, 5)}  # the client's own pages pass


def test_a_clean_filed_pdf_passes(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented clean exhibit"
    _texts(monkeypatch, {data: [MINE, visit("Avery Testerman", "03/14/1981", 3)]})
    got = _run(home, tmp_path, ATTACHED, data)
    assert got["ok"] is True, got
    assert not [f for f in got["findings"]]


@pytest.mark.parametrize(
    ("page", "why"),
    [
        (visit("Riley Testerman", None), "name_unclear"),  # shares the client's surname, no birth date
        (visit("Casey Fernwood", "03/14/1981"), "name_unclear"),  # the client's birth date beside another name
    ],
)
def test_a_page_whose_person_is_unclear_is_a_finding_and_the_lead_settles_it(
    home, tmp_path, monkeypatch, page, why
) -> None:
    """Variations the fix was not built from: the planted page names no other surname, or carries the client's own
    birth date. Neither is the client's by whose.py's rules, and neither is refused as another person's: the lead
    opens it, then leaves it out or lists it as the client's."""
    data = b"%PDF invented " + why.encode() + page.encode()
    _texts(monkeypatch, {data: [MINE, page, MINE]})
    got = _run(home, tmp_path, ATTACHED, data)
    assert got["ok"] is False
    (f,) = got["findings"]
    assert (f["code"], f["page"], f["class"]) == ("page_whose_unclear", 2, why)
    settled = _run(home, tmp_path, ATTACHED, data, client_pages=[2])
    assert settled["ok"] is True and ("page_settled_by_lead", 2) in _codes(settled, "notes")


def test_another_person_who_shares_the_surname_is_refused_by_the_birth_date(home, tmp_path, monkeypatch) -> None:
    """A variation: a relative of the client's surname, with their own birth date, is another person's page."""
    data = b"%PDF invented relative"
    _texts(monkeypatch, {data: [MINE, visit("Riley Testerman", "11/02/1958")]})
    got = _run(home, tmp_path, ATTACHED, data, client_pages=[2])
    assert ("other_persons_page", 2) in _codes(got) and got["ok"] is False  # never settled by the lead's list


def test_the_client_known_by_another_name_is_the_clients(home, tmp_path, monkeypatch) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([{**CLIENT, "other_names": ["Avery Quell"]}]))
    data = b"%PDF invented maiden name"
    _texts(monkeypatch, {data: [MINE, visit("Avery Quell", "03/14/1981")]})
    assert _run(home, tmp_path, ATTACHED, data)["ok"] is True


def test_with_the_clients_unread_a_page_naming_a_patient_is_never_passed(home, tmp_path, monkeypatch) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).unlink()
    data = b"%PDF invented no clients"
    _texts(monkeypatch, {data: [MINE, THEIRS]})
    got = _run(home, tmp_path, ATTACHED, data)
    assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["client_identity_unread"]


def test_on_a_joint_matter_the_exhibit_is_the_client_most_pages_are(home, tmp_path, monkeypatch) -> None:
    co = {"name": "Morgan Ellery", "birth_date": "1990-06-01", "other_names": []}
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([co, CLIENT]))
    data = b"%PDF invented joint"
    _texts(monkeypatch, {data: [MINE, MINE, visit("Morgan Ellery", "06/01/1990")]})
    got = _run(home, tmp_path, ATTACHED, data)
    (f,) = got["findings"]
    assert (f["code"], f["page"], f["class"]) == ("page_whose_unclear", 3, "co_client")


# ---- a bills exhibit ---------------------------------------------------------------------------------------
LISTING = [
    {"id": "f-b1", "name": "Valley Clinic Bill.pdf", "ext": ".pdf"},
    {"id": "f-b2", "name": "Harbor Imaging Itemized Bill.pdf", "ext": ".pdf"},
    {"id": "f-b3", "name": "Ridge Pharmacy Ledger.pdf", "ext": ".pdf"},
    {"id": "f-r1", "name": "Valley Clinic Records.pdf", "ext": ".pdf"},
]
BILL_PAGE = "VALLEY CLINIC - ITEMIZED STATEMENT\nPatient: Avery Testerman\nDOB: 03/14/1981\nOffice visit $210.00\n"


def _built(home: Path, data: bytes, held: list[str], gone: list[dict[str, str]] | None = None) -> None:
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(LISTING))
    out = home / xc.EXHIBITS / "B"
    out.mkdir(parents=True)
    docs = [{"id": i, "name": f"{i} bill.pdf", "pages": [1]} for i in held]
    record = {"kind": xc.BILLS, "letter": "B", "sha256": hashlib.sha256(data).hexdigest(), "documents": docs,
              "left_out_documents": gone or []}  # fmt: skip
    (out / xc.MANIFEST).write_text(json.dumps(record))


def test_a_bills_exhibit_missing_a_listed_bill_is_refused_and_passes_once_it_is_named_left_out(
    home, tmp_path, monkeypatch
) -> None:
    data = b"%PDF invented bills exhibit"
    _texts(monkeypatch, {data: [COVER, BILL_PAGE, BILL_PAGE]})
    _built(home, data, ["f-b1", "f-b2"])
    got = _run(home, tmp_path, "Exhibit B.pdf", data)
    assert _codes(got) == [("bill_not_in_exhibit", "f-b3")]  # a ledger is a bill by the lane's rule; records are not
    named = [{"file_id": "f-b3", "reason": "the firm produced it in its earlier response"}]
    assert _run(home, tmp_path, "Exhibit B.pdf", data, left_out=named)["ok"] is True
    unreasoned = [{"file_id": "f-b3", "reason": " "}]
    assert _codes(_run(home, tmp_path, "Exhibit B.pdf", data, left_out=unreasoned)) == [("bill_not_in_exhibit", "f-b3")]


def test_a_bill_only_by_its_folder_or_the_seats_own_pattern_is_required(home, tmp_path, monkeypatch) -> None:
    """FALSIFIER (the first version): the rule read the name alone, under the defaults, so a scan in the bills folder
    and a bill the firm's own pattern names were never required."""
    data = b"%PDF invented bills, folders"
    _texts(monkeypatch, {data: [COVER, BILL_PAGE, BILL_PAGE, BILL_PAGE]})
    _built(home, data, ["f-b1", "f-b2", "f-b3"])
    more = [{"id": "f-b4", "name": "Scan 0042.pdf", "ext": ".pdf", "folder": "Medical/Bills"},
            {"id": "f-b5", "name": "Valley Charges.pdf", "ext": ".pdf", "folder": ""}]  # fmt: skip
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(LISTING + more))
    (home / row_tools.CASE_FILES / xc.SCOPE).write_text(
        json.dumps({"patterns": {"billing": [r"\bBILL", r"\bLEDGER", r"\bCHARGES\b"]}})
    )
    got = _run(home, tmp_path, "Exhibit B.pdf", data)
    assert _codes(got) == [("bill_not_in_exhibit", "f-b4"), ("bill_not_in_exhibit", "f-b5")]


def test_a_bill_the_lead_dropped_needs_its_reason_and_a_duplicate_counts_as_held(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented bills, lead"
    _texts(monkeypatch, {data: [COVER, BILL_PAGE, BILL_PAGE]})
    _built(home, data, ["f-b1", "f-b2"], [{"id": "f-b3", "why": "by_lead"}])
    assert _codes(_run(home, tmp_path, "Exhibit B.pdf", data)) == [("bill_not_in_exhibit", "f-b3")]
    # f-b3 is the same bytes as a held bill, filed twice on the matter: it is held.
    files = home / row_tools.CASE_FILES / "files"
    files.mkdir(parents=True)
    (files / "f-b3 Ridge Pharmacy Ledger.pdf").write_bytes(b"one bill")
    record = json.loads((home / xc.EXHIBITS / "B" / xc.MANIFEST).read_text())
    record["documents"][0]["sha256"] = hashlib.sha256(b"one bill").hexdigest()
    (home / xc.EXHIBITS / "B" / xc.MANIFEST).write_text(json.dumps(record))
    assert _run(home, tmp_path, "Exhibit B.pdf", data)["ok"] is True


def test_a_bill_the_exhibit_code_left_out_is_named_by_its_class(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented bills, one left out by code"
    _texts(monkeypatch, {data: [COVER, BILL_PAGE, BILL_PAGE]})
    _built(home, data, ["f-b1", "f-b2"], [{"id": "f-b3", "why": "other"}])
    got = _run(home, tmp_path, "Exhibit B.pdf", data)
    assert got["ok"] is True and ("bill_left_out_by_code", "f-b3") in _codes(got, "notes")


def test_a_bills_exhibit_the_tool_did_not_build_is_refused(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented hand bills"
    _texts(monkeypatch, {data: [BILL_PAGE]})
    got = _run(home, tmp_path, "Exhibit B - Medical Bills.pdf", data)
    assert [f["code"] for f in got["findings"]] == [xc.NOT_BUILT]


def test_a_built_exhibits_scan_page_is_decided_by_its_saved_reading(home, tmp_path, monkeypatch) -> None:
    """A page with no text layer in a built exhibit is read from what the lead saved for its source page."""
    data = b"%PDF invented scans"
    _texts(monkeypatch, {data: [COVER, "", ""]})
    _built(home, data, [])
    record = json.loads((home / xc.EXHIBITS / "B" / xc.MANIFEST).read_text())
    record |= {"kind": xc.RECORDS, "documents": [{"id": "f-r1", "name": "f-r1 Records.pdf", "pages": [1, 2]}]}
    (home / xc.EXHIBITS / "B" / xc.MANIFEST).write_text(json.dumps(record))
    for n, text in ((1, MINE), (2, THEIRS)):
        (home / "pages" / "f-r1").mkdir(parents=True, exist_ok=True)
        (home / "pages" / "f-r1" / f"{n}.txt").write_text(f"=== Records.pdf | page {n} ===\n{text}")
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert _codes(got) == [("other_persons_page", 3)]


def test_a_pdf_that_names_no_one_is_filed_as_the_lead_made_it(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented response"
    _texts(monkeypatch, {data: ["RESPONSES TO REQUESTS FOR PRODUCTION", "Response to Request No. 1: see Exhibit A."]})
    (home / row_tools.CASE_FILES / xc.CLIENTS).unlink()
    assert _run(home, tmp_path, "Responses.pdf", data)["ok"] is True


# ---- an exhibit or production the tool did not build, and pages no one can read --------------------------------
@pytest.mark.parametrize(
    ("name", "pages"),
    [
        ("Exhibit C - Medical Records.pdf", ["Imaging findings: no fracture."]),
        ("Plaintiff Production 0001-0040.pdf", [MINE]),
        ("Documents Produced.pdf", [MINE]),
        ("Exhibit D - Photographs.pdf", ["Photograph 1: the intersection, looking north."]),
        ("Exhibit E.pdf", ["", ""]),  # all scans: nothing printed, still the tool's
        ("Exhibit F.pdf", [MINE, "", MINE]),  # a scan between the client's pages
    ],
)
def test_an_exhibit_or_production_the_tool_did_not_build_is_refused(home, tmp_path, monkeypatch, name, pages) -> None:
    """FALSIFIER (the first version of this check): only a bills one was refused, and an exhibit of scans, or one
    whose scans sit between the client's pages, passed."""
    data = b"%PDF invented hand " + name.encode()
    _texts(monkeypatch, {data: pages})
    got = _run(home, tmp_path, name, data, client_pages=[1, 2, 3])
    assert _codes(got)[0] == (xc.NOT_BUILT, None) and got["ok"] is False
    # The finding names the kind to build it as: a photograph or other exhibit is built as ``other``.
    kind = xc.RECORDS if "Medical" in name else xc.OTHER_KIND
    assert got["findings"][0]["class"] == kind


def test_a_built_other_exhibit_holding_another_persons_page_is_refused(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented other, with a foreign page"
    _texts(monkeypatch, {data: [COVER, "", THEIRS]})
    _built(home, data, [])
    record = json.loads((home / xc.EXHIBITS / "B" / xc.MANIFEST).read_text())
    record |= {"kind": xc.OTHER_KIND, "documents": [{"id": "f-p1", "name": "Photo.png", "pages": [1]},
                                                    {"id": "f-p3", "name": "Log.pdf", "pages": [1]}]}  # fmt: skip
    (home / xc.EXHIBITS / "B" / xc.MANIFEST).write_text(json.dumps(record))
    (home / "pages" / "f-p3").mkdir(parents=True)
    (home / "pages" / "f-p3" / "1.txt").write_text(f"=== Log.pdf | page 1 ===\n{THEIRS}")
    got = _run(home, tmp_path, "Exhibit D.pdf", data, client_pages=[2])
    assert _codes(got) == [("other_persons_page", 3)]


def test_the_responses_paper_is_not_an_exhibit(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented responses"
    _texts(monkeypatch, {data: ["Response to Request No. 4: see the photographs."]})
    assert _run(home, tmp_path, "Responses to Requests for Production.pdf", data)["ok"] is True


def test_a_page_that_names_no_one_after_the_clients_is_the_leads_in_a_hand_made_pdf(
    home, tmp_path, monkeypatch
) -> None:
    """The rest of another person's report with its header page cut names no one: in a PDF the tool did not build it
    is never the client's by the page before it.
    FALSIFIER (the first version): it inherited the client's page before it and passed."""
    data = b"%PDF invented header cut"
    _texts(monkeypatch, {data: [MINE, "Continued: impression, lumbar strain; plan reviewed."]})
    got = _run(home, tmp_path, ATTACHED, data)
    assert [(f["code"], f["page"], f["class"]) for f in got["findings"]] == [("page_whose_unclear", 2, "unnamed_page")]
    assert _run(home, tmp_path, ATTACHED, data, client_pages=[2])["ok"] is True


def test_a_built_exhibit_is_decided_over_its_whole_source_so_a_cut_header_still_names_the_report(
    home, tmp_path, monkeypatch
) -> None:
    """A source file of the client's visit and another person's three-page report; the exhibit keeps the visit and
    the report's two pages after its header. FALSIFIER (the first version): only the kept pages were decided, so the
    report's unnamed pages took the client's visit before them and passed."""
    rest = ["Continued: impression, lumbar strain.", "Continued: plan reviewed with the patient."]
    source = home / row_tools.CASE_FILES / "files" / "f-r3 Desert Hospital.pdf"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"%PDF invented whole source")
    data = b"%PDF invented built, header cut"
    _texts(monkeypatch, {data: [COVER, MINE, *rest], source.read_bytes(): [MINE, THEIRS, *rest]})
    _built(home, data, [])
    record = json.loads((home / xc.EXHIBITS / "B" / xc.MANIFEST).read_text())
    record |= {"kind": xc.RECORDS, "documents": [{"id": "f-r3", "name": "Desert Hospital.pdf", "pages": [1, 3, 4]}]}
    (home / xc.EXHIBITS / "B" / xc.MANIFEST).write_text(json.dumps(record))
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert got["ok"] is False and {p for _c, p in _codes(got)} == {3, 4}


# ---- what a page says of a relative, guarantor or guardian ----------------------------------------------------
def test_a_guarantor_on_the_patients_line_never_hides_the_patient(home, tmp_path, monkeypatch) -> None:
    """FALSIFIER (the first version): the whole line was skipped for its guarantor, so another patient's page read
    as naming no one and took the client's page before it."""
    page = "BILLING SUMMARY\nPatient: Jordan Placeholder DOB: 07/22/1964 Guarantor: Avery Testerman\n"
    data = b"%PDF invented guarantor"
    _texts(monkeypatch, {data: [MINE, page]})
    assert ("other_persons_page", 2) in _codes(_run(home, tmp_path, ATTACHED, data))


@pytest.mark.parametrize(
    "carer",
    [
        "Patient: Sky Testerman DOB: 05/05/2015 Guardian: Avery Testerman DOB: 03/14/1981",
        "Patient: Sky Testerman DOB: 05/05/2015\nResponsible Party: Avery Testerman DOB: 03/14/1981",
        "Patient: Sky Testerman DOB: 05/05/2015\nConservator: Avery Testerman DOB: 03/14/1981",
        "Patient: Sky Testerman DOB: 05/05/2015\nLegal Rep: Avery Testerman DOB: 03/14/1981",
    ],
)
def test_a_minor_clients_page_is_the_clients_beside_a_guardian_with_a_birth_date(
    home, tmp_path, monkeypatch, carer
) -> None:
    """FALSIFIER (the first version): the guardian's birth date, not the client's, made the minor's own page another
    patient's, and the lead could not clear it."""
    minor = {"name": "Sky Testerman", "birth_date": "2015-05-05", "other_names": []}
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([minor]))
    data = b"%PDF invented minor " + carer.encode()
    _texts(monkeypatch, {data: [f"PEDIATRIC CLINIC - VISIT\n{carer}\nWell child visit."] * 2})
    got = _run(home, tmp_path, ATTACHED, data)
    assert got["ok"] is True, got["findings"]


def test_a_clients_birth_date_in_no_known_format_is_no_birth_date(home, tmp_path, monkeypatch) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([{**CLIENT, "birth_date": "March-ish 1981"}]))
    data = b"%PDF invented bad date"
    _texts(monkeypatch, {data: [MINE, THEIRS]})
    assert ("other_persons_page", 2) in _codes(_run(home, tmp_path, ATTACHED, data))


def test_a_scanned_page_with_no_saved_reading_is_the_leads_to_open_and_list(home, tmp_path, monkeypatch) -> None:
    """Some pages are scans: each is a finding until the lead opens it and lists it, even though no page with text
    names anyone (the check runs before that early pass)."""
    data = b"%PDF invented part scans"
    _texts(monkeypatch, {data: ["Visit summary: neck pain.", "", "Plan of care reviewed.", ""]})
    got = _run(home, tmp_path, ATTACHED, data)
    assert _codes(got) == [("page_unreadable", 2), ("page_unreadable", 4)]
    assert _run(home, tmp_path, ATTACHED, data, client_pages=[2])["findings"][0]["page"] == 4
    settled = _run(home, tmp_path, ATTACHED, data, client_pages=[2, 4])
    assert settled["ok"] is True and _codes(settled, "notes")[:2] == [
        ("page_settled_by_lead", 2),
        ("page_settled_by_lead", 4),
    ]


def test_a_pdf_code_cannot_open_is_a_finding(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented broken"
    _texts(monkeypatch, {})
    got = _run(home, tmp_path, ATTACHED, data)
    assert _codes(got) == [("pdf_pages_unread", None)] and got["ok"] is False
