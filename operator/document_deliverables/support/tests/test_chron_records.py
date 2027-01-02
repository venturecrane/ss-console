"""The chronology's records doorway: the manifest the kind reads, the unread files, and pages cut and rendered.

Most tests use the stand-in tools (tests/chron_fakes.py); one runs the real poppler programs on a small
PDF made here, where the machine has them (the workspace image does, ops-machine/Dockerfile).
"""

from __future__ import annotations

import errno
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from document_deliverables.support import chron_pages, chron_records
from document_deliverables.seat.calls import seat_chron
from document_deliverables.support.tests.chron_fakes import MATTER, TEXT, FakeTools, fake_docx, fake_eml, fake_pdf


def _matter(tmp: Path) -> Path:
    folder = tmp / "matter"
    folder.mkdir()
    for fid, (name, data) in MATTER.items():
        (folder / f"{fid} {name}").write_bytes(data)
    (folder / "f3 Intake Letter.docx").write_bytes(fake_docx("Intake letter from the client."))
    (folder / "f4 Wound photo.JPG").write_bytes(b"\xff\xd8 photo")
    (folder / "f5 Old letter.doc").write_bytes(b"\xd0\xcf old word")
    (folder / "f6 Visit video.mp4").write_bytes(b"video")
    (folder / "_files not read.txt").write_text("the driver's own list")
    return folder


def _manifest(tmp: Path) -> dict:
    return json.loads((tmp / "records" / "manifest.json").read_text())


def test_every_page_has_its_text_or_is_marked_for_its_image_and_every_unread_file_has_its_code(tmp_path: Path) -> None:
    tools = FakeTools()
    pulled = [{"name": "Old Bill.pdf", "why": "refused"}]
    counts = chron_records.lay_out(_matter(tmp_path), tmp_path / "records", tools, pulled)
    by = {f["file"]: f for f in _manifest(tmp_path)["files"]}
    ortho = by["Ortho Notes.pdf"]
    assert ortho["file_id"] == "f1" and ortho["page_count"] == 3
    assert [p["has_text_layer"] for p in ortho["pages"]] == [True, True, False]
    assert (tmp_path / "records" / ortho["pages"][0]["text"]).read_text() == TEXT
    assert ortho["pages"][2] == {"page": 3, "has_text_layer": False, "text": None, "image": None}
    assert tools.rendered == []  # no picture is made up front: the kind asks for each one it needs
    photo = by["Wound photo.JPG"]
    assert photo["page_count"] == 1 and photo["pages"][0]["image"] and not photo["pages"][0]["has_text_layer"]
    assert "Intake Letter.docx" not in by  # a Word file is beside the records, never a file without pages
    unread = [(r["file"], r["why"]) for r in _manifest(tmp_path)["not_read"] if r["file"] != "Intake Letter.docx"]
    assert sorted(unread) == [
        ("Old Bill.pdf", "refused"),
        ("Old letter.doc", "word_format_not_read"),
        ("Visit video.mp4", "not_a_record_format"),
    ]  # the Word letter's own outcome is the Word reader tests' below
    counts.pop("not_read")
    assert counts == {"files": 3, "pages": 6, "image_pages": 2, "duplicates": 0, "attachments": 0}


def _word_matter(tmp: Path) -> Path:
    folder = tmp / "matter"
    folder.mkdir()
    return folder


def test_a_word_files_text_is_read_by_the_tasks_runners_one_word_reader(tmp_path: Path) -> None:
    docx = pytest.importorskip("docx", reason="the Word reader's library is the tasks venv's")
    folder = _word_matter(tmp_path)
    doc = docx.Document()
    doc.add_paragraph("Intake letter from the client.")
    doc.save(str(folder / "w1 Intake Letter.docx"))
    chron_records.lay_out(folder, tmp_path / "records", FakeTools())
    letter = next(d for d in _manifest(tmp_path)["documents"] if d["file"] == "Intake Letter.docx")
    assert (tmp_path / "records" / letter["text"]).read_text() == "Intake letter from the client."


@pytest.mark.parametrize("name", ["w1 Intake Letter.doc", "w1 Intake Letter", "w1 Intake Letter.rtf"])
def test_a_word_file_under_another_name_is_read_as_one(tmp_path: Path, name: str) -> None:
    docx = pytest.importorskip("docx", reason="the Word reader's library is the tasks venv's")
    folder = _word_matter(tmp_path)
    doc = docx.Document()
    doc.add_paragraph("Intake letter from the client.")
    doc.save(str(folder / name))
    chron_records.lay_out(folder, tmp_path / "records", FakeTools())
    (letter,) = _manifest(tmp_path)["documents"]
    assert (tmp_path / "records" / letter["text"]).read_text() == "Intake letter from the client."
    assert _manifest(tmp_path)["not_read"] == []


