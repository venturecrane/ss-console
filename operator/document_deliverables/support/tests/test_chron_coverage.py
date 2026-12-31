"""What the delivery record covers when a page could not be rendered (third review, 2026-12-08).

A page the seat cannot render fails every time, so the kind's file step counts it as settled for its file's
coverage (packs law_ca chronology ``filing._covered``): a file whose other pages were read is covered with
those pages, and a file none of whose pages could be read is covered with none. Here the record is built
from that, by the matter's own file ids: a saved email is covered when every file laid out from it is, a
standalone file the same, whether or not any of its pages was read, and the debit rows list only the pages
read. The next update plans nothing the record covers.

A saved email is the only grouping the records have: a zip, a folder or a PDF portfolio is never laid out
as a member of another file (chron_records ``lay_out``: a zip is not a record format, a folder is not
walked, a portfolio's own pages are its file's), and a duplicate is never planned.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology.pages import to_read
from document_deliverables.support.chron_delivery import matter_rows
from document_deliverables.support.chron_records import MANIFEST, expand_covered

FILES: list[dict[str, Any]] = [
    {"file": "ER_notes.pdf", "file_id": "EMAIL#1", "page_count": 3, "parent_file_id": "EMAIL", "page_offset": 0},
    {"file": "fax_scan.pdf", "file_id": "EMAIL#2", "page_count": 1, "parent_file_id": "EMAIL", "page_offset": 3},
    {"file": "PT.pdf", "file_id": "C", "page_count": 2},
    {"file": "Wound photos.pdf", "file_id": "D", "page_count": 2},
]


def _records(tmp: Path) -> Path:
    (tmp / MANIFEST).write_text(json.dumps({"files": FILES}))
    return tmp


def _next_update_plans(records: Path, covered: list[str]) -> list[str]:
    files = [{"file": f["file"], "file_id": f["file_id"]} for f in FILES]
    return [f["file"] for f in to_read(files, set(expand_covered(records, covered)))]


def test_an_email_whose_one_attachment_cannot_be_rendered_is_covered_and_its_read_pages_debited_once(
    tmp_path: Path,
) -> None:
    records = _records(tmp_path)
    # The kind's file step: ER_notes read on all three pages; fax_scan's one page unrenderable, covered with none.
    covered = {"EMAIL#1", "EMAIL#2", "C"}
    read = {"EMAIL#1": {1, 2, 3}, "EMAIL#2": set(), "C": {1, 2}}
    cov = matter_rows(records, [], covered, read)
    assert cov["covered"] == ["C", "EMAIL"] and cov["uncovered"] == ["D"]
    assert cov["read"] == [{"file_id": "C", "pages": [1, 2]}, {"file_id": "EMAIL", "pages": [1, 2, 3]}]
    assert cov["covered_unread"] == []  # the email had pages read: it is a debit row, debited once
    assert _next_update_plans(records, cov["covered"]) == ["Wound photos.pdf"]  # nothing of the email again


def test_a_file_none_of_whose_pages_could_be_rendered_is_covered_named_and_never_debited(tmp_path: Path) -> None:
    records = _records(tmp_path)
    covered = {"EMAIL#1", "EMAIL#2", "C", "D"}
    read = {"EMAIL#1": {1, 2, 3}, "EMAIL#2": set(), "C": {1, 2}, "D": set()}
    cov = matter_rows(records, [], covered, read)
    assert cov["covered"] == ["C", "D", "EMAIL"] and cov["uncovered"] == []
    assert cov["covered_unread"] == ["D"]  # named for the seat, which refuses a covered file merely missing its reading
    assert "D" not in {r["file_id"] for r in cov["read"]}  # nothing of it debited
    assert _next_update_plans(records, cov["covered"]) == []  # an update with nothing new asks no_new_records


def test_a_member_with_a_file_not_covered_is_neither_covered_nor_debited(tmp_path: Path) -> None:
    # What the file step's coverage gave before the third review: fax_scan, no page of it read, not covered.
    # The whole email stayed uncovered, its read pages undebited and read again by every update.
    records = _records(tmp_path)
    cov = matter_rows(records, [], {"EMAIL#1", "C"}, {"EMAIL#1": {1, 2, 3}, "C": {1, 2}})
    assert cov["covered"] == ["C"] and cov["uncovered"] == ["D", "EMAIL"]
    assert cov["read"] == [{"file_id": "C", "pages": [1, 2]}]
    assert "ER_notes.pdf" in _next_update_plans(records, cov["covered"])
