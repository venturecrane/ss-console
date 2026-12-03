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
from test_drafting_revise_set import world  # noqa: F401 - the pytest fixture the change-job tests use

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


def test_a_change_to_a_file_saved_as_doc_stops_at_revise_base_before_spend(world) -> None:
    from test_drafting_revise_set import _three

    seat = _three()
    fid = next(iter(seat.files))
    seat.files[fid] = [OLD_WORD]
    v, client, _jd = _change(world, seat, "Please apply all new rules to the already prepared responses.", None)
    assert v.outcome == "failed" and v.stage == "revise-base", (v.stage, v.reason)
    assert v.reason.startswith("revise_base_unproven:") and "a Word 97-2003 file" in v.reason
    assert client.calls == [] and seat.sent == []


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


def test_a_change_to_a_unit_registered_as_a_pdf_downloads_nothing_and_stops_at_revise_base(world) -> None:
    from test_drafting_revise_set import _three

    seat = _three()
    fid = next(iter(seat.files))
    seat.names[fid] = seat.names[fid][: -len(".docx")] + ".pdf"
    seat.files[fid] = [b"%PDF-1.7 an invented filed set"]
    fetched: list[str] = []
    seat.on_fetch = fetched.append
    v, client, jd = _change(world, seat, "Please apply all new rules to the already prepared responses.", None)
    assert v.outcome == "failed" and v.stage == "revise-base", (v.stage, v.reason)
    assert v.reason.startswith("revise_base_unproven:") and "a PDF, not a .docx" in v.reason
    assert fid not in fetched and client.calls == [] and seat.sent == []
    assert not any(p.read_bytes().startswith(b"%PDF") for p in jd.rglob("*.docx"))


# ---- a firm rule no code applies yet stops a change as it stops a first draft --------------------
def _change(world: Path, seat: Any, request: str, listed: dict | None):
    import json

    from drafting_testkit import envelope, make_inputs
    from jobs_testkit import PRICING
    from test_drafting_revise_set import ANSWERS, ValuesClient, _units

    from jobs.drafting.revise.set_run import ReviseSetRun

    jd = world / "jobs" / "01JBBBBBBBBBBBBBBBBBBBBBBB"
    jd.mkdir(parents=True, exist_ok=True)
    units = _units(seat)
    env = {**envelope(job_id=jd.name, cls="discovery_response"), "request_text": request, "slug": "example",
           "month_cents_used": 0, "allowance_remaining": 0,
           "revise": {"prior_job_id": units[0]["prior_job_id"], "folder_id": "folder-0001", "units": units}}  # fmt: skip
    (jd / "job.json").write_text(json.dumps(env))
    (world / "pricing.json").write_text(json.dumps(PRICING))
    client = ValuesClient(ANSWERS)
    run = ReviseSetRun(jd, inputs_dir=str(make_inputs(world / "inputs", **(listed or {}))),
                       pricing=str(world / "pricing.json"), seat_factory=lambda: seat, client=client,
                       log=lambda m: None)  # fmt: skip
    return run.run(), client, jd


NO_CODE = {"rules_without_code": [{"rule_id": "wr-nodocs", "set_types": ["requests_for_production"]}]}


def test_a_change_to_a_set_carrying_a_rule_with_no_code_stops_before_spend(world) -> None:
    """FALSIFIER (cause 9, the change side): without the stop the production
    responses go back changed WITHOUT the firm's rule, in silence."""
    from test_drafting_revise_set import _three

    seat = _three()
    v, client, jd = _change(world, seat, "Please apply all new rules to the already prepared responses.", NO_CODE)
    assert v.outcome == "failed" and v.reason.startswith("rule_uncoded:"), v.reason
    assert "wr-nodocs on requests_for_production" in v.reason
    assert client.calls == [] and seat.sent == []
    assert (jd / "smd-needs.json").is_file()


def test_a_change_to_other_sets_only_is_not_stopped_by_that_rule(world) -> None:
    from test_drafting_revise_set import _three

    seat = _three()
    v, _client, _jd = _change(world, seat, "For the special interrogatory responses, apply the new rules.", NO_CODE)
    assert v.outcome == "delivered", v.reason


# ---- his plain word edits, made by code ---------------------------------------------------------
EMAIL = 'In No. 2 of the special responses, change "item 2" to "item 2 and its parts".'
EDIT = {"kind": "replace_words", "unit": "00", "number": "2", "old": "item 2", "new": "item 2 and its parts",
        "quote": 'change "item 2" to "item 2 and its parts"'}  # fmt: skip