def test_without_the_word_reader_a_word_file_is_listed_unread_never_an_empty_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    monkeypatch.setitem(
        sys.modules, "document_deliverables.matter_file.papers.word", None
    )  # the task runner not on this path
    folder = _word_matter(tmp_path)
    (folder / "w1 Intake Letter.docx").write_bytes(fake_docx("Intake letter from the client."))
    chron_records.lay_out(folder, tmp_path / "records", FakeTools())
    manifest = _manifest(tmp_path)
    assert manifest["documents"] == []
    assert manifest["not_read"] == [{"file": "Intake Letter.docx", "file_id": "w1", "why": "word_reader_missing"}]


def test_a_saved_emails_records_are_laid_out_as_files_of_their_own_once_each(tmp_path: Path) -> None:
    folder = tmp_path / "matter"
    folder.mkdir()
    bill = fake_pdf(TEXT, TEXT)
    (folder / "e1 Records from clinic.eml").write_bytes(
        fake_eml(("Bill.pdf", bill), ("Scan.png", b"\x89PNG" + b"x" * 60_000), ("logo.png", b"\x89PNG tiny"))
    )
    (folder / "e2 Fwd Records.eml").write_bytes(fake_eml(("Bill again.pdf", bill)))
    (folder / "f1 Bill.pdf").write_bytes(fake_pdf(TEXT))
    counts = chron_records.lay_out(folder, tmp_path / "records", FakeTools())
    manifest = _manifest(tmp_path)
    by = {f["file_id"]: f for f in manifest["files"]}
    assert by["e1#1"]["parent_file_id"] == "e1" and by["e1#1"]["page_offset"] == 0
    assert by["e1#2"]["page_offset"] == 2 and by["e1#2"]["page_count"] == 1  # the scan follows the bill's pages
    assert by["e1#1"]["file"] == "Records from clinic - Bill.pdf"
    assert manifest["duplicates"] == [
        {"file": "Fwd Records - Bill again.pdf", "file_id": "e2#1", "duplicate_of": "e1#1"}
    ]
    assert manifest["skipped_attachments"] == {"skipped-tiny": 1}
    assert counts["attachments"] == 2 and counts["duplicates"] == 1
    page = chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "e1#1", 2, FakeTools())
    assert page.is_file()


def test_an_updates_own_earlier_delivery_is_its_own_list_never_files_not_read(tmp_path: Path) -> None:
    folder = _matter(tmp_path)
    (folder / "e1 Records.eml").write_bytes(fake_eml(("Bill.pdf", fake_pdf("bill " + TEXT))))
    chron_records.lay_out(folder, tmp_path / "records", FakeTools(), own={"f2"})
    manifest = _manifest(tmp_path)
    assert manifest["own_delivery"] == [{"file": "PT Records.pdf", "file_id": "f2"}]
    assert all(r["file_id"] != "f2" for r in manifest["not_read"] + manifest["files"])
    assert chron_records.expand_covered(tmp_path / "records", ["e1", "f1"]) == ["e1", "e1#1", "f1"]


def test_a_pdf_the_tools_cannot_read_is_listed_unread_and_the_rest_are_laid_out(tmp_path: Path) -> None:
    folder = _matter(tmp_path)
    (folder / "f9 Broken.pdf").write_bytes(b"not json at all")
    chron_records.lay_out(folder, tmp_path / "records", FakeTools())
    assert {"file": "Broken.pdf", "file_id": "f9", "why": "pdf_unreadable"} in _manifest(tmp_path)["not_read"]


def test_pages_are_cut_once_by_name_or_id_and_a_page_outside_the_file_is_refused(tmp_path: Path) -> None:
    tools = FakeTools()
    chron_records.lay_out(_matter(tmp_path), tmp_path / "records", tools)
    cut = chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "Ortho Notes.pdf", [1, 3], tools)
    assert json.loads(cut.read_bytes())["pages"] == [TEXT, ""]
    again = chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "f1", [1, 3], tools)
    assert again == cut
    for file, pages in (("Ortho Notes.pdf", [4]), ("Ortho Notes.pdf", []), ("Nobody.pdf", [1])):
        with pytest.raises(KeyError):
            chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", file, pages, tools)


