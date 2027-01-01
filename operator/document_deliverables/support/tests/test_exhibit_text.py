"""exhibit_check's page reader: MuPDF first, pypdf when MuPDF is not installed or does not open the file, None for a
file neither opens; each filed file read once in a check run. Every name, date and id is invented.

FALSIFIER (a $0 rerun, 2026-12-16): the check read every page of every filed PDF with pypdf, page by page in
Python, and again for the number check; a long exhibit held a check for over 30 minutes. These PDFs are built here
by MuPDF, so the suite needs the tasks venv's readers and is skipped where they are not installed."""

from __future__ import annotations

import builtins
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import exhibit_check as xc, result_check, row_tools

pymupdf = pytest.importorskip("pymupdf")
pytest.importorskip("pypdf")

CLIENT = {"name": "Avery Testerman", "birth_date": "1981-03-14", "other_names": []}
TODAY = date(2026, 12, 16)


def _pdf(pages: list[list[tuple[Any, ...]]]) -> bytes:
    """A PDF whose pages set each piece of text at its own (x, y), as a form sets a label and its value apart, turned
    by a fourth value in degrees when one is given."""
    doc = pymupdf.open()
    for pieces in pages:
        page = doc.new_page()
        for x, y, text, *turn in pieces:
            page.insert_text((x, y), text, rotate=turn[0] if turn else 0)
    return doc.tobytes()


#: One line per label; a label and its value set as two pieces on one line; a blank page (a scan); another
#: person's page; a page whose guarantor's birth date sits beside a client label; a two-digit year; a page that names
#: no one after another person's page.
PAGES = [
    [
        (72, 72, "VALLEY CLINIC - OFFICE VISIT"),
        (72, 100, "Patient Name: Avery Testerman"),
        (72, 120, "DOB: 03/14/1981"),
    ],
    [(72, 100, "Patient Name:"), (220, 100, "Avery Testerman"), (72, 120, "DOB:"), (220, 120, "03/14/1981")],
    [],
    [(72, 100, "Patient Name:"), (220, 100, "Jordan Placeholder"), (72, 120, "DOB:"), (220, 120, "01/02/1980")],
    [(72, 90, "Continued: impression, lumbar strain; plan reviewed.")],
    [
        (72, 100, "Patient: Avery Testerman"),
        (72, 120, "Guarantor:"),
        (220, 120, "Pat Placeholder"),
        (340, 120, "DOB:"),
        (400, 120, "05/05/1950"),
    ],  # fmt: skip
    [(72, 100, "Pt: Avery Testerman"), (300, 100, "DOB: 3/14/81"), (72, 130, "Visit note: neck pain.")],
    [(72, 100, "HARBOR IMAGING - REPORT"), (72, 120, "DOB:"), (220, 120, "07/22/1964")],
]


def _turned(rot: int, rows: list[tuple[str, ...]]) -> list[tuple[Any, ...]]:
    """Rows of a form set turned 90 or 270 degrees: every row starts at the same y, so only the writing direction
    tells its lines apart."""
    out: list[tuple[Any, ...]] = []
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            at = (100 + 20 * i, 700 - 150 * j) if rot == 90 else (400 - 20 * i, 100 + 150 * j)
            out.append((*at, text, rot))
    return out


OTHER_ROWS = [
    ("HARBOR IMAGING  Visit Date: 01/02/2026",),
    ("Patient Name:", "Jordan Placeholder"),
    ("DOB: 01/02/1980",),
]
#: The guarantor's name and birth date beside a client label, turned: the guarantor's date is never the patient's.
GUARANTOR_ROWS = [("Patient: Avery Testerman",), ("Guarantor:", "Pat Placeholder", "DOB: 05/05/1950")]
TURNED = [_turned(90, OTHER_ROWS), _turned(270, OTHER_ROWS), _turned(90, GUARANTOR_ROWS), _turned(270, GUARANTOR_ROWS)]


def _decisions(texts: list[str]) -> list[dict[str, Any]]:
    born = CLIENT["birth_date"]
    return [{**xc.printed(t, born), "foreign": xc.foreign(t, [CLIENT], TODAY), "blank": not t.strip()} for t in texts]


