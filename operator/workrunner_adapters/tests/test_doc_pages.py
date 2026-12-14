"""``cut_pages`` and ``pdf_facts`` on the document jobs' Doorways (the seat's and the rehearsal's): one cut."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from email.message import EmailMessage
from pathlib import Path

import pytest

from workrunner.ports.errors import WorkDeferred
from workrunner_adapters import chron_pages, chron_records, doc_pages
from workrunner_adapters.rehearse_job import FolderDoorway
from workrunner_adapters.seat_doorway import SeatDoorway
from workrunner_adapters.tests.chron_fakes import FakeTools, fake_pdf
from workrunner_adapters.tests.test_chron_records import _pdf


def _folders(tmp: Path) -> dict[str, Path]:
    matter, delivered = tmp / "matter", tmp / "delivered"
    matter.mkdir()
    delivered.mkdir()
    (matter / "f1 Ortho Records.pdf").write_bytes(fake_pdf("one", "two", "three"))
    (delivered / "Exhibit 3.pdf").write_bytes(fake_pdf("ex one", "ex two"))
    (delivered / "Responses SI 1.docx").write_bytes(b"PK")
    return {"matter_files": matter, "delivered": delivered}


def _seat(tmp: Path) -> SeatDoorway:
    door = SeatDoorway(
        seat=lambda op, args: {"ok": False}, matter="M-1", matter_id="m-1", folders=_folders(tmp), home=tmp
    )
    door.tools = FakeTools()  # type: ignore[attr-defined]
    return door


def test_the_seats_document_doorway_cuts_pages_by_the_name_the_inputs_show(tmp_path: Path) -> None:
    door = _seat(tmp_path)
    assert door.read("pdf_facts", {"matter": "M-1", "file": "Ortho Records.pdf"})["pages"] == 3
    cut = Path(door.read("cut_pages", {"matter": "M-1", "file": "f1 Ortho Records.pdf", "pages": [3, 1]})["path"])
    assert json.loads(cut.read_bytes())["pages"] == ["three", "one"] and cut.parent == tmp_path / "cuts"


def test_a_delivered_exhibit_and_new_pages_are_joined_in_one_cut(tmp_path: Path) -> None:
    door = _seat(tmp_path)
    pieces = [{"file": "Exhibit 3.pdf", "pages": [1, 2]}, {"file": "Ortho Records.pdf", "pages": [2]}]
    cut = Path(door.read("cut_pages", {"matter": "M-1", "pieces": pieces})["path"])
    assert json.loads(cut.read_bytes())["pages"] == ["ex one", "ex two", "two"]


@pytest.mark.parametrize(
    "query",
    [
        {"matter": "M-2", "file": "Ortho Records.pdf", "pages": [1]},  # another matter
        {"matter": "M-1", "file": "../outside.pdf", "pages": [1]},  # out of the inputs
        {"matter": "M-1", "file": "Ortho Records.pdf", "pages": [4]},  # a page it lacks
        {"matter": "M-1", "file": "Nobody.pdf", "pages": [1]},
    ],
)
def test_anything_but_a_page_of_the_jobs_own_files_is_refused(tmp_path: Path, query: dict) -> None:
    with pytest.raises(KeyError):
        _seat(tmp_path).read("cut_pages", query)


def test_the_rehearsals_doorway_cuts_the_same_way(tmp_path: Path) -> None:
    door = FolderDoorway(matter="M-1", folders=_folders(tmp_path), filed=tmp_path / "out" / "filed", state_dir=tmp_path)
    door.tools = FakeTools()  # type: ignore[attr-defined]
    cut = Path(door.read("cut_pages", {"matter": "M-1", "file": "Ortho Records.pdf", "pages": [2]})["path"])
    assert json.loads(cut.read_bytes())["pages"] == ["two"] and cut.parent == tmp_path / "out" / "cuts"


def test_a_matter_files_text_is_served_for_code_to_confirm_a_copied_value(tmp_path: Path) -> None:
    door = _seat(tmp_path)
    got = Path(door.read("file_text", {"matter": "M-1", "file": "Ortho Records.pdf"})["path"])
    assert got.read_text() == "one\ftwo\fthree"  # each page's text layer, pages split by a form feed
    (tmp_path / "matter" / "f2 Intake.txt").write_text("Case No. 24-118")
    assert (
        Path(door.read("file_text", {"matter": "M-1", "file": "Intake.txt"})["path"]).read_text() == "Case No. 24-118"
    )
    with pytest.raises(KeyError):
        door.read("file_text", {"matter": "M-1", "file": "../elsewhere.pdf"})


def _fake_cover(letter: str, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"cover-{letter}.pdf"
    out.write_bytes(fake_pdf(f"EXHIBIT {letter}"))
    return out


def test_an_exhibits_cover_opens_its_cut_on_both_doorways(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doc_pages, "exhibit_cover", _fake_cover)
    (tmp_path / "seat").mkdir()
    seat = _seat(tmp_path / "seat")
    rehearsal = FolderDoorway(
        matter="M-1", folders=_folders(tmp_path), filed=tmp_path / "out" / "filed", state_dir=tmp_path
    )
    rehearsal.tools = FakeTools()  # type: ignore[attr-defined]
    pieces = [{"cover": "b"}, {"file": "Ortho Records.pdf", "pages": [2, 3]}]
    for door in (seat, rehearsal):
        assert Path(door.read("exhibit_cover", {"matter": "M-1", "exhibit": "B", "title": "BILLS"})["path"]).is_file()
        cut = Path(door.read("cut_pages", {"matter": "M-1", "pieces": pieces})["path"])
        assert json.loads(cut.read_bytes())["pages"] == ["EXHIBIT B", "two", "three"]


def test_a_cover_for_anything_but_an_exhibits_letter_is_refused(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        _seat(tmp_path).read("exhibit_cover", {"matter": "M-1", "exhibit": "../x", "title": ""})


def test_the_cover_is_the_drafting_lanes_own(tmp_path: Path) -> None:
    pytest.importorskip("pymupdf", reason="the cover maker's library is the jobs venv's")
    first = doc_pages.exhibit_cover("B", tmp_path)
    assert first.read_bytes().startswith(b"%PDF") and doc_pages.exhibit_cover("B", tmp_path) == first  # made once


def test_a_drafting_read_is_answered_as_before(tmp_path: Path) -> None:
    door = _seat(tmp_path)
    assert door.read("delivered", {"matter": "M-1"}) == {"path": str(tmp_path / "delivered")}


@pytest.mark.skipif(not shutil.which("pdfinfo"), reason="poppler")
def test_the_real_cut_copies_pages_and_never_renders_them(tmp_path: Path) -> None:
    pytest.importorskip("pymupdf", reason="the cut's library is the jobs venv's")
    source = tmp_path / "source.pdf"
    source.write_bytes(_pdf(["first page text"] * 40))
    other = tmp_path / "other.pdf"
    other.write_bytes(_pdf(["second file"] * 3))
    joined = doc_pages.cut([(source, [1, 2, 3]), (other, [2])], tmp_path / "cuts", chron_records.Poppler())
    info = subprocess.run(["pdfinfo", str(joined)], capture_output=True, text=True, check=True).stdout  # noqa: S603 - pdfinfo on a file of this test
    assert re.search(r"^Pages:\s+4$", info, re.MULTILINE)
    # Four pages copied weigh about four of the sources' pages, nowhere near a rendered picture's.
    assert joined.stat().st_size < (source.stat().st_size + other.stat().st_size)
    assert doc_pages.TARGETS == ("cut_pages", "pdf_facts", "file_text", "exhibit_cover")


def test_a_revisions_rehearsal_reports_what_changed_the_proof_and_the_exhibits_touched() -> None:
    from workrunner_adapters.rehearse_job import revision_report

    results = {
        "apply": {
            "changes": [
                {
                    "file": "Responses SI 1.docx",
                    "target": "7",
                    "part": "objections",
                    "kind": "shorten",
                    "text": "never reported",
                }
            ]
        },  # fmt: skip
        "prove": {"proof": {"ok": True, "outside_targets": "identical"}},
        "exhibits": {"touched": ["Exhibit 3.pdf"]},
    }
    assert revision_report(results) == {
        "changed": [{"file": "Responses SI 1.docx", "target": "7", "part": "objections", "kind": "shorten"}],
        "proof": {"ok": True, "outside_targets": "identical"},
        "exhibits_touched": ["Exhibit 3.pdf"],
    }


def test_the_same_pages_are_cut_once_and_a_full_volume_defers_the_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resumed revision asks for its exhibit again: the kept cut is the answer, not a second cut. A full
    volume is the runner's ``no_space`` deferral, as the chronology's cuts are (chron_pages ``made``)."""
    door = _seat(tmp_path)
    cuts: list[Path] = []
    real = FakeTools.cut

    def counted(self: FakeTools, pieces: object, dest: Path) -> None:
        cuts.append(dest)
        real(self, pieces, dest)

    monkeypatch.setattr(FakeTools, "cut", counted)
    query = {"matter": "M-1", "file": "Ortho Records.pdf", "pages": [2]}
    first = door.read("cut_pages", query)["path"]
    assert door.read("cut_pages", query)["path"] == first and len(cuts) == 1
    assert door.read("cut_pages", {**query, "pages": [3]})["path"] != first and len(cuts) == 2

    def full(*_args: object) -> None:
        raise chron_records.NoSpace("full")

    monkeypatch.setattr(chron_pages, "ensure_room", full)
    with pytest.raises(WorkDeferred):
        door.read("cut_pages", {**query, "pages": [1]})