def test_a_photo_is_a_one_page_pdf_made_once_and_a_second_page_of_it_is_refused(tmp_path: Path) -> None:
    tools, made = FakeTools(), []

    def photo(image: Path, dest: Path) -> None:
        made.append(image.name)
        dest.write_bytes(b"%PDF photo page")

    chron_records.lay_out(_matter(tmp_path), tmp_path / "records", tools)
    cut = chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "f4", [1], tools, photo)
    assert cut.read_bytes() == b"%PDF photo page" and cut.suffix == ".pdf"
    assert chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "Wound photo.JPG", [1], tools, photo) == cut
    assert made == ["f4 Wound photo.JPG"]  # made once, from the photo itself; the PDF tools never cut it
    with pytest.raises(KeyError):
        chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "f4", [2], tools, photo)


def test_a_real_photo_becomes_a_pdf_of_one_page(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    picture = tmp_path / "photo.png"
    pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 30), False).save(str(picture))
    chron_pages.photo_pdf(picture, tmp_path / "photo.pdf")
    with pymupdf.open(str(tmp_path / "photo.pdf")) as made:
        assert made.is_pdf and made.page_count == 1
    (tmp_path / "broken.jpg").write_bytes(b"not a picture")
    with pytest.raises(chron_records.ToolFailed):
        chron_pages.photo_pdf(tmp_path / "broken.jpg", tmp_path / "no.pdf")


def test_any_page_is_rendered_when_first_asked_for_and_once(tmp_path: Path) -> None:
    tools = FakeTools()
    chron_records.lay_out(_matter(tmp_path), tmp_path / "records", tools)
    for page in (1, 3, 1, 3):  # a page with a text layer and a scanned page, each asked for twice
        assert chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "f1", page, tools).is_file()
    assert tools.rendered == [("f1 Ortho Notes.pdf", 1), ("f1 Ortho Notes.pdf", 3)]  # each once, when asked
    photo = chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "f4", 1, tools)
    assert photo.parent.parent.name == "pages"
    with pytest.raises(KeyError):
        chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "f1", 4, tools)


class _FullDisk(FakeTools):
    """Tools whose writes find the volume full, as pdftoppm or a text write would."""

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    def page_texts(self, pdf: Path, count: int, work: Path) -> list[str]:
        raise OSError(errno.ENOSPC, "No space left on device")


def test_a_full_volume_is_never_a_file_listed_unread(tmp_path: Path) -> None:
    with pytest.raises(chron_records.NoSpace):
        chron_records.lay_out(_matter(tmp_path), tmp_path / "records", _FullDisk())
    assert not (tmp_path / "records" / "manifest.json").exists()  # no manifest that drops whole files


def test_a_page_picture_on_a_full_volume_stops_before_it_and_never_writes_half(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chron_records.lay_out(_matter(tmp_path), tmp_path / "records", FakeTools())
    with pytest.raises(chron_records.NoSpace):  # the write itself finds the volume full
        chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "f1", 3, _FullDisk())
    tools = FakeTools()
    monkeypatch.setattr(chron_records, "SPARE_BYTES", 1 << 62)  # the running check: past the spare, stop first
    with pytest.raises(chron_records.NoSpace):
        chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "f1", 1, tools)
    assert tools.rendered == [] and not list((tmp_path / "cuts").glob("page-*"))


def test_a_poppler_program_that_cannot_write_raises_no_space(monkeypatch: pytest.MonkeyPatch) -> None:
    def full(argv: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, 1, b"", b"Error: No space left on device")

    monkeypatch.setattr(chron_records.subprocess, "run", full)
    with pytest.raises(chron_records.NoSpace):
        chron_records.Poppler().render(Path("a.pdf"), 1, Path("p.jpg"))
    monkeypatch.setattr(
        chron_records.subprocess, "run", lambda argv, **_kw: subprocess.CompletedProcess(argv, 1, b"", b"Syntax Error")
    )
    with pytest.raises(chron_records.ToolFailed):  # any other failure is the file's: listed unread
        chron_records.Poppler().render(Path("a.pdf"), 1, Path("p.jpg"))


