"""Our own ids never reach a firm's document (2026-12-09): a real index of exhibits carried 15 file-id prefixes.

The seat lays each matter file out as "<file id> <name>" (workrunner_adapters/seat_calls.py op_pull_matter),
and the index cut the id only when it was all digits; the case system's ids are GUIDs and hex. Code now cuts
every id shape from a file's shown name, and checks every made Word file's visible text for any id, sending
it back once and holding it if it stays. Every id and name here is invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.discovery import exhibits
from packs.law_ca.documents import code_checks, job
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_document_job import RESPONSES, Ctx, _runs, _through

GUID = "1f2e3d4c-5b6a-4789-a0b1-c2d3e4f5a6b7"
HEX24 = "6a1f0c9e2b7d4a3f8e5c1b0d"
SHA_PREFIX = "9c4e7a1b2f3d5e6a"
ULID = "01JF3Q8Z5K7M2N4P6R8T0V9W1X"


@pytest.mark.parametrize("found", [GUID, GUID.upper(), HEX24, SHA_PREFIX, "a" * 30 + "1" * 34, ULID])
def test_each_id_shape_the_runner_and_seat_write_is_found(found: str) -> None:
    data = rs.docx(rs.para(rs.run(f"1. {found} Mesa Clinic records.pdf (12 pages)")))
    assert code_checks.ids_in(data) == [found]


@pytest.mark.parametrize(
    "words",
    [
        "Bates ABC000123 through ABC000456",
        "Claim 12345678901234 dated 2026-12-01",
        "RESPONSE TO REQUEST FOR PRODUCTION NO. 12:",
        "Policy CA7781203 and case 24CV011823",
        "deadbeef is a word here, and so is facade",
    ],
)
def test_the_firms_own_numbers_and_words_are_no_id(words: str) -> None:
    assert code_checks.ids_in(rs.docx(rs.para(rs.run(words)))) == []


@pytest.mark.parametrize("head", [GUID, HEX24, "12345"])
def test_the_index_shows_a_matter_file_by_its_name_without_the_seats_id(head: str) -> None:
    assert exhibits.shown(f"{head} Mesa Clinic records.pdf") == "Mesa Clinic records.pdf"
    assert exhibits.title_of(f"{head} Mesa Clinic records.pdf") == "Mesa Clinic records"
    assert exhibits.shown("Scene photos.pdf") == "Scene photos.pdf"


def _doc(line: str) -> dict[str, object]:
    made = rs.docx(rs.para(rs.run("INDEX OF EXHIBITS")) + rs.para(rs.run(line)))
    listed = {"documents": [{"file": "R.docx", "set_type": "index", "requests": []}]}
    return {"R.docx": made, "result.json": listed}


CLEAN = {"documents": [{"file": "R.docx", "requests": []}]}


def test_a_document_carrying_an_id_is_sent_back_and_filed_once_the_id_is_gone(tmp_path: Path) -> None:
    runs = _runs(_doc(f"1. {GUID} Mesa Clinic records.pdf"), CLEAN)
    runs["redraft"] = _doc("1. Mesa Clinic records.pdf")
    ctx = Ctx(runs=runs, tmp=tmp_path)
    checked = _through(RESPONSES, ctx, "discovery_responses")
    assert isinstance(checked, job.Done)
    sent = ctx.saved["findings"]  # what the one revision was given, code's own say among them
    assert [f["code"] for f in sent] == ["internal_id_in_text"] and GUID not in sent[0]["say"]
    assert [p["name"] for p in ctx.effects] == ["R.docx"]


def test_a_document_still_carrying_an_id_after_its_revisions_is_held_and_nothing_filed(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(_doc(f"1. {HEX24} Mesa Clinic records.pdf"), CLEAN), tmp=tmp_path)
    checked = _through(RESPONSES, ctx, "discovery_responses")
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "internal_id_in_text"
    assert ctx.effects == []


# -- every part a reader sees, not only the body (follow-up to #4869) ----------------------------------------------

MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def _with_part(data: bytes, name: str, kind: str, xml: str) -> bytes:
    """``data`` with one more part the package names by its content type, as Word does."""
    import io
    import zipfile

    src = zipfile.ZipFile(io.BytesIO(data))
    parts = {n: src.read(n) for n in src.namelist()}
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
        b"</Types>", f'<Override PartName="/{name}" ContentType="{MAIN}.{kind}+xml"/></Types>'.encode()
    )
    parts[name] = xml.encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    return buf.getvalue()


def _footer(data: bytes, words: str) -> bytes:
    return _with_part(data, "word/footer1.xml", "footer", f"<w:ftr {rs.NS}>{rs.para(rs.run(words))}</w:ftr>")


def _footed(line: str, footer: str) -> dict[str, object]:
    got = _doc(line)
    return {**got, "R.docx": _footer(got["R.docx"], footer)}


def test_an_id_typed_in_a_footer_is_sent_back_and_held_on_the_drafting_route(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(_footed("1. Mesa Clinic records.pdf", f"Matter {GUID}"), CLEAN), tmp=tmp_path)
    checked = _through(RESPONSES, ctx, "discovery_responses")
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "internal_id_in_text" and ctx.effects == []


def test_a_normal_footer_files(tmp_path: Path) -> None:
    ctx = Ctx(runs=_runs(_footed("1. Mesa Clinic records.pdf", "Page 1 of 3, Example Firm LLP"), CLEAN), tmp=tmp_path)
    checked = _through(RESPONSES, ctx, "discovery_responses")
    assert isinstance(checked, job.Done) and [p["name"] for p in ctx.effects] == ["R.docx"]


def test_unseen_an_id_in_a_text_box_of_a_header_at_a_path_no_list_names_and_in_endnotes_is_found() -> None:
    """Parts the change was not built from: a header Word stored at ``word/parts/top.xml`` (known only by its
    content type) whose id sits in a text box, and an endnotes part; a deleted run's id is not shown, so not found."""
    box = f'<w:p><w:r><w:pict><v:textbox xmlns:v="urn:v"><w:txbxContent>{rs.para(rs.run(HEX24))}</w:txbxContent></v:textbox></w:pict></w:r></w:p>'
    data = _with_part(
        rs.docx(rs.para(rs.run("Body."))), "word/parts/top.xml", "header", f"<w:hdr {rs.NS}>{box}</w:hdr>"
    )
    note = f'<w:endnotes {rs.NS}><w:endnote w:id="1">{rs.para(rs.run(ULID))}</w:endnote></w:endnotes>'
    data = _with_part(data, "word/endnotes.xml", "endnotes", note)
    struck = f'<w:ftr {rs.NS}><w:p><w:del w:id="1" w:author="x"><w:r><w:delText>{GUID}</w:delText></w:r></w:del></w:p></w:ftr>'
    data = _with_part(data, "word/footer2.xml", "footer", struck)
    assert code_checks.ids_in(data) == [ULID, HEX24]