# -- a scanned page as the seat's page store already read it; a saved email's text ------------------------------


def stored(root: Path, data: bytes, page: int, text: str, method: str = "0123456789ab") -> None:
    """A page reading where a lane's transcription keeps it (jobs/matter/store: pages/<sha>/<method>/<page>.json)."""
    where = root / "pages" / hashlib.sha256(data).hexdigest() / method
    where.mkdir(parents=True, exist_ok=True)
    (where / f"{page}.json").write_text(json.dumps({"text": text, "matter_ids": ["m-1"]}))


LAYER = (
    "2. The second page has its own layer of text, long enough to be read as it is: a typed pleading page"
    " carries many more words than the court header and footer a scanned page prints over its image."
)


def test_a_scanned_page_is_served_as_the_page_store_already_read_it(tmp_path: Path) -> None:
    """FALSIFIER: serve the text layer alone and a scanned complaint reads blank, so no defendant is quoted."""
    from jobs.matter import store as page_store  # the jobs runner, as the seat's driver runs it

    caption = "OMEGA EXAMPLE, Plaintiff, v. ALPHA EXAMPLE CORP; BETA EXAMPLE LLC, Defendants."
    data = fake_pdf("", LAYER, "")
    pdf = tmp_path / "Complaint.pdf"
    pdf.write_bytes(data)
    root = tmp_path / "store"
    stored(root, data, 1, f"HANDWRITING: no\n{caption}")
    stored(root, data, 2, "a reading never asked for: the layer stands")
    stored(root, data, 3, "[page transcription failed]")  # a failure is never text
    held = page_store.PageStore(root, lane="drafting", read_only=True, log=lambda _m: None)
    got = Path(doc_pages.file_text(pdf, tmp_path / "text", FakeTools(), held)).read_text().split("\f")
    assert got == [caption, LAYER, ""]
    off = page_store.PageStore(None, lane="drafting", read_only=True)
    assert Path(doc_pages.file_text(pdf, tmp_path / "off", FakeTools(), off)).read_text().split("\f") == ["", LAYER, ""]