def test_two_files_of_one_name_are_listed_under_two_names(tmp_path: Path) -> None:
    folder = tmp_path / "matter"
    folder.mkdir()
    (folder / "a1 Records.pdf").write_bytes(fake_pdf(TEXT))
    (folder / "a2 Records.pdf").write_bytes(fake_pdf(TEXT + " another visit"))
    chron_records.lay_out(folder, tmp_path / "records", FakeTools())
    assert [f["file"] for f in _manifest(tmp_path)["files"]] == ["Records.pdf", "Records (2).pdf"]


def test_a_pdfs_text_is_split_into_pages_a_piece_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chron_records, "CHUNK", 7)  # pieces smaller than a page
    text = tmp_path / "t.txt"
    text.write_text("page one text\fpage two\f\fpage four")
    assert list(chron_records._split_pages(text)) == ["page one text", "page two", "", "page four"]


@pytest.mark.skipif(not all(shutil.which(t) for t in ("pdftotext", "pdftoppm", "pdfinfo", "pdfseparate", "pdfunite")),
                    reason="poppler is not installed here")  # fmt: skip
def test_the_real_tools_find_the_text_layer_render_a_scanned_page_and_cut_pages(tmp_path: Path) -> None:
    folder = tmp_path / "matter"
    folder.mkdir()
    (folder / "d1 Records.pdf").write_bytes(_pdf([TEXT, None, TEXT]))
    tools = chron_records.Poppler()
    counts = chron_records.lay_out(folder, tmp_path / "records", tools)
    manifest = json.loads((tmp_path / "records" / "manifest.json").read_text())
    pages = manifest["files"][0]["pages"]
    assert [p["has_text_layer"] for p in pages] == [True, False, True] and counts["image_pages"] == 1
    for n in (1, 2):  # a page with a text layer and a scanned page: each a grayscale JPEG when asked for
        image = chron_pages.page_image(tmp_path / "records", tmp_path / "cuts", "d1", n, tools)
        assert pages[n - 1]["image"] is None and image.suffix == ".jpg" and image.read_bytes()[:3] == b"\xff\xd8\xff"
    cut = chron_pages.cut_pages(tmp_path / "records", tmp_path / "cuts", "d1", [1, 3], tools)
    info = subprocess.run(["pdfinfo", str(cut)], capture_output=True, text=True, check=True).stdout  # noqa: S603 - fixed argv: pdfinfo on a file this test made; no shell
    assert re.search(r"^Pages:\s+2$", info, re.MULTILINE)


