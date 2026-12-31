"""Every file the seat's driver lays out from a matter is accounted for, or the chronology holds before it files.

The driver lists a Word file under ``documents`` (document_deliverables/support/chron_records.py); until 2026-12-12 the kind
read Word files only from ``files``, so a Word file of the matter was never sorted, never listed in the review
notes, and the chronology filed without a word about it. Every name here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import pages
from packs.law_ca.tests import chron_support as s
from document_deliverables.runs.api import NeedHelp


def _edit(ctx: s.Ctx, change: Any) -> None:
    data = json.loads((ctx.records / "manifest.json").read_text())
    change(data)
    (ctx.records / "manifest.json").write_text(json.dumps(data))


def _word(ctx: s.Ctx, name: str, text: str) -> dict[str, Any]:
    (ctx.records / "words").mkdir(exist_ok=True)
    rel = f"words/{len(list((ctx.records / 'words').iterdir()))}.txt"
    (ctx.records / rel).write_text(text)
    return {"file": name, "file_id": f"w-{name}", "text": rel}


def test_a_word_file_the_driver_lists_under_documents_is_sorted_and_named_in_the_notes(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, sorter=s.sorter({"Clinic_follow_up_note.docx": "medical_record"}))
    doc = _word(ctx, "Clinic_follow_up_note.docx", "Follow-up visit. Knee pain improving. " * 60)
    _edit(ctx, lambda d: d.__setitem__("documents", [doc]))
    assert s.run(ctx)[0] == "file"
    assert ctx.results["sort"]["sorted"]["Clinic_follow_up_note.docx"]["kind"] == "medical_record"
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Clinic_follow_up_note.docx is a Word file that looks like a medical record or bill" in notes
    assert ctx.results["pages"]["pages"] == 12  # never paged or counted


def test_a_laid_out_file_in_no_list_holds_the_task_before_anything_is_paid(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    _edit(ctx, lambda d: d.setdefault("documents", []).append({"file": "Intake_summary.docx", "file_id": "w-3"}))
    step, outcome = s.run(ctx)
    assert step == "inventory" and isinstance(outcome, NeedHelp) and outcome.stop_code == pages.UNACCOUNTED
    assert ctx.calls == [] and ctx.effects == []
    assert ctx.saved_value == {"unaccounted": ["Intake_summary.docx"]}


def test_two_unaccounted_files_in_two_shapes_both_hold_and_are_both_named(tmp_path: Path) -> None:
    """Not the shape the check was built from: a pageless ``files`` entry with no text, and a nameless entry."""

    def change(d: dict[str, Any]) -> None:
        d["files"].append({"file": "Ambulance_run_sheet.pdf", "file_id": "f-8", "page_count": 0, "pages": []})
        d["documents"] = [{"file_id": "w-9", "text": "words/none.txt"}]

    ctx = s.Ctx(tmp_path)
    _edit(ctx, change)
    step, outcome = s.run(ctx)
    assert step == "inventory" and isinstance(outcome, NeedHelp) and outcome.stop_code == pages.UNACCOUNTED
    assert outcome.tried.startswith("2 files")
    assert ctx.saved_value == {"unaccounted": ["Ambulance_run_sheet.pdf", "entry 6 with no name"]}
    assert ctx.effects == []


def test_every_file_accounted_for_files_as_before(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_files(ctx, letter=True, photo=True)
    s.add_word_and_duplicate(ctx)
    s.add_not_read(ctx, {"file": "Intake_interview.mp4", "file_id": "f-901", "why": "not_a_record_format"})
    letter = _word(ctx, "Records_request.docx", "Please send the records for the patient. " * 20)
    _edit(ctx, lambda d: d.__setitem__("documents", [letter]))
    assert s.run(ctx)[0] == "file"
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Records_request.docx is a Word file of correspondence; it was not read." in notes


def test_an_update_counts_a_covered_file_as_accounted(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, case="update")
    step, outcome = s.run(ctx, until="inventory")
    assert step == "inventory" and not isinstance(outcome, NeedHelp)