def test_a_value_cited_to_a_scanned_page_is_found_in_its_stored_transcription(tmp_path: Path) -> None:
    """A pleadings chart or OSC response cites a scanned order (packs/law_ca/documents/cited.py): the value is
    found in the page store's reading of that page and passes; with nothing stored the page is blank and it is
    held, as before. FALSIFIER: serve the layer alone and the hearing date is never found."""
    from jobs.matter import store as page_store  # the jobs runner, as the seat's driver runs it
    from packs.law_ca.documents import cited

    data = fake_pdf("", LAYER)
    pdf = tmp_path / "OSC.pdf"
    pdf.write_bytes(data)
    stored(tmp_path / "store", data, 1, "ORDER TO SHOW CAUSE\nA hearing is set for January 14, 2027 in Department 12.")
    value = {"value": "01/14/2027", "file": "OSC.pdf", "page": 1, "quote": "set for January 14, 2027"}

    def found(store_root: Path | None, dest: str) -> list[str]:
        held = page_store.PageStore(store_root, lane="drafting", read_only=True, log=lambda _m: None)
        path = doc_pages.file_text(pdf, tmp_path / dest, FakeTools(), held)

        class _Ctx:
            def inputs(self) -> dict[str, str]:
                return {"matter": "M-1", "ask": "respond to the OSC"}

            def read(self, target: str, query: dict[str, str]) -> dict[str, str]:
                assert target == "file_text" and query["file"] == "OSC.pdf"
                return {"path": str(path)}

        listed = [{"file": "Response.docx", "values": [value]}]
        return [f["code"] for f in cited.findings(_Ctx(), listed, [], lambda _d: b"")]

    assert found(tmp_path / "store", "held") == []
    assert found(None, "off") == [cited.NOT_ON_PAGE]


