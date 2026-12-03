"""The delivered reply's exhibit lines (plan 2026-12-01, "Reply"; Examples 2, 3, 5 and 6).

The runner's ``exhibits`` delivery block (``drafting/exhibit_stage.reply``)
carries counts, letters and positions only; these are the fixed sentences the
reply words from it. Every value is invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import MATTER
from workspace_broker import delivered_exhibits, fixed_wording

BLOCK = {
    "exhibits": [{"letter": "A", "documents": 2, "pages": 412}, {"letter": "B", "documents": 1, "pages": 1}],
    "left_out": {"authorization": 1, "cover": 1, "request_letter": 1, "made_up_class": 4},
    "review": 1,
    "other": [
        {"letter": "A", "position": 1, "pages": 2, "whole": False},
        {"letter": "A", "position": 3, "pages": 300, "whole": True},
    ],
    "none": ["E"],
}


def _reply(block):
    delivery = {"files": [{"role": "draft", "name": "Responses.docx"}], "exhibits": block}
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "document_class": "discovery_response",
        "delivery_json": json.dumps(delivery),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    return text


def test_the_reply_names_each_exhibit_filed_what_was_left_out_and_what_was_not_made():
    text = _reply(BLOCK)
    assert "The exhibits are filed beside the responses: Exhibit A (2 documents, 412 pages) and " \
           "Exhibit B (1 document, 1 page)." in text  # fmt: skip
    assert ("Pages left out of the exhibits: signed authorizations (1 page), fax and vendor cover sheets (1 page) "
            "and the firm's records request letters (1 page).") in text  # fmt: skip
    assert "Kept in the exhibits for your review, and named in the attorney notes: 1 page." in text
    assert ("A 300-page record set, the third document listed for Exhibit A, belongs to a different person and "
            "was left out.") in text  # fmt: skip
    assert "Of the first document listed for Exhibit A, 2 pages showing a different person were left out." in text
    # An exhibit not made is SMD's: no new sentence to the firm without the Captain's wording (review r32).
    assert "No Exhibit" not in text and "was made" not in text
    # A class with no words is left out of the reply, never guessed at.
    assert "made_up_class" not in text and "made up" not in text
    assert "—" not in text


def test_a_value_missing_leaves_its_sentence_out_never_a_gap():
    block = {"exhibits": [{"letter": "AA", "documents": 1, "pages": 3}], "other": [{"letter": "B", "pages": 2}],
             "none": ["e"]}  # fmt: skip
    text = delivered_exhibits.render({"exhibits": block}, lambda *a, **k: _say(*a, **k))
    assert text == ""


def _say(lane, key, **values):
    from workspace_broker.delivered_matter import _s

    return _s(lane, key, **values)


def test_a_reply_with_no_exhibit_block_says_nothing_of_exhibits():
    text = _reply(None)
    assert "xhibit" not in text
