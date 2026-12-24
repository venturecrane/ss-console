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
from records_contract import borrowed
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


def test_a_draft_whose_field_shows_the_source_documents_data_is_revised_once_then_held(tmp_path: Path) -> None:
    drafted = {"Set.docx": _draft("Pat Example"), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert (
        isinstance(checked, job.NeedHelp) and "field_reads_removed_data" in checked.tried and ctx.effects == []
    )  # the id is also page text in the header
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


def test_a_draft_built_from_the_firms_accepted_base_files_its_footer_as_shown(tmp_path: Path) -> None:
    """Review of #4869: the base the job reads (``firm_base``) carries the property its field shows, so the field is
    not refused; the draft is still reset as any borrowed file (the field locked to its words), never "own"."""
    (tmp_path / "firm_base").mkdir()
    (tmp_path / "firm_base" / "Base.docx").write_bytes(_company(_draft("Pat Example")))
    drafted = {"Set.docx": _company(_draft("Pat Example")), "result.json": {"documents": [{"file": "Set.docx"}]}}
    ctx = Ctx(runs=_runs(drafted, CLEAN_SET), tmp=tmp_path)
    checked = _through(GENERAL, ctx)
    assert isinstance(checked, job.Done) and "holdfix" not in ctx.brief_of
    filed = ctx.blobs[next(p for p in ctx.effects if p["name"] == "Set.docx")["sha256"]]
    z = zipfile.ZipFile(io.BytesIO(filed))
    assert "docProps/custom.xml" not in z.namelist()
    assert b"Example Firm" in z.read("word/header1.xml") and b'w:fldLock="1"' in z.read("word/header1.xml")


def _held_with_base(tmp_path: Path, base: bytes | None, draft: bytes) -> object:
    if base is not None:
        (tmp_path / "firm_base").mkdir()
        (tmp_path / "firm_base" / "Base.docx").write_bytes(base)
    ctx = Ctx(runs=_runs({"Set.docx": draft, "result.json": {"documents": [{"file": "Set.docx"}]}}, CLEAN_SET),
              tmp=tmp_path)  # fmt: skip
    return _through(GENERAL, ctx)


def test_unseen_a_reset_cleaned_base_showing_the_same_words_files_the_draft(tmp_path: Path) -> None:
    """The base the job reads (``firm_base``) was itself cleaned: its custom property is gone, its header field
    locked to the words it shows. What it shows is compared, so it excuses as the raw base does."""
    base = borrowed.reset(_draft("Pat Example"))
    assert "docProps/custom.xml" not in zipfile.ZipFile(io.BytesIO(base)).namelist()
    assert isinstance(_held_with_base(tmp_path, base, _draft("Pat Example")), job.Done)


def test_unseen_a_base_holding_the_name_only_in_its_properties_never_excuses_the_field(tmp_path: Path) -> None:
    """A base's hidden data is never read: one whose property holds the name while its field shows other words."""
    checked = _held_with_base(tmp_path, _draft("Client"), _draft("Pat Example"))
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == "field_reads_removed_data"


def test_unseen_another_matters_id_shown_is_held_whatever_the_base_shows(tmp_path: Path) -> None:
    shows = f"Pat Example {OTHER}"
    checked = _held_with_base(tmp_path, _draft(shows), _draft(shows))
    assert isinstance(checked, job.NeedHelp) and "field_reads_removed_data" in checked.tried  # and the page's id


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