def _special(tmp_path: Path, answers: dict[str, str] | None = None):
    from test_drafting_revise_set import response_doc

    from jobs.drafting.paper import target as rs
    from jobs.drafting.revise import prior

    p = tmp_path / "filed.docx"
    p.write_bytes(response_doc("special", answers))
    return rs.read(prior.docx_to_md(p), "special_interrogatories")


def test_his_old_words_become_his_new_words_in_the_response_he_names(tmp_path) -> None:
    """FALSIFIER (REPLAY-4292): the closed action list has no word edit, so
    the change is refused and nothing delivered."""
    from jobs.drafting.revise import plain_edits

    doc = _special(tmp_path)
    bodies: dict[str, list[str]] = {}
    why: dict[str, list[str]] = {}
    done = plain_edits.in_responses(doc, plain_edits.load({"edits": [EDIT]}, EMAIL), "00", bodies, why)
    assert done == [{"number": "2", "old": "item 2", "new": "item 2 and its parts"}]
    assert list(bodies) == ["2"] and "item 2 and its parts" in " ".join(bodies["2"])
    assert why == {"2": ["email"]}


@pytest.mark.parametrize("over", [{"new": "item 9"}, {"old": "item 8"}, {"quote": "change everything"},
                                  {"kind": "rewrite"}, {"number": ""}])  # fmt: skip
def test_an_edit_whose_words_are_not_his_is_refused(over: dict[str, str]) -> None:
    from jobs.drafting.revise import plain_edits

    with pytest.raises(plain_edits.EditRefused):
        plain_edits.load({"edits": [{**EDIT, **over}]}, EMAIL + " item 7")


def test_an_edit_not_once_in_the_named_response_is_refused(tmp_path) -> None:
    from jobs.drafting.revise import plain_edits

    elsewhere = plain_edits.load({"edits": [{**EDIT, "number": "9"}]}, EMAIL)
    with pytest.raises(plain_edits.EditRefused, match="not in this document"):
        plain_edits.in_responses(_special(tmp_path), elsewhere, "00", {}, {})
    twice = _special(tmp_path, {"2": "As to item 2, see item 2 again."})
    with pytest.raises(plain_edits.EditRefused, match="exactly once"):
        plain_edits.in_responses(twice, plain_edits.load({"edits": [EDIT]}, EMAIL), "00", {}, {})


def test_old_inside_a_longer_number_is_not_an_occurrence(tmp_path) -> None:
    """Whole words only. FALSIFIER: a substring match counts "item 2" inside
    "item 23" and edits the wrong words, or refuses as twice."""
    from jobs.drafting.revise import plain_edits

    doc = _special(tmp_path, {"2": "As to item 2, see also item 23."})
    bodies: dict[str, list[str]] = {}
    plain_edits.in_responses(doc, plain_edits.load({"edits": [EDIT]}, EMAIL), "00", bodies, {})
    text = " ".join(bodies["2"])
    assert "item 2 and its parts, see also item 23." in text


def test_old_and_new_must_sit_in_his_quote_old_first() -> None:
    """FALSIFIER: checking each against the whole email lets a model swap the
    order, or take "new" from another sentence of his."""
    from jobs.drafting.revise import plain_edits

    swapped = {**EDIT, "old": "item 2 and its parts", "new": "item 2"}
    with pytest.raises(plain_edits.EditRefused, match="old first"):
        plain_edits.load({"edits": [swapped]}, EMAIL)
    outside = {**EDIT, "new": "item 7"}
    with pytest.raises(plain_edits.EditRefused, match="old first"):
        plain_edits.load({"edits": [outside]}, EMAIL + ' Also "item 7".')


def test_new_words_must_be_his_character_for_character() -> None:
    """FALSIFIER (review): a words-only compare lets "Item 2, And Its Parts"
    (the model's capitals and comma) be filed as his."""
    from jobs.drafting.revise import plain_edits

    email = 'In No. 2, change "item 2" to "item 2 and its parts".'
    edit = {**EDIT, "new": "Item 2, And Its Parts", "quote": 'change "item 2" to "Item 2, And Its Parts"'}
    with pytest.raises(plain_edits.EditRefused):
        plain_edits.load({"edits": [edit]}, email)


def test_an_edit_no_unit_made_is_named_never_skipped() -> None:
    from jobs.drafting.revise import plain_edits

    edits = plain_edits.load({"edits": [EDIT, {**EDIT, "unit": "01"}]}, EMAIL)
    made = {"00": [{"number": "2", "old": "item 2", "new": "item 2 and its parts"}]}
    assert [e.unit for e in plain_edits.unmade(edits, made)] == ["01"]


def test_no_edits_key_changes_nothing() -> None:
    from jobs.drafting.revise import plain_edits

    assert plain_edits.load({"instructions": {}, "facts": []}, EMAIL) == ()
