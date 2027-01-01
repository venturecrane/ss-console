"""The delivered reply says nothing of the exhibits but the files filed
(review r32 re-read, 2026-12-02): no sentence reaches the firm without the
Captain's wording, so the exhibits filed, the pages left out, the pages kept for
review and another person's records are SMD's to read from the task's record.
Every value is invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import MATTER
from workspace_broker import fixed_wording

#: The block an earlier runner recorded: counts, letters and positions.
BLOCK = {
    "exhibits": [{"letter": "A", "documents": 2, "pages": 412}],
    "left_out": {"authorization": 1, "cover": 1},
    "review": 1,
    "other": [{"letter": "A", "position": 3, "pages": 300, "whole": True}],
    "none": ["E"],
}


def _reply(delivery: dict) -> str:
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "document_class": "discovery_response",
        "delivery_json": json.dumps(delivery),
    }
    (text,) = fixed_wording.render("drafting_task", row)
    return text


def test_the_reply_carries_no_exhibit_sentence_even_from_an_old_block():
    """FALSIFIER: the reply said "The exhibits are filed beside the responses:
    Exhibit A (2 documents, 412 pages).", the pages left out, the pages kept
    for review and another person's record set."""
    files = [{"role": "draft", "name": "Responses.docx"}, {"role": "exhibit", "name": "Exhibit A.pdf"}]
    text = _reply({"files": files, "exhibits": BLOCK})
    assert text == _reply({"files": files})
    for words in ("xhibit", "left out", "for your review", "different person", "record set"):
        assert words not in text, words
