"""The no-marks check and our writers share one definition: each id our code emits into a document's words is
caught in the form the writer makes it, and the names our writers gave styles and shapes carry the head the
check reads (records_contract.file_marks)."""

from __future__ import annotations

import hashlib
import inspect

from records_contract import file_marks

from workrunner_adapters import seat_calls
from workspace_broker import audit_ledger


def test_a_job_id_as_our_ledgers_mint_it_is_caught():
    for _ in range(50):
        ulid = audit_ledger._ulid()
        assert set(ulid) <= set(file_marks.CROCKFORD)
        assert file_marks.our_ids(f"Job {ulid} finished") == [ulid], ulid


def test_a_checksum_as_our_ledgers_record_it_is_caught():
    digest = hashlib.sha256(b"a matter file").hexdigest()
    assert file_marks.our_ids(f"sha {digest}") == [digest]


def test_the_seat_lays_matter_files_out_through_the_checks_own_form():
    assert "file_marks.laid_name(" in inspect.getsource(seat_calls.RealSeat.op_pull_matter)
    for file_id in ("1f2e3d4c-5b6a-4789-a0b1-c2d3e4f5a6b7", "65a1f0c2b3d4e5f6a7b8c9d0"):
        laid = file_marks.laid_name(file_id, "Records.pdf")
        assert file_marks.our_ids(f"Exhibit 3: {laid}") == [laid], laid
        assert file_marks.our_ids(f"Claim {file_id} was opened") == [], file_id


def test_every_old_name_our_writers_gave_carries_the_head_the_check_reads():
    for old, new in {**file_marks.RENAMED_STYLES, **file_marks.RENAMED_SHAPES}.items():
        assert old.startswith(file_marks.OLD_NAME_HEAD + " ") and not new.startswith(file_marks.OLD_NAME_HEAD)
