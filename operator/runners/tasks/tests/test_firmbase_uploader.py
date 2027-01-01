"""Whether the Operator wrote a Word file, by the seat's write record and the file's owner first
(tasks/firmbase/uploader.py), the file's own marks after (adopt.py's three halves). Every id, owner, name and
word is invented."""

from __future__ import annotations

import io
import json
from pathlib import Path

import docx
import pytest
from docx.enum.style import WD_STYLE_TYPE
from smokeball_connector.docx_format_types import NAMED_STYLES

from tasks import firmbase
from tasks.firmbase import adopt
from tasks.firmbase.uploader import CODES, Marks, Written, own_owner, verdict
from tasks.library_setup import stock

MATTER, OTHER = "matter-aaaa", "matter-bbbb"
OURS, FIRM = "owner-op-1", "owner-staff-7"


def _row(method: str, path: str, returned: str | None = None, phase: str = "result", **more: object) -> dict:
    return {"phase": phase, "method": method, "path": path, "returned_id": returned, **more}


BEFORE, AFTER = "2026-08-01T00:00:00Z", "2026-10-01T00:00:00.1234567Z"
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
SINCE = Written.from_rows([], since="2026-09-28T00:00:00Z")
BYTES = Written.from_rows(
    [{"phase": "result", "method": "PUT", "path": f"/matters/{MATTER}/documents/files/f-op/content",
      "body_sha256": OUR_SHA, "ts": "2026-09-30T00:00:00Z"}], since="2026-09-28T00:00:00Z")  # fmt: skip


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
        ([OURS], [FIRM, OURS], (OURS, "owner_shared")),  # named, so another owner's file is not its upload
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
        (verdict("file-firm", FIRM, SINCE, OURS, generic, created_at=AFTER), (False, "firm_by_record")),
        (verdict("file-firm", None, SINCE, None, generic, created_at=AFTER), (False, "firm_by_record")),
        # created before the record began: the owner alone speaks, and with none known nobody can tell
        (verdict("file-firm", FIRM, SINCE, OURS, generic, created_at=BEFORE), (False, "firm_by_owner")),
        (verdict("file-firm", FIRM, SINCE, None, generic, created_at=BEFORE), (False, "before_record_owner_unknown")),
        (verdict("file-firm", OURS, SINCE, OURS, generic, created_at=BEFORE), (True, "operator_owner")),
        (verdict("file-old", OURS, SINCE, OURS, none, created_at=BEFORE, seat_since=AFTER), (True, "operator_owner")),
        (
            verdict("file-old", FIRM, SINCE, OURS, none, created_at=BEFORE, seat_since=AFTER),
            (False, "firm_before_seat"),
        ),
        (verdict("file-sha", FIRM, BYTES, OURS, none, sha256=OUR_SHA, created_at=AFTER), (True, "operator_bytes")),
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


def test_a_staff_resave_of_an_operator_draft_is_ours_and_a_firm_file_the_operator_copied_is_not() -> None:
    """FALSIFIER: a person saving the Operator's draft again under their own name made its words the firm's, and
    its digest then made the Operator's own upload read as a copy of a firm file."""
    put = {"phase": "result", "method": "PUT", "path": f"/matters/{MATTER}/documents/files/f-op/content",
           "body_sha256": OUR_SHA, "ts": "2026-10-05T00:00:00Z"}  # fmt: skip
    w = Written.from_rows([put], since="2026-09-28T00:00:00Z")
    none = Marks(False, False, False)
    # the re-save, created after the Operator wrote those bytes, owned by staff
    assert verdict("f-resave", FIRM, w, OURS, none, sha256=OUR_SHA, created_at="2026-10-06T00:00:00Z") == (
        True,
        "operator_bytes",
    )
    # the other order: the firm's file came first, the Operator wrote the same bytes later (a copy)
    assert verdict("f-firm", FIRM, w, OURS, none, sha256=OUR_SHA, created_at="2026-10-01T00:00:00Z") == (
        False,
        "firm_by_record",
    )
    # once the firm's file is known, the Operator's own upload of its bytes is a copy
    firm = frozenset({OUR_SHA})
    got = verdict(
        "f-op", OURS, w, OURS, none, known_firm_digests=firm, sha256=OUR_SHA, created_at="2026-10-05T00:00:00Z"
    )
    assert got == (False, "operator_copy_of_firm")


