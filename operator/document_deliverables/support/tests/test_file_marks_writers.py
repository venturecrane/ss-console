"""The no-marks check and our writers share one definition: each id our code emits into a document's words is
caught in the form the writer makes it, and the names our writers gave styles and shapes carry the head the
check reads (records_contract.file_marks)."""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path
from typing import Any

import pytest

from records_contract import file_marks

from document_deliverables.seat.calls import seat_calls
from workspace_broker import audit_ledger


REPO = Path(__file__).resolve().parents[4]
A = "1f2e3d4c-5b6a-4789-a0b1-c2d3e4f5a6b7"
B = "2a3b4c5d-6e7f-4a8b-9c0d-1e2f3a4b5c6d"
FIRM = "9b2e6c1d-0a4f-4e8b-b1c2-d3e4f5a6b7c8"


def _laid_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The real op_pull_matter over three files, two of them one name (fit_name writes " (2)" itself)."""
    cache = tmp_path / "downloaded"
    cache.mkdir()
    rows: list[dict[str, Any]] = []
    for fid, name, ext in ((A, "O'Brien's records [final]. Dr. Smith  (copy)", ".pdf"), (B, "Intake notes", "")):
        (cache / fid).write_bytes(b"x")
        rows.append({"id": fid, "name": name, "ext": ext, "ok": True, "path": str(cache / fid)})
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    dest = tmp_path / "inputs" / "matter"
    dest.mkdir(parents=True)
    monkeypatch.setattr(seat, "_pull", lambda *_a: rows)
    assert seat("pull_matter", {"matter_id": "m-1", "dest": str(dest)})["ok"]
    return dest


def test_the_real_layout_records_every_name_it_wrote_and_the_check_holds_exactly_those(tmp_path, monkeypatch):
    dest = _laid_out(tmp_path, monkeypatch)
    rows = json.loads(file_marks.layout_record(dest).read_text(encoding="utf-8"))["laid"]
    layout = file_marks.Layout(frozenset(r["name"] for r in rows), frozenset(r["id"] for r in rows))
    assert layout.laid == frozenset(p.name for p in dest.iterdir())
    assert layout.file_ids == frozenset({A, B})
    assert not any(p.name.endswith(file_marks.LAYOUT_SUFFIX) for p in dest.iterdir())  # beside, never among
    for laid in sorted(layout.laid):
        assert file_marks.our_ids(f"Exhibit 3: {laid}, as produced", layout) == [laid], laid
    assert file_marks.our_ids(f"Claim {FIRM} opened; see Records (2).pdf", layout) == []


def test_a_task_id_as_our_ledgers_mint_it_is_caught():
    for _ in range(50):
        ulid = audit_ledger._ulid()
        assert set(ulid) <= set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")
        assert file_marks.our_ids(f"Job {ulid} finished") == [ulid], ulid


def test_a_checksum_as_our_ledgers_record_it_is_caught():
    digest = hashlib.sha256(b"a matter file").hexdigest()
    assert file_marks.our_ids(f"sha {digest}") == [digest]


def test_the_seat_lays_matter_files_out_through_the_checks_own_form():
    assert "file_marks.laid_name(" in inspect.getsource(seat_calls.RealSeat.op_pull_matter)
    assert "file_marks.write_layout(" in inspect.getsource(seat_calls.RealSeat.op_pull_matter)


def test_every_old_name_our_writers_gave_carries_the_head_the_check_reads():
    for old, new in {**file_marks.RENAMED_STYLES, **file_marks.RENAMED_SHAPES}.items():
        assert old.startswith(file_marks.OLD_NAME_HEAD + " ") and not new.startswith(file_marks.OLD_NAME_HEAD)
