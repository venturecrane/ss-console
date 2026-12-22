"""Whether the Operator wrote a Word file, by the seat's write record and the file's owner first
(jobs/firmbase/uploader.py), the file's own marks after (adopt.py's three halves). Every id, owner, name and
word is invented."""

from __future__ import annotations

import io
import json
from pathlib import Path

import docx
import pytest
from docx.enum.style import WD_STYLE_TYPE
from smokeball_connector.docx_format_types import NAMED_STYLES

from jobs import firmbase
from jobs.firmbase import adopt
from jobs.firmbase.uploader import CODES, Marks, Written, own_owner, verdict
from jobs.library_setup import stock

MATTER, OTHER = "matter-aaaa", "matter-bbbb"
OURS, FIRM = "owner-op-1", "owner-staff-7"


def _row(method: str, path: str, returned: str | None = None, phase: str = "result", **more: object) -> dict:
    return {"phase": phase, "method": method, "path": path, "returned_id": returned, **more}


RECORD = Written.from_rows(
    [
        _row("POST", f"/matters/{MATTER}/documents/files", "file-made"),
        _row("PUT", f"/matters/{OTHER}/documents/files/file-rewritten/content", "file-rewritten"),
        _row("POST", f"/matters/{MATTER}/documents/files", "file-intended", phase="intent"),
        _row("POST", f"/matters/{MATTER}/documents/folders", "folder-1"),
        _row("PUT", f"/matters/{MATTER}/documents/files/file-renamed", "file-renamed"),
        _row("POST", f"/matters/{MATTER}/documents/files", "file-failed", status=500),
        _row("POST", f"/matters/{MATTER}/tasks", "task-1"),
    ]
)