def test_a_tasks_runner_delivery_is_ours_and_a_firm_file_a_task_only_named_is_not() -> None:
    """FALSIFIER: the task runner's filings leave no SMOKEBALL_WRITE row; read by the record alone they were the
    firm's."""
    rows = [
        {"phase": "delivered", "file_id": "f-filed", "body_sha256": "c" * 64, "ts": "2026-12-15T10:00:00Z"},
        {"phase": "delivered", "file_id": "f-old", "body_sha256": "d" * 64, "ts": "2026-12-15T10:00:00Z"},
    ]
    w = Written.from_rows(rows, since="2026-09-28T00:00:00Z")
    none = Marks(False, False, False)
    assert verdict("f-filed", FIRM, w, None, none, created_at="2026-12-15T09:58:00Z") == (True, "operator_created")
    assert verdict("f-old", FIRM, w, None, none, created_at="2026-11-01T00:00:00Z") == (False, "firm_by_record")
    assert w.first_write["c" * 64] == "2026-12-15T10:00:00Z"


def test_a_tasks_runner_version_written_into_an_older_file_is_ours_whenever_the_file_was_created() -> None:
    """FALSIFIER: a task that filed a new version into a file the firm created long before was judged by the
    file's creation date alone, so its bytes read as the firm's."""
    rows = [{"phase": "delivered", "file_id": "f-old", "body_sha256": "d" * 64, "ts": "2026-12-15T10:00:00Z"}]
    w = Written.from_rows(rows, since="2026-09-28T00:00:00Z")
    none = Marks(False, False, False)
    old = "2025-03-01T00:00:00Z"
    got = verdict("f-old", FIRM, w, None, none, sha256="d" * 64, created_at=old)
    assert got == (True, "operator_content_written")
    # The firm's later version of the same file (other bytes) is not ours; nor are those bytes under another id.
    assert verdict("f-old", FIRM, w, None, none, sha256="e" * 64, created_at=old)[0] is False
    assert w.delivered_digests.get("f-other") is None


# -- a shared owner and the seat's start (2026-12-22) ------------------------------------------------------

SEAT_START, EARLY, BETWEEN = "2026-07-01T00:00:00Z", "2019-05-01T00:00:00Z", "2026-08-15T00:00:00Z"


def _shared(owner: str | None, created: str, marks: Marks = Marks(False, False, False), seat: str | None = SEAT_START):
    return verdict("file-old", owner, SINCE, OURS, marks, created_at=created, exclusive=False, seat_since=seat)


def test_a_shared_owner_still_says_another_owners_file_is_the_firms() -> None:
    """FALSIFIER: on a seat whose Operator uploads under a firm member's login, every file from before the record
    was 'cannot tell', so the firm's older papers were never stocked."""
    assert _shared(FIRM, BETWEEN) == (False, "firm_by_owner")
    assert _shared(FIRM, BETWEEN, seat=None) == (False, "firm_by_owner")


def test_before_the_seats_start_a_file_is_the_firms_whoever_owns_it() -> None:
    assert _shared(OURS, EARLY) == (False, "firm_before_seat")
    assert _shared(None, EARLY) == (False, "firm_before_seat")


def test_between_the_seats_start_and_the_records_a_shared_owners_file_cannot_be_told() -> None:
    assert _shared(OURS, BETWEEN) == (False, "before_record_owner_unknown")
    assert _shared(OURS, EARLY, seat=None) == (False, "before_record_owner_unknown")  # no seat start: no rule


def test_an_exclusive_owner_and_our_marks_still_win_before_the_seats_start() -> None:
    assert verdict("file-old", OURS, SINCE, OURS, Marks(False, False, False), created_at=EARLY) == (
        True,
        "operator_owner",
    )
    assert _shared(OURS, EARLY, Marks(True, False, False)) == (True, "marked_by_properties")
    assert _shared(FIRM, EARLY, Marks(False, True, False)) == (True, "marked_by_smd_styles")


def test_mixed_owners_still_cannot_tell() -> None:
    owner, code = own_owner([OURS, FIRM], [])
    assert (owner, code) == (None, "owner_mixed")
    assert verdict("file-old", FIRM, SINCE, owner, Marks(False, False, False), created_at=BETWEEN) == (
        False,
        "before_record_owner_unknown",
    )
