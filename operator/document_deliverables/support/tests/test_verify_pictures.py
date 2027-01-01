"""Which pages the independent read shows as pictures (verify_pictures.py), and how a picture is made.

Every file name, id, page text and value here is invented. The PDFs and the image are built here with the PDF
library the task runner carries; nothing is fetched and no model is called.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import verify_pictures as vp
from document_deliverables.support import result_verify as rv
from document_deliverables.support.result_check import prepared
from document_deliverables.support.result_cites import Saved

pymupdf = pytest.importorskip("pymupdf")  # the task runner's venv has it; runs in `runner half 1`

LEAD = "Invented Clinic, visit of March 4, 2025. Paid $4,210.00."


def pdf(pages: int = 1, *, rotate: int = 0, password: str = "") -> bytes:
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Invented typed page {n + 1} of an invented record, set in its own text layer.")
        page.set_rotation(rotate)
    if password:
        return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password + "o")
    return doc.tobytes()


def jpeg() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 90), False)
    pix.clear_with(190)
    return pix.tobytes("jpeg")


def fetched(home: Path, fid: str, name: str, data: bytes) -> Path:
    path = home / "case-files" / "files" / f"{fid} {name}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def lead_read(home: Path, fid: str, name: str, page: int, text: str = LEAD) -> None:
    """A page the lead read itself, as row_tools ``save`` writes it."""
    out = home / "pages" / fid / f"{page}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"=== {name} | page {page} | {vp.LEAD_MARK} ===\n{text}\n", encoding="utf-8")


def prepare(home: Path, name: str, texts: list[str], *, file_id: str, sha: str) -> None:
    (home / "prepared" / "text").mkdir(parents=True, exist_ok=True)
    body = "".join(f"=== {name} | page {n} ===\n{t}\n" for n, t in enumerate(texts, 1))
    (home / "prepared" / "text" / "f0.txt").write_text(body, encoding="utf-8")
    entry = {"name": name, "file_id": file_id, "sha256": sha, "pages": len(texts), "kind": "pdf",
             "read": list(range(1, len(texts) + 1)), "no_text": [], "text": "text/f0.txt", "walled": False}  # fmt: skip
    (home / "prepared" / "index.json").write_text(json.dumps({"matter": "m-1", "files": [entry], "pages_read": {}}))
    (home / "prepared" / "READY").touch()


def found(home: Path, places: list[tuple[str, int]], docs: vp.Renderer | None = None
          ) -> tuple[dict[str, vp.Picture], Any]:  # fmt: skip
    saved = Saved(home, prepared(home))
    pages, alias = rv.sources(home, saved)
    return vp.find(home, saved, pages, alias, places, docs or vp.Renderer())


@pytest.fixture
def home(tmp_path: Path) -> Path:
    out = tmp_path / "workrunner" / "row-3"
    out.mkdir(parents=True)
    return out


def test_a_page_whose_only_text_is_the_leads_own_reading_is_a_picture(home: Path) -> None:
    data = pdf(2)
    fetched(home, "fid-s", "Scan.pdf", data)
    lead_read(home, "fid-s", "Scan.pdf", 2)
    pictures, counts = found(home, [("fid-s", 2)])
    (pic,) = pictures.values()
    assert (pic.page, pic.kind, pic.sha, pic.at) == (2, "lead_only", hashlib.sha256(data).hexdigest(),
                                                     frozenset({("fid-s", 2)}))  # fmt: skip
    assert counts["lead_only"] == 1 and vp.is_token(next(iter(pictures)))
    shown = vp.shown(rv.sources(home, Saved(home, None))[0], pictures)
    assert vp.is_token(shown["fid-s"][1]) and LEAD not in json.dumps(shown)


def test_a_page_with_no_text_is_a_picture(home: Path) -> None:
    data = pdf(3)
    fetched(home, "id-0", "Bills.pdf", data)
    prepare(home, "Bills.pdf", ["Cover.", "", "Index."], file_id="id-0", sha=hashlib.sha256(data).hexdigest())
    pictures, counts = found(home, [("Bills.pdf", 2), ("Bills.pdf", 1)])
    assert [(p.kind, p.at) for p in pictures.values()] == [("blank", frozenset({("Bills.pdf", 2)}))]
    assert counts["blank"] == 1 and counts["lead_only"] == 0


def test_prepared_text_wins_so_the_page_is_no_picture(home: Path) -> None:
    data = pdf(1)
    fetched(home, "id-0", "Bills.pdf", data)
    prepare(home, "Bills.pdf", ["Prepared text of the page."], file_id="id-0", sha=hashlib.sha256(data).hexdigest())
    lead_read(home, "id-0", "Bills.pdf", 1)  # the lead's reading too, but the readers get prepare's
    pictures, counts = found(home, [("Bills.pdf", 1)])
    assert pictures == {} and sum(counts.values()) == 0


def test_a_filed_folder_is_never_a_picture(home: Path) -> None:
    out = home / "pages" / "filed-0123456789abcdef" / "1.txt"
    out.parent.mkdir(parents=True)
    out.write_text(f"=== Exhibit.pdf | page 1 | {vp.LEAD_MARK} ===\n{LEAD}\n")
    pictures, counts = found(home, [("filed-0123456789abcdef", 1)])
    assert pictures == {} and sum(counts.values()) == 0


def test_two_ids_of_one_file_with_one_set_of_bytes_is_a_picture_and_two_sets_none(home: Path) -> None:
    data = pdf(1)
    fetched(home, "id-0", "Bills.pdf", data)
    fetched(home, "Bills.pdf", "copy.pdf", data)  # the alias's other key globs the same bytes
    prepare(home, "Bills.pdf", [""], file_id="id-0", sha=hashlib.sha256(data).hexdigest())
    assert len(found(home, [("Bills.pdf", 1)])[0]) == 1
    fetched(home, "Bills.pdf", "copy.pdf", pdf(2))  # now the two disagree
    pictures, counts = found(home, [("Bills.pdf", 1)])
    assert pictures == {} and counts["no_source_file"] == 1


def test_bytes_that_disagree_with_prepares_index_are_no_picture(home: Path) -> None:
    fetched(home, "id-0", "Bills.pdf", pdf(1))
    prepare(home, "Bills.pdf", [""], file_id="id-0", sha="f" * 64)
    pictures, counts = found(home, [("Bills.pdf", 1)])
    assert pictures == {} and counts["no_source_file"] == 1


@pytest.mark.parametrize("case", ["missing", "encrypted", "past_end", "word", "empty", "corrupt"])
def test_a_page_no_picture_can_be_had_of_is_counted_and_noted(home: Path, case: str,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    page = 1
    if case == "encrypted":
        fetched(home, "fid-s", "Scan.pdf", pdf(1, password="invented"))
    elif case == "past_end":
        fetched(home, "fid-s", "Scan.pdf", pdf(1))
        page = 4
    elif case == "word":
        fetched(home, "fid-s", "Scan.pdf", b"PK\x03\x04 an invented Word file")
    elif case == "empty":
        fetched(home, "fid-s", "Scan.pdf", b"")
    elif case == "corrupt":
        fetched(home, "fid-s", "Scan.pdf", b"%PDF-1.7\n not a PDF after all")
    lead_read(home, "fid-s", "Scan.pdf", page)
    pictures, counts = found(home, [("fid-s", page)])
    assert pictures == {} and counts["lead_only"] == 1
    want = {"missing": "no_source_file", "word": "non_pdf", "empty": "non_pdf"}.get(case, "unrendered")
    assert counts[want] == 1
    assert vp.notes(counts) == [{"code": vp.NOT_SHOWN, "count": 1}]  # every page the readers could not be shown


@pytest.mark.parametrize("case", ["folder", "unreadable"])
def test_a_folder_or_an_unreadable_file_under_the_files_name_is_no_source_and_never_a_crash(home: Path,
                                                                                            case: str) -> None:  # fmt: skip
    import os

    lead_read(home, "fid-s", "Scan.pdf", 1)
    out = home / "case-files" / "files" / "fid-s Scan.pdf"
    if case == "folder":
        out.mkdir(parents=True)
    else:
        fetched(home, "fid-s", "Scan.pdf", pdf(1))
        os.chmod(out, 0)
    try:
        pictures, counts = found(home, [("fid-s", 1)])
    finally:
        os.chmod(out, 0o700)
    assert pictures == {} and counts["no_source_file"] == 1


def test_a_render_over_the_api_limit_is_no_picture(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tasks.stages.vision as vision  # pyright: ignore[reportMissingImports] - the task runner

    path = fetched(home, "fid-s", "Scan.pdf", pdf(1))
    monkeypatch.setattr(vision, "IMAGE_B64_LIMIT", 10)
    docs = vp.Renderer()
    assert docs.shows(path, 1) and docs.render(path, 1) is None
    docs.close()


def test_without_the_pdf_library_no_picture_is_made(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched(home, "fid-s", "Scan.pdf", pdf(1))
    lead_read(home, "fid-s", "Scan.pdf", 1)
    monkeypatch.setitem(sys.modules, "pymupdf", None)  # import pymupdf raises ImportError
    pictures, counts = found(home, [("fid-s", 1)])
    assert pictures == {} and counts["unrendered"] == 1 and vp.notes(counts)[0]["count"] == 1


def test_the_token_is_the_same_on_every_run_and_names_no_words(home: Path) -> None:
    fetched(home, "fid-s", "Scan.pdf", pdf(1))
    lead_read(home, "fid-s", "Scan.pdf", 1)
    first, second = found(home, [("fid-s", 1)])[0], found(home, [("fid-s", 1)])[0]
    assert list(first) == list(second) and "Scan" not in next(iter(first)) and "Clinic" not in next(iter(first))
    lead_read(home, "fid-s", "Scan.pdf", 1, text="The lead read it again, differently.")
    assert list(found(home, [("fid-s", 1)])[0]) == list(first)  # the lead's reading is not in the key


def test_a_300_page_scan_cited_on_many_pages_is_hashed_once_opened_once_and_drawn_only_when_read(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tasks.stages.vision as vision  # pyright: ignore[reportMissingImports] - the task runner
    import pymupdf  # pyright: ignore[reportMissingImports] - the task runner's venv has it

    fetched(home, "fid-s", "Big scan.pdf", pdf(300))
    for n in (3, 117, 217, 218):
        lead_read(home, "fid-s", "Big scan.pdf", n)
    hashed, opened, drawn = [], [], []
    real_digest, real_open, real_draw = hashlib.file_digest, pymupdf.open, vision.render_page
    monkeypatch.setattr(vp.hashlib, "file_digest", lambda *a: hashed.append(1) or real_digest(*a))
    monkeypatch.setattr(pymupdf, "open", lambda *a, **k: opened.append(1) or real_open(*a, **k))
    monkeypatch.setattr(vision, "render_page", lambda page, *a: drawn.append(1) or real_draw(page, *a))
    docs = vp.Renderer()
    pictures, _c = found(home, [("fid-s", n) for n in (3, 117, 217, 218)], docs)
    assert len(pictures) == 4 and hashed == [1] and opened == [1] and drawn == []  # nothing drawn at plan time
    assert all(vp.render(p, docs) for p in pictures.values())
    assert opened == [1] and len(drawn) == 4  # one open document for the whole read
    docs.close()
    assert docs.docs == {}


def test_a_rotated_page_renders(home: Path) -> None:
    fetched(home, "fid-s", "Turned.pdf", pdf(1, rotate=90))
    lead_read(home, "fid-s", "Turned.pdf", 1)
    (pic,) = found(home, [("fid-s", 1)])[0].values()
    assert vp.render(pic, vp.Renderer())


def test_a_one_page_jpeg_exhibit_with_a_lead_reading_is_a_picture(home: Path) -> None:
    """The variation the fix was not built from: a photograph, not a scanned PDF."""
    fetched(home, "fid-p", "Photo of receipt.jpg", jpeg())
    lead_read(home, "fid-p", "Photo of receipt.jpg", 1)
    (pic,) = found(home, [("fid-p", 1)])[0].values()
    assert pic.kind == "lead_only" and vp.render(pic, vp.Renderer()) and vp.filetype(pic.path) == "jpeg"


def test_saved_keeps_the_leads_header_in_the_body_and_files_it_under_the_folder_id(home: Path) -> None:
    """Pinned: result_cites' page header does not match the lead's, so the reading keeps its header line and is
    found by the folder's id only. verify_pictures relies on its own header, not on that mismatch."""
    lead_read(home, "fid-s", "Scan.pdf", 1)
    saved = Saved(home, None)
    assert set(saved.read) == {"fid-s"}
    assert saved.read["fid-s"][1].startswith(f"=== Scan.pdf | page 1 | {vp.LEAD_MARK} ===\n")
    assert vp.LEAD_HEAD.match(saved.read["fid-s"][1])


