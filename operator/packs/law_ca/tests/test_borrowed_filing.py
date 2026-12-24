"""The drafting job holds to the same hidden-data rule as the hand-over (records_contract.borrowed): review of #4869.

A job's draft built from a document of another matter, whose header field still shows that document's client
through its properties, was reset and filed showing it: the job reset but never refused. It now gets its one
code-written revision and is held unfiled; a draft with nothing showing is filed with its hidden data reset.
Every value is invented.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from packs.law_ca.documents import job
from packs.law_ca.tests.test_document_job import CLEAN_SET, GENERAL, Ctx, _runs, _through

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


def test_a_draft_whose_field_shows_the_source_documents_data_is_revised_once_then_held(tmp_path: Path) -> None:
    drafted = {"Set.docx": _draft("Pat Example"), "result.json": {"documents": [{"file": "Set.docx"}]}}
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
