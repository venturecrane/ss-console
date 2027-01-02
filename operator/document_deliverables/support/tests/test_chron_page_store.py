"""The workspace chronology's page store (chron_page_store.py): a scanned page transcribed by one job is written
under its file's sha256 and the matter, and the next job, or another lane's reading of the same bytes, is read
from it instead of being transcribed again. Every file, name and text is invented; nothing is paid.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("document_deliverables.matter_file.papers.store", reason="the task runner's own venv")

from document_deliverables.support import chron_page_store as PS

SHA = "c0" * 32


def _records(tmp: Path) -> Path:
    records = tmp / "records"
    records.mkdir()
    files = [{"file": "Scan_Clinic.pdf", "file_id": "f1", "sha256": SHA, "page_count": 3, "pages": []},
             {"file": "Typed_Note.pdf", "file_id": "f2", "page_count": 1, "pages": []}]  # fmt: skip
    (records / "manifest.json").write_text(json.dumps({"files": files}))
    return records


def _labelled() -> dict[str, Any]:
    return {"texts": {"ref": "texts.json"}, "text_pages": ["Typed_Note.pdf#1"], "failed_pages": ["Scan_Clinic.pdf#3"],
            "from_store": []}  # fmt: skip


TEXTS = {
    "Scan_Clinic.pdf#1": "Knee pain 5 of 10.",
    "Scan_Clinic.pdf#2": "[handwritten]\nIce twice a day.",
    "Scan_Clinic.pdf#3": "[page transcription failed]",
    "Typed_Note.pdf#1": "Typed text layer.",
}


def test_a_tasks_transcriptions_are_kept_and_the_next_task_reads_them_instead(tmp_path: Path) -> None:
    store = PS.open_store(tmp_path / "store")
    records = _records(tmp_path)
    kept = PS.keep(_labelled(), lambda _r: dict(TEXTS), records, "M-100", store)
    assert kept == 2, "the two scanned pages it transcribed; not the text layer, not the failed page"
    again = PS.open_store(tmp_path / "store", read_only=True)
    asked = [["Scan_Clinic.pdf", 1], ["Scan_Clinic.pdf", 2], ["Scan_Clinic.pdf", 3], ["Typed_Note.pdf", 1]]
    got = PS.stored(records, asked, again)
    assert got == {"Scan_Clinic.pdf#1": TEXTS["Scan_Clinic.pdf#1"], "Scan_Clinic.pdf#2": TEXTS["Scan_Clinic.pdf#2"]}
    page = json.loads((tmp_path / "store" / "pages" / SHA / PS.METHOD / "2.json").read_text())
    assert page["text"].startswith("HANDWRITING: yes\n") and page["matter_ids"] == ["M-100"], "the seat's raw form"


def test_another_work_kinds_reading_of_the_same_bytes_is_read_in_the_kinds_own_form(tmp_path: Path) -> None:
    """A variation the change was not built from: the page was read by the seat's own transcription, another method."""
    store = PS.open_store(tmp_path / "store")
    assert store.put(SHA, 1, "abcdef012345", "HANDWRITING: no\nKnee brace fitted.", "M-7", stop_reason="end_turn")
    assert store.put(SHA, 2, "abcdef012345", "Swelling noted.", "M-7", stop_reason="end_turn")
    got = PS.stored(_records(tmp_path), [["Scan_Clinic.pdf", 1], ["Scan_Clinic.pdf", 2]], store)
    assert got == {"Scan_Clinic.pdf#1": "Knee brace fitted.",
                   "Scan_Clinic.pdf#2": "[handwritten]\nSwelling noted."}, "a reply without the field is handwritten"  # fmt: skip


def test_a_page_read_from_the_store_is_not_written_again_and_no_store_changes_nothing(tmp_path: Path) -> None:
    store = PS.open_store(tmp_path / "store")
    labelled = {**_labelled(), "from_store": ["Scan_Clinic.pdf#1", "Scan_Clinic.pdf#2"]}
    assert PS.keep(labelled, lambda _r: dict(TEXTS), _records(tmp_path), "M-100", store) == 0
    assert PS.keep(_labelled(), lambda _r: dict(TEXTS), tmp_path / "records", "M-100", None) == 0
    assert PS.stored(tmp_path / "records", [["Scan_Clinic.pdf", 1]], None) == {}