def test_row_tools_save_writes_the_mark_the_pictures_look_for(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from document_deliverables.support import row_home, row_tools

    fetched(home, "fid-s", "Scan.pdf", pdf(2))
    monkeypatch.setattr(row_home, "_page_count", lambda h, fid: 2)
    reading = home / "reading.txt"
    reading.write_text(LEAD)
    assert row_tools.save(home, "fid-s", "2", reading) == "saved 1"
    assert vp.LEAD_HEAD.match((home / "pages" / "fid-s" / "2.txt").read_text())


def test_every_render_waits_for_the_tasks_runners_one_render_lock(home: Path) -> None:
    import threading

    from tasks.stages.page_images import RENDER_LOCK  # pyright: ignore[reportMissingImports] - the task runner

    path = fetched(home, "fid-s", "Scan.pdf", pdf(1))
    docs, got = vp.Renderer(), []
    with RENDER_LOCK:
        worker = threading.Thread(target=lambda: got.append(docs.render(path, 1)))
        worker.start()
        worker.join(0.3)
        assert worker.is_alive() and got == []  # held off while another stage renders
    worker.join(10)
    assert got and got[0]
    docs.close()


# -- a thin text layer over a scan ------------------------------------------------------------------------------

HEADER = "Invented Records Desk fax 2025-03-04 page 1 of 1"
TYPED = "Invented Clinic visit note. The patient was seen on March 4, 2025 and paid $4,210.00 at the desk."


def scanned(header: str = HEADER, *, band: bool = True) -> bytes:
    """A page whose text layer is ``header`` alone over a scanned body (a dark area no word box covers)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 40), header, fontsize=9)
    if band:
        page.draw_rect(pymupdf.Rect(60, 120, 540, 700), color=(0, 0, 0), fill=(0.1, 0.1, 0.1))
    return doc.tobytes()


def _layer_of(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return doc[0].get_text()


def _thin_home(home: Path, data: bytes, text: str | None = None) -> None:
    fetched(home, "id-0", "Records.pdf", data)
    prepare(home, "Records.pdf", [_layer_of(data) if text is None else text], file_id="id-0",
            sha=hashlib.sha256(data).hexdigest())  # fmt: skip


def test_a_header_only_layer_over_a_scanned_body_is_a_thin_picture_carrying_its_layer(home: Path) -> None:
    data = scanned()
    _thin_home(home, data)
    pictures, counts = found(home, [("Records.pdf", 1)])
    ((key, pic),) = pictures.items()
    assert (pic.kind, counts["thin_layer"]) == ("thin", 1) and HEADER in pic.layer
    assert key.endswith(hashlib.sha256(pic.layer.encode()).hexdigest()[:16])  # the layer is in the cache key
    assert vp.notes(counts) == []


def test_a_fully_typed_page_is_no_picture_and_its_text_is_read_as_before(home: Path) -> None:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), TYPED, fontsize=9)
    data = doc.tobytes()
    _thin_home(home, data)
    pictures, counts = found(home, [("Records.pdf", 1)])
    assert pictures == {} and sum(counts.values()) == 0
    pages = rv.sources(home, Saved(home, prepared(home)))[0]
    assert vp.shown(pages, pictures) == pages  # the same page string: its cache keys are unchanged


def test_an_over_called_typed_page_keeps_its_whole_text_beside_its_picture(home: Path) -> None:
    from document_deliverables.support import verify_reader as vr

    _thin_home(home, scanned(TYPED))  # a typed page under a dark band: the ink rule calls it a scan
    ((_key, pic),) = found(home, [("Records.pdf", 1)])[0].items()
    assert pic.kind == "thin" and "paid $4,210.00 at the desk" in pic.layer
    text = vr.content("token", ["A statement."], [""], "iVBORw0K", pic.layer)[1]["text"]
    assert "PRINTED TEXT LAYER" in text and "paid $4,210.00 at the desk" in text


def test_a_longer_saved_text_is_a_transcription_and_stays_text(home: Path) -> None:
    _thin_home(home, scanned(), text=HEADER + "\n" + TYPED * 4)
    assert found(home, [("Records.pdf", 1)])[0] == {}


def test_a_layer_that_cannot_be_measured_is_read_as_text_with_the_note(home: Path,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support import chron_records

    _thin_home(home, scanned())
    monkeypatch.setattr(chron_records, "page_ink", lambda page: 1 / 0)
    pictures, counts = found(home, [("Records.pdf", 1)])
    assert pictures == {} and counts["unrendered"] == 1
    assert vp.notes(counts) == [{"code": vp.NOT_SHOWN, "count": 1}]


def test_the_layer_is_measured_once_a_page_and_nothing_is_drawn_while_planning(home: Path,
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    import tasks.stages.vision as vision  # pyright: ignore[reportMissingImports] - the task runner

    from document_deliverables.support import chron_records

    _thin_home(home, scanned())
    measured, opened = [], []
    real_ink, real_open = chron_records.page_ink, pymupdf.open
    monkeypatch.setattr(chron_records, "page_ink", lambda page: measured.append(1) or real_ink(page))
    monkeypatch.setattr(pymupdf, "open", lambda *a, **k: opened.append(1) or real_open(*a, **k))
    monkeypatch.setattr(vision, "render_page", lambda *a: 1 / 0)
    docs = vp.Renderer()
    first = found(home, [("Records.pdf", 1)], docs)[0]
    assert found(home, [("Records.pdf", 1)], docs)[0] == first and len(first) == 1
    assert measured == [1] and opened == [1]
    docs.close()
