"""A change to a delivered document finds the file wherever the firm kept it
and opens it however the firm last saved it (``revise/versions.py``,
``revise/fetch_filed.py``). Every name and value is invented."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import docx
import pytest
from test_drafting_revise import VersionSeat, _plan

from jobs.drafting.outcome import DraftingFailed, DraftingHold
from jobs.drafting.revise import fetch_filed, versions


# ---- a file the firm moved or renamed -----------------------------------------------------------
class MovedSeat(VersionSeat):
    """The firm moved the brief to another folder and renamed it; same id."""

    def __init__(self, files: dict[str, bytes], *, deleted: bool = False, ext: str = ".docx") -> None:
        super().__init__(files)
        self.deleted, self.ext = deleted, ext

    def file_meta(self, matter_id: str, fid: str) -> dict:
        m = super().file_meta(matter_id, fid)
        if fid == "draft-0001":
            m.update(folder={"id": "folder-0099"}, name="Brief (firm copy)", fileExtension=self.ext,
                     isDeleted=self.deleted)  # fmt: skip
        return m

    def add_file_version(self, matter_id, fid, data, *, expected_version, expected_folder=None, expected_name=None):
        m = self.file_meta(matter_id, fid)
        folder, name = m["folder"]["id"], m["name"] + m["fileExtension"]
        assert expected_version == self._vid(fid) and (expected_folder, expected_name) == (folder, name)
        self.sent.append(fid)
        self.files[fid].append(data)
        return {"fileId": fid}


def test_a_file_the_firm_moved_and_renamed_takes_its_new_version_where_it_now_is(tmp_path) -> None:
    """FALSIFIER (2026-12-01): require the delivered folder and name and the
    change is held "moved, renamed or deleted" with nothing filed."""
    seat = MovedSeat({"draft-0001": b"filed brief", "notes-0001": b"filed notes"})
    said: list[str] = []
    proof = versions.file_versions(seat, "m", _plan(tmp_path, seat), tmp_path, said.append,
                                   folder_id="folder-0001", pause=0)  # fmt: skip
    assert seat.sent == ["draft-0001", "notes-0001"]
    assert [p["file_id"] for p in proof] == ["draft-0001", "notes-0001"]
    assert any("folder-0099" in s for s in said)


@pytest.mark.parametrize("kw", [{"deleted": True}, {"ext": ".pdf"}])
def test_a_deleted_file_or_one_of_another_kind_is_never_written(tmp_path, kw: dict[str, Any]) -> None:
    seat = MovedSeat({"draft-0001": b"filed brief", "notes-0001": b"filed notes"}, **kw)
    with pytest.raises(DraftingHold, match="filing_refused"):
        versions.file_versions(seat, "m", _plan(tmp_path, seat), tmp_path, lambda m: None,
                               folder_id="folder-0001", pause=0)  # fmt: skip
    assert seat.sent == []


# ---- a file however the firm last saved it ------------------------------------------------------
def _docx(text: str = "Responding party answers item 1.") -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


NO_SUCH_KEY = b'<?xml version="1.0"?><Error><Code>NoSuchKey</Code></Error>'
OLD_WORD = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64


def _zip(name: str) -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, "invented")
    return buf.getvalue()


ZIP_NOT_WORD = _zip("xl/workbook.xml")


class FetchSeat:
    """Serves the bytes in ``serves`` one download at a time (the last repeats)."""

    def __init__(self, serves: list[bytes]) -> None:
        self.serves, self.mints = list(serves), 0

    def mint(self, matter_id: str, ids: list[str]) -> list[dict]:
        self.mints += 1
        return [{"id": i, "url": f"https://example.invalid/{i}/{self.mints}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        blob = self.serves.pop(0) if len(self.serves) > 1 else self.serves[0]
        dest.write_bytes(blob)
        return len(blob)


def test_a_word_file_is_taken_as_it_is(tmp_path) -> None:
    blob = _docx()
    fetch_filed.fetch(FetchSeat([blob]), "m", "f", tmp_path / "filed.docx", "Responses.docx", pause=0)
    assert fetch_filed.matter_sha(tmp_path / "filed.docx") == hashlib.sha256(blob).hexdigest()


def test_a_just_saved_file_not_yet_downloadable_is_read_again_on_a_fresh_link(tmp_path) -> None:
    """FALSIFIER (the 12-01 crash): open the error document as the file and
    python-docx raises PackageNotFoundError; the job ends ``unexpected``."""
    seat = FetchSeat([NO_SUCH_KEY, b"", _docx()])
    fetch_filed.fetch(seat, "m", "f", tmp_path / "filed.docx", "Responses.docx", pause=0)
    assert seat.mints == 3 and docx.Document(str(tmp_path / "filed.docx")).paragraphs


def test_a_file_never_downloadable_ends_coded_not_as_a_crash(tmp_path) -> None:
    with pytest.raises(DraftingFailed, match="^stage_unfinished: revise-base: Responses.docx could not be"):
        fetch_filed.fetch(FetchSeat([NO_SUCH_KEY]), "m", "f", tmp_path / "filed.docx", "Responses.docx", pause=0)


@pytest.mark.parametrize(
    "blob, what",
    [(OLD_WORD, "a Word 97-2003 file"), (b"{\\rtf1\\ansi x}", "an RTF file"), (b"%PDF-1.7 ...", "a PDF")],
)
def test_an_old_format_save_stops_coded_and_is_never_converted(tmp_path, blob: bytes, what: str) -> None:
    """FALSIFIER (review, 2026-12-02): converting it reads the firm's .doc or
    RTF as a .docx and files .docx bytes over it as a new version."""
    dest = tmp_path / "filed.docx"
    fetch_filed.fetch(FetchSeat([blob]), "m", "f", dest, "Responses.docx", pause=0)  # downloaded as stored
    with pytest.raises(DraftingFailed, match=f"^revise_base_unproven: Responses.docx was last saved as {what}"):
        fetch_filed.word_only(dest, "Responses.docx")
    assert [p.name for p in tmp_path.iterdir()] == ["filed.docx"] and dest.read_bytes() == blob


@pytest.mark.parametrize("blob", [b"GIF89a ...", ZIP_NOT_WORD])
def test_other_bytes_end_coded(tmp_path, blob: bytes) -> None:
    """A zip that is no Word package (a spreadsheet, an archive) passed the
    old check and python-docx raised at ``set_units.read_base`` (the 12-01
    trace: PackageNotFoundError there). FALSIFIER: check only the zip magic."""
    fetch_filed.fetch(FetchSeat([blob]), "m", "f", tmp_path / "b.docx", "Responses.docx", pause=0)
    with pytest.raises(DraftingFailed, match="^revise_base_unproven: Responses.docx is not a Word file"):
        fetch_filed.word_only(tmp_path / "b.docx", "Responses.docx")


@pytest.mark.parametrize(
    "name, what",
    [
        ("Responses.pdf", "a PDF"),
        ("Responses.PDF", "a PDF"),
        ("Responses.doc", "a Word 97-2003 file"),
        ("Responses.rtf", "an RTF file"),
        ("Responses.odt", "a .odt file"),
    ],
)
def test_a_unit_registered_as_another_format_stops_before_any_download(name: str, what: str) -> None:
    """2026-12-01: both bases were registered on the matter as .pdf, saved here
    as filed.docx and opened as Word. FALSIFIER: no check of the registered
    name, and a PDF is downloaded under a .docx name."""
    with pytest.raises(DraftingFailed, match=f"^revise_base_unproven: {name} was last saved as {what}, not a .docx"):
        fetch_filed.registered_word(name, name)


@pytest.mark.parametrize("name", ["Responses.docx", "Responses.DOCX", "Responses", "", None])
def test_a_docx_or_an_unnamed_extension_goes_on_to_the_download(name) -> None:
    fetch_filed.registered_word(name, "the filed draft")  # the bytes decide (word_only)


# ---- a firm rule no code applies yet stops a change as it stops a first draft --------------------


NO_CODE = {"rules_without_code": [{"rule_id": "wr-nodocs", "set_types": ["requests_for_production"]}]}


# ---- his plain word edits, made by code ---------------------------------------------------------
EMAIL = 'In No. 2 of the special responses, change "item 2" to "item 2 and its parts".'
EDIT = {"kind": "replace_words", "unit": "00", "number": "2", "old": "item 2", "new": "item 2 and its parts",
        "quote": 'change "item 2" to "item 2 and its parts"'}  # fmt: skip