def _pdf(pages: list[str | None]) -> bytes:
    """A small PDF: a page of Helvetica text, or (None) a page with a filled box and no text layer."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    kids = []
    for text in pages:
        body = f"BT /F1 10 Tf 40 700 Td ({text}) Tj ET" if text else "0.5 g 40 400 300 200 re f"
        content = f"<< /Length {len(body)} >>\nstream\n{body}\nendstream"
        objs.append(content)
        n_content = len(objs)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {n_content} 0 R "
            "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>"
        )
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def test_the_seat_commands_have_one_home_and_name_the_work_runner_on_every_line() -> None:
    layout = {"TASKS_PYTHON": "/opt/tasks/.venv/bin/python"}
    head = ["/opt/tasks/.venv/bin/python", "-m", "tasks.medchron.workspace_task"]
    by = ["--by", "workrunner"]
    argv = seat_chron.chron_argv(layout, "progress", "J1", "batches_3_of_35_pages_420")
    assert argv == [*head, "progress", "J1", "batches_3_of_35_pages_420", *by]
    assert seat_chron.chron_argv(layout, "hold-allowance", "J1", "2000", "0", "2000") == [
        *head, "hold-allowance", "J1", "2000", "0", "2000", *by
    ]  # fmt: skip
    assert seat_chron.chron_argv(layout, "approved", "J1") == [*head, "approved", "J1", *by]
    with pytest.raises(ValueError):
        seat_chron.chron_argv(layout, "deliver", "J1")


class _Seat(seat_chron.ChronOps):
    layout = {"TASKS_PYTHON": "py"}
    slug = "firm"

    def __init__(self, codes: list[int], out: bytes = b'{"ok": true}\n') -> None:
        self.codes, self.out, self.sent = codes, out, []

    def _root(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        self.sent.append(argv)
        return subprocess.CompletedProcess(argv, self.codes.pop(0), self.out, b"")


def test_a_command_cut_short_is_sent_once_more_and_already_so_is_done() -> None:
    twice = _Seat([3, 0])
    assert twice.op_chron_progress("J1", "batches_1_of_2_pages_9") == {"ok": True}
    assert len(twice.sent) == 2 and twice.sent[0] == twice.sent[1]
    assert _Seat([4]).op_chron_take("J1") == {"ok": True}  # already so: nothing written, and not a failure
    assert _Seat([2]).op_chron_take("J1") == {"ok": False, "error": "take_refused"}
    end = _Seat([0])
    end.op_chron_end("J1", "no_records")
    assert end.sent[0][3:] == ["end", "J1", "could-not", "no_records", "--by", "workrunner"]


def test_a_marker_the_seat_would_refuse_is_never_sent_and_approved_reads_its_integer() -> None:
    seat = _Seat([])
    assert seat.op_chron_progress("J1", "batches_1_of_2-pages") == {"ok": False, "error": "progress_not_a_marker"}
    assert seat.sent == []
    assert _Seat([0], b"2305\n").op_chron_approved("J1") == {"ok": True, "approved_pages": 2305}


def test_the_facts_program_is_valid_python() -> None:
    compile(seat_chron.FACTS_SCRIPT, "facts", "exec")


@pytest.mark.parametrize(
    ("code", "stdout", "stderr", "want"),
    [
        (0, b'{"digest": "abc"}\nEMAIL: sent once\n', b"", {"ok": True, "digest": "abc"}),
        (0, b'{"digest": "abc"}\nNothing was written: job J1 is already recorded delivered with this record.\n', b"",
         {"ok": True, "error": "already_delivered"}),
        (2, b"", b"REFUSED: something", {"ok": False, "error": "deliver_exit_2"}),
    ],
)  # fmt: skip
def test_the_answer_to_a_delivery_record_is_read_as_a_digest_a_record_already_made_or_a_refusal(
    code: int, stdout: bytes, stderr: bytes, want: dict
) -> None:
    done = subprocess.CompletedProcess([], code, stdout, stderr)
    assert seat_chron.delivered_answer(done) == want


def test_switching_on_a_chronology_is_checked_against_the_pack_like_the_drafting_kinds() -> None:
    from document_deliverables.coordinator import seat_task

    assert seat_task.unbuilt(["medical_chronology", "revise_medical_chronology"]) == []
    assert seat_task.unbuilt(["revise_dental_chronology"]) == ["revise_dental_chronology"]


def test_a_fake_pdf_reads_as_its_pages() -> None:
    assert json.loads(fake_pdf("a", "")) == {"pages": ["a", ""]}


def test_a_file_named_like_an_exhibit_is_never_read_as_a_record_on_any_run(tmp_path: Path) -> None:
    # 2026-12-10: seven exhibits SMD filed by hand sat in the delivered folder, and only an update skipped it.
    folder = _matter(tmp_path)
    (folder / "x7 Exhibit 3 - Clinic A - 03-04-2025 (Medical Records).pdf").write_bytes(fake_pdf("exhibit " + TEXT))
    chron_records.lay_out(folder, tmp_path / "records", FakeTools())  # a new chronology: no own ids given
    manifest = _manifest(tmp_path)
    assert {"file": "Exhibit 3 - Clinic A - 03-04-2025 (Medical Records).pdf", "file_id": "x7"} in manifest[
        "own_delivery"
    ]
    assert all(r["file_id"] != "x7" for r in manifest["not_read"] + manifest["files"])


def test_every_file_in_a_folder_holding_an_exhibit_is_the_chronologys_own_on_a_new_run() -> None:
    from types import SimpleNamespace

    from document_deliverables.support import chron_layout

    listing = [
        {"id": "x7", "name": "Exhibit 3 - Clinic A - 03-04-2025 (Medical Records).pdf", "folderId": "F-chron"},
        {"id": "c1", "name": "Dana Sample - Medical Chronology 12-01-26.docx", "folderId": "F-chron"},
        {"id": "r1", "name": "Clinic A records.pdf", "folderId": "F-records"},
        {"id": "r2", "name": "Clinic B records.pdf", "folderId": ""},
    ]

    def seat(op: str, args: object) -> dict[str, object]:
        return {"ok": True, "files": listing} if op == "matter_listing" else {"ok": False}

    s = SimpleNamespace(seat=seat, matter_id="m-1", update=False, facts={})
    assert chron_layout.delivered_folder(s) == {"x7", "c1"}  # type: ignore[arg-type]