def test_a_saved_email_is_served_as_its_head_and_body(tmp_path: Path) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Re: Example v. Alpha", "defense@example.test", "firm@example.test"
    msg.set_content("Attached is the signed request for dismissal of BETA EXAMPLE LLC. We will file it Monday.")
    path = tmp_path / "e1 Re Example.eml"
    path.write_bytes(bytes(msg))
    text = Path(doc_pages.file_text(path, tmp_path / "t", FakeTools())).read_text()
    assert text.startswith("Email: Re: Example v. Alpha\nFrom: defense@example.test")
    assert "signed request for dismissal of BETA EXAMPLE LLC" in text and "\f" not in text


def test_on_a_workspace_a_scanned_page_is_read_from_the_seats_page_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page store is on the seat's volume (seat layout ``jobs_textcache``); a workspace has no page store
    setting (jobs/matter/store ENV) and no copy of it. FALSIFIER: read the workspace's own environment and the
    scanned complaint is blank, so the request planner quotes no defendant from it."""
    import os
    import sys

    import jobs  # pyright: ignore[reportMissingImports] - the jobs runner, as the seat's driver runs it
    from records_contract import file_marks
    from workrunner_adapters import seat_order

    from jobs.matter import store as page_store  # pyright: ignore[reportMissingImports] - the jobs runner

    monkeypatch.delenv(page_store.ENV, raising=False)  # the workspace has none
    caption = "OMEGA EXAMPLE, Plaintiff, v. ALPHA EXAMPLE CORP; BETA EXAMPLE LLC, Defendants."
    data = fake_pdf("", LAYER)
    root = tmp_path / "seat-store"
    stored(root, data, 1, f"HANDWRITING: no\n{caption}")
    asked: list[str] = []
    env = {**os.environ, "PYTHONPATH": str(Path(jobs.__file__).resolve().parents[1])}

    def seat(op: str, args: dict) -> dict:
        """The seat's own op script, run against the store as the seat holds it."""
        asked.append(op)
        if op != "page_readings":
            return {"ok": False, "error": "no_such_op"}
        pages = ",".join(str(p) for p in args["pages"])
        argv = [sys.executable, "-c", seat_order.PAGES_SCRIPT, str(root), args["sha256"], pages]
        done = subprocess.run(argv, capture_output=True, text=True, check=True, env=env)  # noqa: S603 - this python and a fixed script
        return json.loads(done.stdout.split("@@SEAT@@", 1)[1])

    matter = tmp_path / "matter"
    matter.mkdir()
    (matter / "c-1 Complaint.pdf").write_bytes(data)
    file_marks.write_layout(matter, [("c-1", "c-1 Complaint.pdf")])
    door = SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={"matter_files": matter}, home=tmp_path)
    door.tools = FakeTools()  # type: ignore[attr-defined]
    got = Path(door.read("file_text", {"matter": "M-1", "file": "c-1"})["path"]).read_text().split("\f")
    assert got == [caption, LAYER] and asked == ["page_readings"]  # one seat call for the file's blank pages
    deaf = SeatDoorway(
        seat=lambda op, args: {"ok": False, "error": "no_answer"}, matter="M-1", matter_id="m-1",
        folders={"matter_files": matter}, home=tmp_path / "deaf",
    )  # fmt: skip
    deaf.tools = FakeTools()  # type: ignore[attr-defined]
    blank = Path(deaf.read("file_text", {"matter": "M-1", "file": "c-1"})["path"]).read_text().split("\f")
    assert blank == ["", LAYER]  # a seat that does not answer leaves the page its blank layer, never a guess
