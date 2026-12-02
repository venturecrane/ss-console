"""A blank page inside a kept document stays with it; blank pages at a
document's ends, and a wholly blank document, are left out as blank.

Rehearsal 6 (2026-12-02): the one blank page the hand kept in five matters was
page 15 of 19 of a document it kept whole. Every page here is invented.
"""

from __future__ import annotations

from typing import Any

import exhibits_build_kit as K

LEFT = {"leave_out", "leave_out_named"}


def _one(tmp_path: Any, pages: list[Any]) -> dict[int, dict[str, Any]]:
    chart = K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", pages)
    return {p: r for (_f, p), r in K.by_page(K.decided(K.make(tmp_path, [chart]))).items()}


def test_a_blank_page_between_two_kept_pages_stays_with_the_document(tmp_path):
    """FALSIFIER: without ``inside_blanks`` pages 2 and 4 are left out as blank."""
    rows = _one(tmp_path, [K.record(1), K.BLANK, K.record(2), K.BLANK_SCAN, K.record(3)])
    assert rows[2]["decision"] == "keep" and rows[2]["inside"]
    assert rows[4]["decision"] == "keep" and rows[4]["by_ink"] and rows[4]["inside"]


def test_a_run_of_blank_pages_inside_a_kept_document_stays_whole(tmp_path):
    rows = _one(tmp_path, [K.record(1), K.BLANK, K.BLANK_SCAN, K.BLANK, K.record(2)])
    assert [rows[p]["decision"] for p in (2, 3, 4)] == ["keep"] * 3


def test_blank_pages_at_a_document_s_start_and_end_are_left_out(tmp_path):
    rows = _one(tmp_path, [K.BLANK, K.record(1), K.BLANK, K.record(2), K.BLANK_SCAN])
    assert rows[1]["decision"] in LEFT and rows[5]["decision"] in LEFT
    assert rows[3]["decision"] == "keep"


def test_a_wholly_blank_document_is_left_out_as_blank(tmp_path):
    rows = _one(tmp_path, [K.BLANK_SCAN, K.BLANK, K.BLANK_SCAN])
    assert all(r["decision"] in LEFT and not r.get("inside") for r in rows.values())


def test_a_blank_page_next_to_a_page_waiting_on_a_read_stays_in_an_otherwise_kept_document(tmp_path):
    rows = _one(tmp_path, [K.record(1), K.BLANK, K.SCANNED, K.record(2)])
    assert rows[3]["decision"] == "needs_read" and rows[2]["decision"] == "keep"


def test_a_blank_page_beside_a_left_out_page_is_left_out(tmp_path):
    """Next to another person's page, the blank is not inside the client's record."""
    rows = _one(tmp_path, [K.record(1), K.BLANK, K.other_page(2), K.record(3)])
    assert rows[3]["decision"] in LEFT and rows[2]["decision"] in LEFT


def test_waiting_on_a_read_keeps_a_blank_only_when_no_other_page_is_left_out(tmp_path):
    rows = _one(tmp_path, [K.record(1), K.BLANK, K.SCANNED, K.other_page(2), K.record(3)])
    assert rows[4]["decision"] in LEFT and rows[2]["decision"] in LEFT
