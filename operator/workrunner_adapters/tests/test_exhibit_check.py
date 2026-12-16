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
    assert ("other_persons_page", 3) in _codes(got)
    assert ("page_whose_unclear", 4) in _codes(got)  # the unnamed page after another person's: the lead settles it
    assert not {p for c, p in _codes(got) if p in (2, 5)}  # the client's own pages pass


def test_a_clean_exhibit_passes(home, tmp_path, monkeypatch) -> None:
    data = b"%PDF invented clean exhibit"
    _texts(monkeypatch, {data: [COVER, MINE, "Page 2 of the same visit.", visit("Avery Testerman", "03/14/1981", 3)]})
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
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
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert got["ok"] is False
    (f,) = got["findings"]
    assert (f["code"], f["page"], f["class"]) == ("page_whose_unclear", 2, why)
    settled = _run(home, tmp_path, "Exhibit A.pdf", data, client_pages=[2])
    assert settled["ok"] is True and ("page_settled_by_lead", 2) in _codes(settled, "notes")


def test_another_person_who_shares_the_surname_is_refused_by_the_birth_date(home, tmp_path, monkeypatch) -> None:
    """A variation: a relative of the client's surname, with their own birth date, is another person's page."""
    data = b"%PDF invented relative"
    _texts(monkeypatch, {data: [MINE, visit("Riley Testerman", "11/02/1958")]})
    got = _run(home, tmp_path, "Records Exhibit.pdf", data, client_pages=[2])
    assert ("other_persons_page", 2) in _codes(got) and got["ok"] is False  # never settled by the lead's list


def test_the_client_known_by_another_name_is_the_clients(home, tmp_path, monkeypatch) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([{**CLIENT, "other_names": ["Avery Quell"]}]))
    data = b"%PDF invented maiden name"
    _texts(monkeypatch, {data: [MINE, visit("Avery Quell", "03/14/1981")]})
    assert _run(home, tmp_path, "Exhibit A.pdf", data)["ok"] is True


def test_with_the_clients_unread_a_page_naming_a_patient_is_never_passed(home, tmp_path, monkeypatch) -> None:
    (home / row_tools.CASE_FILES / xc.CLIENTS).unlink()
    data = b"%PDF invented no clients"
    _texts(monkeypatch, {data: [MINE, THEIRS]})
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
    assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["client_identity_unread"]


def test_on_a_joint_matter_the_exhibit_is_the_client_most_pages_are(home, tmp_path, monkeypatch) -> None:
    co = {"name": "Morgan Ellery", "birth_date": "1990-06-01", "other_names": []}
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([co, CLIENT]))
    data = b"%PDF invented joint"
    _texts(monkeypatch, {data: [MINE, MINE, visit("Morgan Ellery", "06/01/1990")]})
    got = _run(home, tmp_path, "Exhibit A.pdf", data)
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
    assert [f["code"] for f in got["findings"]] == ["bills_exhibit_not_built_by_row_tools_exhibit"]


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
