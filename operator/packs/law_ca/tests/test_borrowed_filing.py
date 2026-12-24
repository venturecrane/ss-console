"""The drafting job holds to the same hidden-data rule as the hand-over (records_contract.borrowed): review of #4869.

A job's draft built from a document of another matter is reset and filed, every field locked to the words it
shows; one whose field shows another matter's case-system id gets its one code-written revision and is held unfiled.
Every value is invented.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from packs.law_ca.documents import job
from packs.law_ca.tests.test_document_job import CLEAN_SET, GENERAL, Ctx, _runs, _through

OTHER = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"  # another matter's case-system id, invented
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CUSTOM = (
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
    'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    '<property fmtid="x" pid="2" name="ClientName"><vt:lpwstr>Pat Example</vt:lpwstr></property></Properties>'
)


def _draft(header_shows: str) -> bytes:
    field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> DOCPROPERTY ClientName </w:instrText>'
        f'</w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>{header_shows}</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml", f"<w:document {W}><w:body><w:p><w:r><w:t>Body.</w:t></w:r></w:p></w:body></w:document>"
        )
        z.writestr("word/header1.xml", f"<w:hdr {W}>{field}</w:hdr>")
        z.writestr("docProps/custom.xml", CUSTOM)
    return buf.getvalue()


def test_a_draft_whose_field_shows_another_matters_id_is_revised_once_then_held(tmp_path: Path) -> None:
    drafted = {"Set.docx": _draft(f"Pat Example {OTHER}"), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "field_reads_removed_data" and ctx.effects == []
    assert "word/header1.xml (ClientName)" in ctx.brief_of["holdfix"]


def test_a_draft_showing_its_own_words_is_filed_with_the_hidden_data_reset(tmp_path: Path) -> None:
    drafted = {"Set.docx": _draft("Lee Sample"), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and "holdfix" not in ctx.brief_of
    filed = ctx.blobs[next(p for p in ctx.effects if p["name"] == "Set.docx")["sha256"]]
    parts = zipfile.ZipFile(io.BytesIO(filed)).namelist()
    assert "docProps/custom.xml" not in parts
    assert b'w:fldLock="1"' in zipfile.ZipFile(io.BytesIO(filed)).read("word/header1.xml")


def _company(data: bytes) -> bytes:
    """``data`` whose header field shows the firm's name through ``DOCPROPERTY Company`` (app.xml)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    parts = {n: z.read(n) for n in z.namelist()}
    parts["word/header1.xml"] = (
        parts["word/header1.xml"].replace(b"ClientName", b"Company").replace(b"Pat Example", b"Example Firm")
    )
    parts["docProps/app.xml"] = (
        b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Company>Example Firm</Company></Properties>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for n, b in parts.items():
            out.writestr(n, b)
    return buf.getvalue()


def test_a_draft_whose_header_shows_the_firms_company_files_with_no_base_read(tmp_path: Path) -> None:
    """The rule (2026-12-24): no base is read. The header's Company field shows plain words, so the draft files,
    reset as any borrowed file (the field locked to its words), never "own"."""
    drafted = {"Set.docx": _company(_draft("Pat Example")), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and "holdfix" not in ctx.brief_of
    filed = ctx.blobs[next(p for p in ctx.effects if p["name"] == "Set.docx")["sha256"]]
    z = zipfile.ZipFile(io.BytesIO(filed))
    assert "docProps/custom.xml" not in z.namelist()
    assert b"Example Firm" in z.read("word/header1.xml") and b'w:fldLock="1"' in z.read("word/header1.xml")


def test_unseen_a_custom_property_shown_in_a_header_field_files_locked_to_the_words_it_shows(tmp_path: Path) -> None:
    """A custom property's words shown in a field are words of the page, judged as any word is: the draft files."""
    drafted = {"Set.docx": _draft("Pat Example"), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and "holdfix" not in ctx.brief_of
    filed = ctx.blobs[next(p for p in ctx.effects if p["name"] == "Set.docx")["sha256"]]
    header = zipfile.ZipFile(io.BytesIO(filed)).read("word/header1.xml")
    assert b"Pat Example" in header and b'w:fldLock="1"' in header


def test_unseen_a_tracked_change_the_source_carried_is_removed_and_said_never_silently(tmp_path: Path) -> None:
    """Review of #4869, item 2: no code of the job writes a tracked change, so one in a draft built from another
    file came with it: removed before filing, and the count is in the note filed beside the draft."""
    data = _draft("Lee Sample")
    z = zipfile.ZipFile(io.BytesIO(data))
    parts = {n: z.read(n) for n in z.namelist()}
    parts["word/document.xml"] = parts["word/document.xml"].replace(
        b"<w:r><w:t>Body.</w:t></w:r>",
        b'<w:r><w:t>Body.</w:t></w:r><w:del w:id="1" w:author="Someone Else" w:date="2020-01-01T00:00:00Z">'
        b"<w:r><w:delText>old words</w:delText></w:r></w:del>",
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for n, b in parts.items():
            out.writestr(n, b)
    drafted = {"Set.docx": buf.getvalue(), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done)
    noted = [n for n in checked.result["noted"] if n["code"] == "source_markup_removed"]
    assert [n["say"] for n in noted] == [
        "Removed before filing: 1 tracked changes and 0 comments the file this was built from carried."
    ]
    filed = ctx.blobs[next(p for p in ctx.effects if p["name"] == "Set.docx")["sha256"]]
    assert b"old words" not in zipfile.ZipFile(io.BytesIO(filed)).read("word/document.xml")