def test_both_readers_give_the_same_decision_on_every_page() -> None:
    data = _pdf(PAGES)
    mu, py = xc._mupdf_texts(data), xc._pypdf_texts(data)
    assert mu is not None and py is not None and len(mu) == len(py) == len(PAGES)
    assert _decisions(mu) == _decisions(py)
    assert xc._theirs(mu, [], [CLIENT]) == xc._theirs(py, [], [CLIENT])
    assert xc.page_texts(data) == mu  # MuPDF is the reader when it opens the file


def test_a_turned_page_is_read_line_by_line_in_its_own_direction() -> None:
    """Pages turned 90 and 270 degrees, their rows starting at the same y. FALSIFIER (#4736's review): lines joined by
    their y alone ran a turned page into one line, the patient label mid-line, so another person's page passed."""
    data = _pdf(TURNED)
    mu, py = xc._mupdf_texts(data) or [], xc._pypdf_texts(data) or []
    assert [xc.foreign(t, [CLIENT], TODAY) for t in py] == [True, True, False, False]  # pypdf refuses both
    assert [xc.foreign(t, [CLIENT], TODAY) for t in mu] == [True, True, False, False]
    assert _decisions(mu) == _decisions(py)
    assert [xc.printed(t, CLIENT["birth_date"])["dates"] for t in mu[2:]] == [[], []]  # the guarantor's date


def test_a_page_that_is_only_an_image_reads_as_pypdf_reads_it() -> None:
    """A scan: one flate-compressed image and no text. Read with text-only flags, so no image is re-encoded."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 500), False)
    pix.clear_with(200)
    doc = pymupdf.open()
    doc.new_page().insert_image(pymupdf.Rect(36, 36, 576, 756), pixmap=pix)
    data = doc.tobytes(deflate=True)
    assert b"/FlateDecode" in data
    assert xc._mupdf_texts(data) == xc._pypdf_texts(data) == [""]


def test_a_label_and_its_value_set_apart_are_read_as_one_label() -> None:
    """ "Patient Name:" and "DOB:" with the value beside them, on their own lines, read as labels by MuPDF."""
    mu = xc._mupdf_texts(_pdf(PAGES)) or []
    assert xc.printed(mu[3], None) | {"dates": None} == {
        "patients": ["Jordan Placeholder"], "birth_date": "01/02/1980", "dates": None}  # fmt: skip
    assert xc.printed(mu[1], None)["patients"] == ["Avery Testerman"]
    assert xc.printed(mu[5], CLIENT["birth_date"])["dates"] == []  # the guarantor's date is not the patient's
    theirs, born, after = xc._theirs(mu, [], [CLIENT])
    assert (theirs, born, after) == ({4}, {8}, [5])


def test_without_mupdf_pypdf_reads_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _pdf(PAGES)
    real = builtins.__import__

    def no_mupdf(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "pymupdf":
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_mupdf)
    assert xc.page_texts(data) == xc._pypdf_texts(data)


def test_a_file_mupdf_does_not_open_falls_to_pypdf_and_one_neither_opens_is_none(monkeypatch) -> None:
    data = _pdf(PAGES)
    monkeypatch.setattr(pymupdf, "open", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("cannot open")))
    assert xc.page_texts(data) == xc._pypdf_texts(data)
    monkeypatch.undo()
    assert xc.page_texts(b"not a pdf at all, invented bytes") is None


def test_a_check_run_reads_each_filed_file_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The identity check and the number check both read a filed PDF, and the same bytes filed twice: one read."""
    home = tmp_path / "workrunner" / "owed-1"
    (home / row_tools.CASE_FILES / "files").mkdir(parents=True)
    (home / row_tools.CASE_FILES / xc.CLIENTS).write_text(json.dumps([CLIENT]))
    data = _pdf(PAGES[:2])
    calls: list[int] = []
    real = xc.page_texts
    monkeypatch.setattr(xc, "page_texts", lambda d: calls.append(1) or real(d))
    files = []
    for name in ("Exhibit A.pdf", "Exhibit B.pdf"):
        path = tmp_path / "worker" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        files.append({"path": str(path), "name": name})
    row = {"id": "owed-1", "matter_id": "matter-invented-77", "document_class": "discovery_response",
           "envelope": {"work_kind": "drafting"}}  # fmt: skip
    result_check.run(home, row, {"form": "new_document", "files": files, "message": ""})
    got = json.loads((home / result_check.CHECK_JSON).read_text())
    assert len(calls) == 1
    assert not [f for f in got["findings"] if f["code"] in {"other_persons_page", "pdf_does_not_open"}]