def _paper(creator: str = "Firm Staff", style: str | None = None) -> bytes:
    d = docx.Document()
    d.core_properties.author = d.core_properties.last_modified_by = creator
    if style:
        d.styles.add_style(style, WD_STYLE_TYPE.PARAGRAPH)
    d.add_paragraph("The invented firm's finished words.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_the_record_holds_uploads_and_content_writes_by_the_shape_of_the_path() -> None:
    assert RECORD.created == {"file-made"} and RECORD.content == {"file-rewritten"}
    assert RECORD.matter_of == {"file-made": MATTER, "file-rewritten": OTHER} and RECORD.read
    assert not Written.unread().read and Written.from_rows([]).read


FIRM_SHA, OUR_SHA = "a" * 64, "b" * 64


def _upload(fid: str, *shas: str | None) -> list[dict]:
    """An upload as the connector records it: the metadata POST, then one content PUT per bytes sent."""
    puts = [_row("PUT", f"/matters/{MATTER}/documents/files/{fid}/content", fid, body_sha256=s) for s in shas]
    return [_row("POST", f"/matters/{MATTER}/documents/files", fid), *puts]


def test_an_upload_of_the_firms_own_bytes_is_a_copy_and_any_bytes_of_ours_are_not() -> None:
    """FALSIFIER: without the digest a firm final the Operator copied anywhere reads as written by it."""
    written = Written.from_rows(_upload("file-copy", FIRM_SHA) + _upload("file-edited", FIRM_SHA, OUR_SHA)
                                + _upload("file-old", None) + _upload("file-draft", OUR_SHA))  # fmt: skip
    firm = frozenset({FIRM_SHA})
    none = Marks(False, False, False)
    assert verdict("file-copy", OURS, written, OURS, none, known_firm_digests=firm) == (False, "operator_copy_of_firm")
    assert verdict("file-copy", OURS, written, OURS, none) == (True, "operator_created")  # no firm digest known
    for fid in ("file-edited", "file-old", "file-draft"):
        assert verdict(fid, OURS, written, OURS, none, known_firm_digests=firm) == (True, "operator_created")


@pytest.mark.parametrize(
    ("created", "outside", "want"),
    [
        ([OURS, OURS], [FIRM], (OURS, "owner_known")),
        ([OURS, FIRM], [], (None, "owner_mixed")),
        ([OURS, None], [], (None, "owner_mixed")),
        ([], [FIRM], (None, "owner_none")),
        ([OURS], [FIRM, OURS], (None, "owner_shared")),
    ],
)
def test_the_operators_own_owner_is_known_only_when_one_id_owns_every_created_file(created, outside, want) -> None:
    assert own_owner(created, outside) == want


def test_the_verdict_for_each_way_a_file_is_ours_or_the_firms() -> None:
    none = Marks(False, False, False)
    generic = Marks(False, False, True)
    cases = [
        (verdict("file-made", FIRM, RECORD, OURS, none), (True, "operator_created")),
        (verdict("file-rewritten", FIRM, RECORD, OURS, none), (True, "operator_content_written")),
        (verdict("file-x", OURS, Written.from_rows([]), OURS, none), (True, "operator_owner")),
        # the variation the old rule got wrong: a firm's paper with the generic names, the record there to speak
        (verdict("file-firm", FIRM, RECORD, OURS, generic), (False, "firm_by_record")),
        (verdict("file-firm", None, RECORD, None, generic), (False, "firm_by_record")),
        (verdict("file-firm", FIRM, RECORD, OURS, Marks(False, True, False)), (True, "marked_by_smd_styles")),
        (verdict("file-firm", FIRM, RECORD, OURS, Marks(True, False, False)), (True, "marked_by_properties")),
        # a copy of a firm final the Operator put in the Document Library: neither the upload nor its owner counts
        (verdict("file-made", OURS, RECORD, OURS, none, library_copy=True), (False, "firm_by_record")),
        (verdict("file-made", OURS, RECORD, OURS, None, library_copy=True), (False, "not_judged")),
        # bytes only, nothing outside the file: today's rule
        (verdict("file-y", None, Written.unread(), None, generic), (True, "marked_by_generic_styles")),
        (verdict("file-y", None, Written.unread(), None, none), (False, "firm_by_marks")),
    ]
    for got, want in cases:
        assert got == want
    # every code is reached by a case here or by the copy's own test above: a code added without one fails
    assert {w[1] for _, w in cases} | {"operator_copy_of_firm"} == set(CODES)


def test_the_three_marks_read_apart_and_their_union_is_the_old_rule() -> None:
    generic, smd = NAMED_STYLES[1], "SMD Invented Body"
    for blob, want in (
        (_paper(), Marks(False, False, False)),
        (_paper("python-docx"), Marks(True, False, False)),
        (_paper(style=smd), Marks(False, True, False)),
        (_paper(style=generic), Marks(False, False, True)),
        (_paper(style="Brief Heading"), Marks(False, True, False)),
    ):
        assert adopt.marks(blob) == want
        assert (adopt.marked_by_properties(blob), adopt.marked_by_smd_styles(blob)) == want[:2]
        assert adopt.marked_by_generic_styles(blob) is want.generic_styles
        assert firmbase.operator_authored(blob) is any(want)


def test_an_example_is_refused_by_the_callers_own_decision_when_it_gives_one() -> None:
    firm, marked = _paper(), _paper(style=NAMED_STYLES[0])
    kind = "memo"
    assert stock.example_made(kind, firm, None, ours=True)[1]["code"] == "operator_authored"
    assert stock.example_made(kind, marked, None, ours=False)[1]["status"] == "made"
    assert stock.example_made(kind, marked, None)[1]["code"] == "operator_authored"  # None: the marks, as before
    assert stock.example_made(kind, firm, None)[1]["status"] == "made"


def test_the_sidecar_names_the_source_matter_only_when_given(tmp_path: Path) -> None:
    made, _ = stock.example_made("memo", _paper(), None)
    stock.write(tmp_path / "a", made, "memo", "file-src", "filed", None, stock.EXAMPLE, "matter-src")
    stock.write(tmp_path / "b", made, "memo", "file-src", "filed", None, stock.EXAMPLE)
    with_it, without = (json.loads((tmp_path / d / stock.SIDECAR).read_text()) for d in ("a", "b"))
    assert with_it.pop("source_matter_id") == "matter-src" and with_it == without
    assert "source_matter_id" not in without
